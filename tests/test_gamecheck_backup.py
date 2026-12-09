"""The kit's backup of disgaea5.exe must be the original program.  A backup taken from an exe that already carried
the kit's code (Discord 2026-12-08, Waloo: every install stopped with "packed mastery: 0x1400b3ce8 is not a call of
0x14021ebe0") is refused by the game check before the build, with the steps that put it right."""
import os
import struct

from d5lib import gamecheck
from d5lib.gamefs import EXE_FILE


def _pe(sections):
    pe = 0x80
    head = bytearray(0x400)
    head[:2] = b"MZ"
    struct.pack_into("<I", head, 0x3C, pe)
    head[pe:pe + 4] = b"PE\0\0"
    struct.pack_into("<H", head, pe + 6, len(sections))
    struct.pack_into("<H", head, pe + 20, 0xF0)
    for i, name in enumerate(sections):
        o = pe + 24 + 0xF0 + 40 * i
        head[o:o + 8] = name.encode().ljust(8, b"\0")
    return bytes(head)


class FakeInstaller:
    def __init__(self, game, state, modified):
        self.game_dir, self.state = game, state
        self.index = {EXE_FILE: {"mode": "full", "modified": modified}}

    def _bfile(self, archive, ext):
        return os.path.join(self.state, archive.replace("/", "__") + ext)

    def apath(self, archive):
        return os.path.join(self.game_dir, "disgaea5.exe")


def _setup(tmp_path, backup_sections, modified=True):
    game, state = tmp_path / "game", tmp_path / "state"
    for p in gamecheck.NEEDED:
        (game / "Data" / p).parent.mkdir(parents=True, exist_ok=True)
        (game / "Data" / p).write_bytes(b"x")
    state.mkdir()
    (game / "disgaea5.exe").write_bytes(_pe([".text", ".d5pm"]))
    inst = FakeInstaller(str(game), str(state), modified)
    with open(inst._bfile(EXE_FILE, ".full"), "wb") as f:
        f.write(_pe(backup_sections))
    return inst


def test_a_backup_that_carries_kit_code_is_an_error(tmp_path):
    errs = gamecheck.errors(_setup(tmp_path, [".text", ".d5pm"]))
    assert len(errs) == 1 and ".d5pm" in errs[0] and "Restore original game" in errs[0]


def test_a_clean_backup_passes(tmp_path):
    assert gamecheck.errors(_setup(tmp_path, [".text", ".rdata"])) == []
