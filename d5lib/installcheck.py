"""What changed since the last install.

The kit knows the game has the enabled mods by a fingerprint of everything an install reads: the load order, every
file of every enabled mod (size and modified time) and the kit's own code.  A fingerprint alone says "something is
different" and nothing more, which left a user with a banner that never went away and no way to find out why
(Discord, 2026-12-06: one pack kept "Changes not in the game yet" after every successful install).  So the install
also keeps the list behind the fingerprint (<game state>/install_manifest.json), and this module compares it with the
files as they are now:

* `diff` names the files that changed, were added or were removed;
* a file whose modified time moved but whose content is the same (a sync tool, an antivirus, a save that wrote the
  same bytes) is not a change: files up to HASH_MAX carry a content hash for that.  Larger files are compared by size
  and time only.

Pure functions, no Qt: d5gui.workspace owns when they run.
"""
import hashlib
import json
import os

KIT_NAME = "D5 Mod Kit"
KIT_KEY = "(kit)"
CODE_EXT = (".py", ".json", ".c", ".dll")
HASH_MAX = 1 << 20          # bytes: files up to this size carry a content hash
FILE = "install_manifest.json"


def scan(mods, kit_dir):
    """{key: (size, mtime_ns, path)} of every file an install reads.  key = '<mod id>/<path in the mod>' or
    '(kit)/d5lib/<path>'.  A file that disappears while the scan runs (a .tmp of a save in progress) is left out."""
    out = {}
    for mod in mods:
        for root, _, files in os.walk(mod.folder):
            for fn in files:
                p = os.path.join(root, fn)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                rel = os.path.relpath(p, mod.folder).replace(os.sep, "/")
                out[f"{mod.id}/{rel}"] = (st.st_size, st.st_mtime_ns, p)
    lib = os.path.join(kit_dir, "d5lib")
    for root, _, files in os.walk(lib):
        for fn in files:
            if fn.endswith(CODE_EXT):
                p = os.path.join(root, fn)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                rel = os.path.relpath(p, kit_dir).replace(os.sep, "/")
                out[f"{KIT_KEY}/{rel}"] = (st.st_size, st.st_mtime_ns, p)
    return out


def signature(mod_ids, files):
    """the fingerprint: the load order, then every file's key, size and time (sorted: the order a disk lists its
    folders in does not count)"""
    h = hashlib.sha1()
    h.update("\n".join(mod_ids).encode())
    for key in sorted(files):
        size, mtime = files[key][:2]
        h.update(f"\n{key}|{size}|{mtime}".encode())
    return h.hexdigest()


def content_hash(path):
    h = hashlib.sha1()
    try:
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
    except OSError:
        return None
    return h.hexdigest()


def manifest(sig, mod_ids, files, names=None):
    """what an install stores: the scan with a content hash for the small files (read now, so it is the content the
    fingerprint was taken of)"""
    return {"signature": sig, "mods": list(mod_ids), "names": dict(names or {}),
            "files": {k: [size, mtime, content_hash(p) if size <= HASH_MAX else None]
                      for k, (size, mtime, p) in files.items()}}


def save(state_dir, doc):
    """doc None: forget it (the original game was restored)"""
    path = os.path.join(state_dir, FILE)
    if doc is None:
        try:
            os.remove(path)
        except OSError:
            pass
        return
    os.makedirs(state_dir, exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(doc, f)
    os.replace(path + ".tmp", path)


def load(state_dir):
    try:
        with open(os.path.join(state_dir, FILE), encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc.get("files"), dict) else None
    except (OSError, ValueError, AttributeError):
        return None


def diff(doc, mod_ids, files):
    """-> (changes, touched): changes = [(key, 'changed' | 'added' | 'removed' | 'order')] since the stored install,
    touched = keys whose time moved while the content stayed the same (not a change)."""
    changes, touched = [], []
    if list(doc.get("mods") or []) != list(mod_ids):
        was, now = set(doc.get("mods") or []), set(mod_ids)
        if was == now:
            changes.append(("the load order", "order"))
        # mods switched on / off show as their files added / removed below
    old = doc["files"]
    for key in sorted(set(old) | set(files)):
        if key not in files:
            changes.append((key, "removed"))
        elif key not in old:
            changes.append((key, "added"))
        else:
            size, mtime, path = files[key]
            osize, omtime, ohash = (list(old[key]) + [None])[:3]
            if (size, mtime) == (osize, omtime):
                continue
            if size == osize and ohash and content_hash(path) == ohash:
                touched.append(key)
            else:
                changes.append((key, "changed"))
    return changes, touched


def describe(changes, names=None, limit=4):
    """one line for the status panel and the log: 'Black Rabbit Usa: patches/db/char.dat.json (changed), ...'"""
    names = names or {}
    parts = []
    for key, kind in changes[:limit]:
        if kind == "order":
            parts.append("the load order changed")
            continue
        owner, _, rel = key.partition("/")
        who = KIT_NAME if owner == KIT_KEY else names.get(owner, owner)
        parts.append(f"{who}: {rel} ({kind})")
    more = len(changes) - limit
    return "; ".join(parts) + (f"; and {more} more" if more > 0 else "")
