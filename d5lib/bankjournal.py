"""Crash-recoverable, single-writer file transactions for synthetic Bank staging.

Transactions retain authenticated manifests and immutable before/after payloads. Recovery
only accepts a target whose current bytes match one of the recorded endpoints.
"""

from __future__ import annotations

try:
    import fcntl
except ImportError:  # Keep read-only status available on Windows.
    fcntl = None
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile

_FORMAT = 1
_TXID = re.compile(r"^[0-9a-fA-F]{16,128}$")


class JournalError(RuntimeError):
    pass


class Conflict(JournalError):
    pass


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_atomic(
    path: Path, data: bytes, *, exclusive: bool = False, mode: int | None = None
) -> None:
    if exclusive and path.exists():
        raise JournalError(f"immutable journal payload already exists: {path.name}")
    fd, tmp = tempfile.mkstemp(prefix=".bankjournal-", dir=path.parent)
    try:
        if mode is not None:
            os.fchmod(fd, mode & 0o777)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if exclusive:
            # link() provides no-replace semantics on the same filesystem.
            os.link(tmp, path)
            os.unlink(tmp)
        else:
            os.replace(tmp, path)
        _fsync_dir(path.parent)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def _ensure_root(root: Path) -> Path:
    if fcntl is None:
        raise JournalError("Managed Bank transactions require POSIX file locks")
    root = Path(root)
    if not root.is_absolute():
        raise ValueError("journal root must be absolute")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or not root.is_dir():
        raise JournalError("journal root must be a real directory")
    root = root.resolve(strict=True)
    if root.stat().st_mode & 0o077:
        raise JournalError("journal root must be private (mode 0700)")
    for name in ("payloads",):
        p = root / name
        p.mkdir(mode=0o700, exist_ok=True)
        if p.is_symlink() or not p.is_dir() or p.stat().st_mode & 0o077:
            raise JournalError(f"unsafe journal directory: {name}")
    return root


class _Lock:
    def __init__(self, root: Path):
        self.path = root / ".writer.lock"
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        self.fd = os.open(self.path, flags, 0o600)
        if not stat.S_ISREG(os.fstat(self.fd).st_mode):
            os.close(self.fd)
            raise JournalError("writer lock is not a regular file")

    def __enter__(self):
        fcntl.flock(self.fd, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        os.close(self.fd)


def _key(root: Path) -> bytes:
    p = root / ".auth-key"
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(p, flags)
    except FileNotFoundError:
        data = secrets.token_bytes(32)
        try:
            _write_atomic(p, data, exclusive=True)
        except JournalError:
            pass
        fd = os.open(p, flags)
    try:
        st = os.fstat(fd)
        data = os.read(fd, 33)
    finally:
        os.close(fd)
    if not stat.S_ISREG(st.st_mode) or len(data) != 32 or st.st_mode & 0o077:
        raise JournalError("journal authentication key is unsafe")
    return data


def _target(path: Path) -> Path:
    path = Path(path)
    if not path.is_absolute() or any(part in (".", "..") for part in path.parts):
        raise ValueError(f"target must be an absolute normalized path: {path}")
    parent = path.parent
    # Require an existing real directory chain; never follow a symlink from a journal.
    chain = [parent, *parent.parents]
    for part in chain:
        if part.is_symlink() or not part.is_dir():
            raise JournalError(f"target parent is not a real directory: {part}")
    if path.exists() or path.is_symlink():
        if path.is_symlink() or not path.is_file():
            raise JournalError(f"target is not a regular file: {path}")
    return path


def _read_target(path: Path) -> bytes | None:
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except FileNotFoundError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise JournalError(f"target is not a regular file: {path}")
        chunks = []
        while True:
            b = os.read(fd, 1024 * 1024)
            if not b:
                break
            chunks.append(b)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _digest(data: bytes | None) -> str | None:
    return None if data is None else hashlib.sha256(data).hexdigest()


def _manifest_bytes(doc: dict, key: bytes) -> bytes:
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    envelope = {"manifest": doc, "hmac": hmac.new(key, raw, hashlib.sha256).hexdigest()}
    return (json.dumps(envelope, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _load(root: Path, txid: str, key: bytes) -> dict:
    p = root / f"{txid}.json"
    try:
        env = json.loads(p.read_text(encoding="utf-8"))
        doc = env["manifest"]
        raw = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
        sig = env["hmac"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise JournalError(f"invalid transaction journal {txid}") from e
    if not hmac.compare_digest(
        str(sig), hmac.new(key, raw, hashlib.sha256).hexdigest()
    ):
        raise JournalError(f"transaction journal authentication failed: {txid}")
    if (
        doc.get("format") != _FORMAT
        or doc.get("txid") != txid
        or doc.get("state") not in ("pending", "committed")
    ):
        raise JournalError(f"unsupported transaction journal: {txid}")
    return doc


def _publish(root: Path, doc: dict, key: bytes) -> None:
    _write_atomic(root / f"{doc['txid']}.json", _manifest_bytes(doc, key))


def _apply(root: Path, doc: dict, key: bytes) -> None:
    """Preflight every endpoint, then apply and read back before marking committed."""
    txid = doc["txid"]
    plan = []
    # Check the complete transaction before touching its first target. In particular, a
    # conflict in a later save companion cannot leave an earlier save replaced.
    for i, op in enumerate(doc["changes"]):
        path = _target(Path(op["path"]))
        old_hash, new_hash = op["old"], op["new"]
        current = _read_target(path)
        got = _digest(current)
        if got not in (old_hash, new_hash):
            raise Conflict(f"target changed outside transaction: {path}")
        payload = None
        if new_hash is not None:
            payload_path = root / "payloads" / f"{txid}.{i}.after"
            payload = payload_path.read_bytes()
            if _digest(payload) != new_hash:
                raise JournalError(f"after-image is missing or damaged: {txid}/{i}")
        plan.append((path, old_hash, new_hash, current, payload, op.get("mode", 0o600)))

    for path, old_hash, new_hash, initial, payload, mode in plan:
        current = _read_target(path)
        got = _digest(current)
        if got == new_hash:
            continue
        if got != old_hash:
            raise Conflict(f"target changed during transaction: {path}")
        if new_hash is None:
            try:
                os.unlink(path)
                _fsync_dir(path.parent)
            except FileNotFoundError:
                pass
            readback = _read_target(path)
        else:
            _write_atomic(path, payload, mode=mode)
            readback = _read_target(path)
        if _digest(readback) != new_hash:
            raise JournalError(f"target readback did not match after-image: {path}")
    doc["state"] = "committed"
    _publish(root, doc, key)


def commit(
    root: Path, txid: str, changes: list[tuple[Path, bytes | None, bytes | None]]
) -> None:
    """Commit file replacements/deletions, recovering to the new endpoint after interruption.

    txid is a unique 16..128 character hex operation id. Each change is (absolute path,
    expected old bytes or None, new bytes or None). None denotes absence.
    """
    if not isinstance(txid, str) or not _TXID.fullmatch(txid):
        raise ValueError(
            "txid must be a unique hexadecimal string (16..128 characters)"
        )
    root = _ensure_root(Path(root))
    if not changes:
        raise ValueError("transaction must contain at least one change")
    parsed = []
    seen = set()
    for path, old, new in changes:
        path = _target(Path(path))
        if str(path) in seen:
            raise ValueError(f"duplicate transaction target: {path}")
        seen.add(str(path))
        if (
            old is not None
            and not isinstance(old, bytes)
            or new is not None
            and not isinstance(new, bytes)
        ):
            raise TypeError("old and new file images must be bytes or None")
        parsed.append((path, old, new))
    with _Lock(root):
        key = _key(root)
        journal = root / f"{txid}.json"
        if journal.exists():
            doc = _load(root, txid, key)
            requested = [
                {"path": str(path), "old": _digest(old), "new": _digest(new)}
                for path, old, new in parsed
            ]
            recorded = [
                {k: op[k] for k in ("path", "old", "new")} for op in doc["changes"]
            ]
            if requested != recorded:
                raise JournalError(
                    f"txid already belongs to a different transaction: {txid}"
                )
            if doc["state"] == "committed":
                return
            _apply(root, doc, key)
            return
        for path, old, _ in parsed:
            if _read_target(path) != old:
                raise Conflict(f"target does not match expected old image: {path}")
        ops = []
        for i, (path, old, new) in enumerate(parsed):
            for suffix, payload in (("before", old), ("after", new)):
                if payload is None:
                    continue
                saved = root / "payloads" / f"{txid}.{i}.{suffix}"
                if saved.exists():
                    if _read_target(saved) != payload:
                        raise JournalError(
                            f"txid collides with an immutable payload: {txid}/{i}"
                        )
                else:
                    _write_atomic(saved, payload, exclusive=True)
            current_mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
            ops.append(
                {
                    "path": str(path),
                    "old": _digest(old),
                    "new": _digest(new),
                    "mode": current_mode,
                }
            )
        doc = {"format": _FORMAT, "txid": txid, "state": "pending", "changes": ops}
        _publish(root, doc, key)
        _apply(root, doc, key)


def recover(root: Path) -> list[str]:
    """Finish each authenticated pending transaction; return txids newly completed."""
    root = _ensure_root(Path(root))
    completed = []
    with _Lock(root):
        key = _key(root)
        for p in sorted(root.glob("*.json")):
            txid = p.stem
            if not _TXID.fullmatch(txid):
                continue
            doc = _load(root, txid, key)
            if doc["state"] == "pending":
                _apply(root, doc, key)
                completed.append(txid)
    return completed
