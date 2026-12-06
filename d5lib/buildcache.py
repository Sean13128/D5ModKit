"""Content-addressed cache of pure build steps (INSTALLFAST1).

A build recompresses the same effect models, re-assembles the same script events and re-encodes the same sprites on
every install.  Each of those steps is a pure function of bytes the build already holds, so the result is kept on
disk under a key made of everything it depends on:

    key = sha1(kind, code identity, every input, length-prefixed)

The code identity is the hash of the source of the functions (or whole modules) that make the value, plus a version
string of the libraries whose output bytes it depends on (zlib, Pillow), so a change of the code or of a library makes
other keys instead of reusing a stale value.

Entry file: MAGIC + sha1(value) + value.  A read checks the hash; an entry that is short, damaged or from another
format is deleted and counted as `corrupt`, and the value is computed again -- never used.  Writes go to a temporary
file and are renamed into place (a crash leaves no half entry).  The directory has a size cap; the oldest entries
(by last use) are deleted first.

Where: $D5_BUILD_CACHE (a folder; "off" or "0" turns the cache off), else <kit>/cache/build/.  The size cap:
$D5_BUILD_CACHE_MAX_MB (default 6144).  configure() sets both for a test.
"""
import hashlib
import inspect
import os
import tempfile
import threading

MAGIC = b"D5BC1\0"
DEFAULT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cache", "build")
DEFAULT_MAX_MB = 6144
PRUNE_EVERY = 400                 # puts between two size checks

_lock = threading.Lock()
_dir = None
_max_bytes = None
_code_hashes = {}
_stats = {"hit": 0, "miss": 0, "corrupt": 0, "put": 0, "bytes_read": 0, "bytes_written": 0, "pruned": 0}
_puts_since_prune = 0
_force_off = None


def configure(directory=None, max_mb=None, off=None):
    """set the folder / size cap / on-off for this process (None: back to the environment / default)"""
    global _dir, _max_bytes, _force_off
    _dir = directory
    _max_bytes = None if max_mb is None else int(max_mb * (1 << 20))
    _force_off = off
    reset_stats()


def reset_stats():
    for k in _stats:
        _stats[k] = 0


def stats():
    return dict(_stats)


def cache_dir():
    """the cache folder, or None when the cache is off"""
    if _force_off:
        return None
    d = _dir if _dir is not None else os.environ.get("D5_BUILD_CACHE", "")
    if d.lower() in ("off", "0", "no", "false"):
        return None
    return d or DEFAULT_DIR


def max_bytes():
    if _max_bytes is not None:
        return _max_bytes
    try:
        return int(float(os.environ.get("D5_BUILD_CACHE_MAX_MB", DEFAULT_MAX_MB)) * (1 << 20))
    except ValueError:
        return DEFAULT_MAX_MB << 20


def code_hash(*things):
    """sha1 of the source of functions (inspect.getsource) and modules (the whole file), plus plain strings as they are.
    Equal while none of that source changes; computed once per process."""
    h = hashlib.sha1()
    for t in things:
        if isinstance(t, str):
            src = t.encode()
        elif inspect.ismodule(t):
            k = ("m", t.__name__)
            if k not in _code_hashes:
                with open(t.__file__, "rb") as f:
                    _code_hashes[k] = f.read()
            src = _code_hashes[k]
        elif isinstance(t, (bytes, bytearray)):
            src = bytes(t)
        else:
            src = inspect.getsource(t).encode()
        h.update(len(src).to_bytes(8, "little"))
        h.update(src)
    return h.hexdigest()


def make_key(kind, code, *inputs):
    """the key of a value: kind, code identity (code_hash) and the inputs (bytes / str / int)"""
    h = hashlib.sha1()
    for part in (kind, code) + tuple(inputs):
        if isinstance(part, str):
            part = part.encode()
        elif isinstance(part, int):
            part = str(part).encode()
        h.update(len(part).to_bytes(8, "little"))
        h.update(part)
    return h.hexdigest()


def _path(kind, key):
    return os.path.join(cache_dir(), kind, key[:2], key + ".bin")


def get(kind, key):
    """the stored value or None (not stored, or damaged: the damaged entry is removed)"""
    if cache_dir() is None:
        return None
    p = _path(kind, key)
    try:
        with open(p, "rb") as f:
            blob = f.read()
    except OSError:
        _stats["miss"] += 1
        return None
    n = len(MAGIC) + 20
    if len(blob) < n or not blob.startswith(MAGIC) or hashlib.sha1(blob[n:]).digest() != blob[len(MAGIC):n]:
        _stats["corrupt"] += 1
        try:
            os.remove(p)
        except OSError:
            pass
        return None
    try:
        os.utime(p)                       # last use: the pruning keeps what is still wanted
    except OSError:
        pass
    _stats["hit"] += 1
    _stats["bytes_read"] += len(blob) - n
    return blob[n:]


def put(kind, key, value):
    """store a value (atomically); a cache that cannot be written is skipped silently"""
    global _puts_since_prune
    if cache_dir() is None:
        return
    p = _path(kind, key)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p), suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(MAGIC + hashlib.sha1(value).digest())
                f.write(value)
            os.replace(tmp, p)
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    except OSError:
        return
    _stats["put"] += 1
    _stats["bytes_written"] += len(value)
    with _lock:
        _puts_since_prune += 1
        due = _puts_since_prune >= PRUNE_EVERY
        if due:
            _puts_since_prune = 0
    if due:
        prune()


def cached(kind, key, compute):
    """the value of `key`, computed by compute() (bytes) and stored when not there"""
    v = get(kind, key)
    if v is None:
        v = compute()
        put(kind, key, v)
    return v


def prune(limit=None):
    """delete the oldest entries (by last use) until the folder holds at most `limit` bytes (default: the cap)"""
    d = cache_dir()
    if d is None or not os.path.isdir(d):
        return 0
    limit = max_bytes() if limit is None else limit
    entries, total = [], 0
    for root, _, files in os.walk(d):
        for fn in files:
            p = os.path.join(root, fn)
            try:
                st = os.stat(p)
            except OSError:
                continue
            if fn.endswith(".tmp") and st.st_mtime < _now() - 3600:
                try:
                    os.remove(p)
                except OSError:
                    pass
                continue
            entries.append((st.st_mtime, st.st_size, p))
            total += st.st_size
    removed = 0
    if total > limit:
        entries.sort()
        for _, size, p in entries:
            if total <= limit:
                break
            try:
                os.remove(p)
            except OSError:
                continue
            total -= size
            removed += 1
    _stats["pruned"] += removed
    return removed


def _now():
    import time
    return time.time()
