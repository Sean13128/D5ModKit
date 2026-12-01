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


def test_swap_closes_the_readers_handle(tmp_path):
    inst, fs, path = _setup(tmp_path)
    inst._install_one(fs, ARCHIVE, {(MEMBER,): NEW})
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
    with pytest.raises(PermissionError):
        inst._install_one(fs, ARCHIVE, {(MEMBER,): NEW})
    monkeypatch.undo()
    assert path.read_bytes() == before
    assert not os.path.exists(str(path) + ".d5-new")
