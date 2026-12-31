"""Stop an isolated writer at each publication boundary. No installed data."""

import errno
from pathlib import Path
import subprocess
import sys

import pytest
pytest.importorskip("fcntl", reason="Managed Bank trials require POSIX file locks")
from d5lib import bankjournal

WRITER = """
from pathlib import Path
import os, sys
from d5lib import bankjournal as journal
base = Path(sys.argv[1])
stop = sys.argv[2]
original = journal._fsync_dir

def boundary(path):
    original(path)
    if path == base:
        if not (base / 'ticket').exists(): stage = 'ticket'
        elif (base / 'index').exists(): stage = 'index'
        elif (base / 'entry').exists(): stage = 'entry'
        elif (base / 'extra').read_bytes() == b'new': stage = 'extra'
        else: stage = 'save'
    elif path == base / 'bank' and manifest.exists():
        import json
        stage = json.loads(manifest.read_bytes())['manifest']['state']
    else:
        return
    if stage == stop:
        os._exit(73)

manifest = base / 'bank' / ('a'*32 + '.json')
journal._fsync_dir = boundary
journal.commit(base / 'bank', 'a'*32, [
    (base / 'save', b'old', b'new'), (base / 'extra', b'old', b'new'),
    (base / 'entry', None, b'new'), (base / 'index', None, b'new'),
    (base / 'ticket', b'old', None)])
"""


@pytest.mark.parametrize(
    "boundary", ["pending", "save", "extra", "entry", "index", "ticket", "committed"]
)
def test_exit_and_restart(tmp_path, boundary):
    for name in ("save", "extra", "ticket"):
        (tmp_path / name).write_bytes(b"old")
    writer = subprocess.run(
        [sys.executable, "-B", "-c", WRITER, str(tmp_path), boundary],
        cwd=Path(__file__).resolve().parents[1],
    )
    assert writer.returncode == 73
    bankjournal.recover(tmp_path / "bank")
    for name in ("save", "extra", "entry", "index"):
        assert (tmp_path / name).read_bytes() == b"new"
    assert not (tmp_path / "ticket").exists()
    assert bankjournal.recover(tmp_path / "bank") == []


@pytest.mark.parametrize("error", [errno.ENOSPC, errno.EACCES])
def test_target_write_failure(tmp_path, monkeypatch, error):
    root = tmp_path / "journal"
    a, b = tmp_path / "a", tmp_path / "b"
    original = bankjournal._write_atomic

    def fail(path, *args, **kwargs):
        if path == b:
            raise OSError(error, "synthetic write failure")
        return original(path, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(bankjournal, "_write_atomic", fail)
        with pytest.raises(OSError):
            bankjournal.commit(root, "b" * 32, [(a, None, b"a"), (b, None, b"b")])
    assert bankjournal.recover(root) == ["b" * 32]
    assert a.read_bytes() == b"a" and b.read_bytes() == b"b"
