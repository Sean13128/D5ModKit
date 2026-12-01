"""INSTALL1128B: an SE pack that grows the DSARC directory over the first member survives a second install.

The D1C_Sounds pack (381 -> 457 rows) moves 0001.vag: the longer directory is written over its bytes.  The psfs
backup used to keep only the vanilla directory, so restore() put that back over the displaced bytes and the next
install relocated directory bytes as 0001.vag (the game hung at the title's CONTINUE).  Real bytes, scratch copy of
the clean Steam files, skipped without them; negative control: a prefix as short as the old backup is refused
without a pristine copy and rebuilt from one.
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np

from d5lib import modsys, sound
from d5lib.gamefs import GameFS

STEAM = Path(os.environ.get("D5_CLEAN_GAME",
                            "/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)"))
DB = "Data/Database/Database_0.dat"
SE = "Data/Sound_SE/Sound_SE_0.dat"
ARC = "Sound_SE/Sound_SE_0.dat"


def clip(i):
    t = np.arange(2400) / 22050
    return (0.3 * np.sin(2 * np.pi * (200 + 10 * i) * t)).astype(np.float32), 22050


@unittest.skipUnless((STEAM / SE).exists(), "clean Disgaea 5 copy not found (D5_CLEAN_GAME)")
class ReinstallKeepsDisplacedMember(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="install1128b-")
        self.game = os.path.join(self.tmp, "game")
        os.makedirs(os.path.join(self.game, "Data"))
        for n in os.listdir(STEAM):
            if n not in ("Data", "disgaea5.exe"):
                os.symlink(STEAM / n, os.path.join(self.game, n))
        shutil.copyfile(STEAM / "disgaea5.exe", os.path.join(self.game, "disgaea5.exe"))
        for n in os.listdir(STEAM / "Data"):
            if n not in ("Database", "Sound_SE"):
                os.symlink(STEAM / "Data" / n, os.path.join(self.game, "Data", n))
        for rel in (DB, SE):
            os.makedirs(os.path.dirname(os.path.join(self.game, rel)), exist_ok=True)
            shutil.copyfile(STEAM / rel, os.path.join(self.game, rel))
        self.kit = os.path.join(self.tmp, "kit")
        self.mod = modsys.Mod(os.path.join(self.tmp, "mods", "T_Sounds"))
        self.mod.save_meta()
        # 381 -> 461 rows: the directory grows past 0001.vag (the fork has no seadd: raw members instead)
        d = os.path.join(self.mod.folder, "files", "Sound_SE", "Sound_SE_0.dat")
        os.makedirs(d, exist_ok=True)
        for i in range(80):
            with open(os.path.join(d, f"{2012 + i:04d}.vag"), "wb") as f:
                f.write(bytes([i]) * (4096 + 16 * i))
        self.vanilla = sound.PsfsPack(str(STEAM / SE))

    def tearDown(self):
        self.vanilla.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def install(self, vanilla_dir=None):
        inst = modsys.Installer(self.game, self.kit, log=lambda *_: None, vanilla_dir=vanilla_dir)
        fs = GameFS(self.game, backup_resolver=inst.backup_resolver)
        inst.install(fs, modsys.build(fs, [self.mod], log=lambda *_: None))
        return inst

    def game_members_equal(self):
        live = sound.PsfsPack(os.path.join(self.game, SE))
        try:
            return [e.name for e in self.vanilla.entries if live.read(e.name) != self.vanilla.read(e.name)]
        finally:
            live.close()

    def test_first_member_is_displaced(self):
        self.install()
        live = sound.PsfsPack(os.path.join(self.game, SE))
        try:
            self.assertGreater(16 + len(live.entries) * sound.entry_size(live.magic), self.vanilla.by_name["0001.vag"].offset)
            self.assertNotEqual(live.by_name["0001.vag"].offset, self.vanilla.by_name["0001.vag"].offset)
        finally:
            live.close()
        self.assertEqual(self.game_members_equal(), [])

    def test_second_install_keeps_every_game_member(self):
        self.install()
        self.install()                                   # restore + install again, as every kit install does
        self.assertEqual(self.game_members_equal(), [])
        self.install()
        self.assertEqual(self.game_members_equal(), [])

    def test_backup_reads_serve_vanilla_bytes(self):
        inst = self.install()
        fs = GameFS(self.game, backup_resolver=inst.backup_resolver)
        self.assertEqual(fs.pack(ARC).read("0001.vag"), self.vanilla.read("0001.vag"))

    def test_short_prefix_is_refused_then_rebuilt_from_a_pristine_copy(self):
        self.install()
        inst = modsys.Installer(self.game, self.kit, log=lambda *_: None)
        hp = inst._bfile(ARC, ".hdr")
        with open(hp, "rb") as f:
            prefix = f.read()
        with open(hp, "wb") as f:                        # what a kit before this fix saved: the directory only
            f.write(prefix[:sound.header_length(str(STEAM / SE))])
        with self.assertRaises(Exception):              # no pristine copy: refused, nothing relocated from garbage
            self.install()
        modsys.Installer(self.game, self.kit, log=lambda *_: None).restore(ARC)
        self.install(vanilla_dir=str(STEAM))             # rebuilt from the clean copy
        self.assertEqual(self.game_members_equal(), [])
        with open(hp, "rb") as f:
            self.assertEqual(len(f.read()), modsys.DIR_PROTECT)


if __name__ == "__main__":
    unittest.main()
