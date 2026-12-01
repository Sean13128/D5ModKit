"""Installing over an archive the kit has open (1.6.1 Windows report: WinError 5 on ANM_HI_EN.dat.d5-new -> .dat).

The installer patches a working copy and swaps it in with os.replace.  Windows refuses that while any process has
the target open, and the kit's own GameFS keeps every archive it has read open.  The installer now closes the
reader's handle first, retries a short lock, and on Windows falls back to patching in place (the pre-1.6.0 way,
guarded by the install intent).  Both routes must leave the same archive.
"""
import os

import pytest

from d5lib import modsys
from d5lib.gamefs import GameFS
from d5lib.nispack import NisPack, write_nispack

ARCHIVE = "Anime/ANM_TEST.dat"
MEMBER = "anm00002.bin"
NEW = b"N" * 7000


def _setup(tmp_path):
    game = tmp_path / "game"
    (game / "Data" / "Anime").mkdir(parents=True)
    path = game / "Data" / "Anime" / "ANM_TEST.dat"
    files = [(MEMBER, b"V" * 5000, 0)] + [(f"pad{i:04d}.bin", b"x" * 10, 0) for i in range(3)] \
        + [("filler.bin", b"F" * 300000, 0)]
    write_nispack(str(path), files)
    inst = modsys.Installer(str(game), kit_dir=str(tmp_path / "kit"), log=lambda *a: None)
    fs = GameFS(str(game), backup_resolver=inst.backup_resolver)
    fs.read_raw(f"{ARCHIVE}/{MEMBER}")          # the reader now holds the archive open, as the GUI does
    assert ARCHIVE in fs._packs
    return inst, fs, path


def _read_member(path):
    with NisPack(str(path)) as p:
        return p.read(MEMBER)


def test_swap_closes_the_readers_handle_on_windows(tmp_path, monkeypatch):
    inst, fs, path = _setup(tmp_path)
    monkeypatch.setattr(modsys.os, "name", "nt")
    inst._install_one(fs, ARCHIVE, {(MEMBER,): NEW})
    monkeypatch.undo()
    assert ARCHIVE not in fs._packs
    assert _read_member(path) == NEW
    assert not os.path.exists(str(path) + ".d5-new")


def test_refused_replace_on_windows_patches_in_place(tmp_path, monkeypatch):
    ref_inst, ref_fs, ref_path = _setup(tmp_path / "ref")
    ref_inst._install_one(ref_fs, ARCHIVE, {(MEMBER,): NEW})

    inst, fs, path = _setup(tmp_path / "win")

    real = os.replace

    def refuse(src, dst):                       # only the archive is held open
        if str(dst).endswith(".dat"):
            raise PermissionError(5, "Access is denied", dst)
        real(src, dst)
    monkeypatch.setattr(modsys.os, "replace", refuse)
    monkeypatch.setattr(modsys.os, "name", "nt")
    monkeypatch.setattr(modsys.time, "sleep", lambda s: None)
    inst._install_one(fs, ARCHIVE, {(MEMBER,): NEW})
    monkeypatch.undo()

    assert _read_member(path) == NEW
    assert path.read_bytes() == ref_path.read_bytes()
    assert not os.path.exists(str(path) + ".d5-new")
    assert "intent" not in inst.index[ARCHIVE]


def test_refused_replace_elsewhere_still_raises(tmp_path, monkeypatch):
    inst, fs, path = _setup(tmp_path)
    before = path.read_bytes()

    real = os.replace

    def refuse(src, dst):
        if str(dst).endswith(".dat"):
            raise PermissionError(13, "Permission denied", dst)
        real(src, dst)
    monkeypatch.setattr(modsys.os, "replace", refuse)
    monkeypatch.setattr(modsys.os, "name", "posix")
    monkeypatch.setattr(modsys.time, "sleep", lambda s: None)
    with pytest.raises(PermissionError):
        inst._install_one(fs, ARCHIVE, {(MEMBER,): NEW})
    monkeypatch.undo()
    assert path.read_bytes() == before
    assert not os.path.exists(str(path) + ".d5-new")


def test_a_failing_patch_of_the_copy_never_writes_the_live_archive(tmp_path, monkeypatch):
    inst, fs, path = _setup(tmp_path)
    before = path.read_bytes()
    monkeypatch.setattr(modsys.os, "name", "nt")
    calls = []

    def patch(p):
        calls.append(p)
        raise PermissionError(5, "Access is denied", p)
    with pytest.raises(PermissionError):
        inst._swap_in(ARCHIVE, str(path), fs, patch)
    monkeypatch.undo()
    assert calls == [str(path) + ".d5-new"]          # only the copy, no in-place retry
    assert path.read_bytes() == before
    assert not os.path.exists(str(path) + ".d5-new")


def test_recover_keeps_the_intent_until_the_restore_has_finished(tmp_path, monkeypatch):
    inst, fs, path = _setup(tmp_path)
    vanilla = path.read_bytes()
    inst._install_one(fs, ARCHIVE, {(MEMBER,): NEW})
    inst._begin(ARCHIVE, "install")                  # as if a later install was cut off
    assert inst.pending_recovery() == [ARCHIVE]

    def cut_off(archive):
        raise KeyboardInterrupt
    monkeypatch.setattr(inst, "restore", cut_off)
    with pytest.raises(KeyboardInterrupt):
        inst.recover()
    monkeypatch.undo()
    reopened = modsys.Installer(inst.game_dir, kit_dir=str(tmp_path / "kit"), log=lambda *a: None)
    assert reopened.pending_recovery() == [ARCHIVE]  # still there for the next start
    reopened.recover()
    assert reopened.pending_recovery() == []
    assert path.read_bytes() == vanilla


def test_elsewhere_the_reader_keeps_its_handle(tmp_path, monkeypatch):
    inst, fs, path = _setup(tmp_path)
    monkeypatch.setattr(modsys.os, "name", "posix")
    inst._install_one(fs, ARCHIVE, {(MEMBER,): NEW})
    monkeypatch.undo()
    assert ARCHIVE in fs._packs                      # still reading the file it opened, as in 1.6.2
    assert _read_member(path) == NEW
