"""D1CSOUND1: a new sound effect is an SE archive member plus a row in the SE table; real bytes, with negative controls.

Built on the clean Steam copy (skipped without it): the mod is installed into a scratch copy of the two files the
feature touches (Database_0.dat, Sound_SE_0.dat), then the installed files are read back the way the game reads them:
the table through sound_se_table_lookup's own steps, the archive by name.
"""
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

from d5lib import database, modsys, seadd, sfx, sound
from d5lib.gamefs import GameFS

STEAM = Path(os.environ.get("D5_CLEAN_GAME",
                            "/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)"))
DB = "Data/Database/Database_0.dat"
SE = "Data/Sound_SE/Sound_SE_0.dat"


def tone(freq, seconds, rate=22050):
    t = np.arange(int(seconds * rate)) / rate
    return (0.5 * np.sin(2 * np.pi * freq * t) * np.exp(-3 * t)).astype(np.float32), rate


class Pure(unittest.TestCase):
    def test_loop_rule_is_the_games_unsigned_test(self):
        # sound_se_play: (0x3b5 < id - 0x426) - 1 as unsigned: -1 (loop) for 1062..2011
        self.assertEqual([seadd.loops(i) for i in (1, 909, 1061, 1062, 2011, 2012, 2500, 70000)],
                         [False, False, False, True, True, False, False, False])
        self.assertEqual(seadd.NEW_FIRST, 2012)

    def test_ids_below_the_game_max_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            mod = modsys.Mod(os.path.join(d, "m"))
            for bad in (5, 1062, 2011):
                with self.assertRaises(ValueError):
                    seadd.add_clips(mod, {bad: tone(440, 0.1)})
            self.assertEqual(mod.list_files(), [])

    def test_lookup_emulation(self):
        rows = b"".join(struct.pack("<IBBHII", i, 1, 0, 0, 48000, 25) for i in (9, 3, 7))     # unsorted: qsort first
        table = struct.pack("<I", 3) + rows
        self.assertEqual(struct.unpack_from("<I", seadd.lookup(table, 7))[0], 7)
        self.assertIsNone(seadd.lookup(table, 8))
        self.assertIsNone(seadd.lookup(table, 0))


@unittest.skipUnless((STEAM / DB).exists(), "clean Disgaea 5 copy not found (D5_CLEAN_GAME)")
class RealGame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="d1csound1-")
        cls.game = os.path.join(cls.tmp, "game")
        os.makedirs(os.path.join(cls.game, "Data"))
        for name in os.listdir(STEAM):                 # everything else is read through links (the build reads many files)
            if name == "disgaea5.exe":                 # the install also writes the kit's own exe patches
                shutil.copyfile(STEAM / name, os.path.join(cls.game, name))
            elif name != "Data":
                os.symlink(STEAM / name, os.path.join(cls.game, name))
        for name in os.listdir(STEAM / "Data"):
            if name not in ("Database", "Sound_SE"):
                os.symlink(STEAM / "Data" / name, os.path.join(cls.game, "Data", name))
        for rel in (DB, SE):                           # the two files the feature writes are copies
            os.makedirs(os.path.dirname(os.path.join(cls.game, rel)), exist_ok=True)
            shutil.copyfile(STEAM / rel, os.path.join(cls.game, rel))
        cls.kit = os.path.join(cls.tmp, "kit")
        cls.clips = {2012: tone(440, 0.30), 2013: tone(880, 0.20, 44100), 2014: tone(220, 0.5, 48000)}
        mod = modsys.Mod(os.path.join(cls.tmp, "mods", "T_Sounds"))
        mod.save_meta()
        seadd.add_clips(mod, cls.clips)
        cls.fs = GameFS(cls.game)
        cls.vanilla_table = cls.fs.read("Database/Database_0.dat/Sound_SE_0.dat")
        logs = []
        ctx = modsys.build(cls.fs, [mod], log=logs.append)
        inst = modsys.Installer(cls.game, cls.kit, log=lambda *_: None)
        inst.install(cls.fs, ctx)
        cls.logs = logs
        cls.fs = GameFS(cls.game)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def table(self):
        return self.fs.read("Database/Database_0.dat/Sound_SE_0.dat")

    def test_vanilla_is_what_the_survey_says(self):
        n = struct.unpack_from("<H", self.vanilla_table, 0)[0]
        self.assertEqual(n, 381)
        self.assertIsNone(seadd.lookup(self.vanilla_table, 2012))               # negative control: no row, no sound
        self.assertIsNotNone(seadd.lookup(self.vanilla_table, 2011))

    def test_rows_found_by_the_games_lookup(self):
        t = self.table()
        self.assertEqual(struct.unpack_from("<H", t, 0)[0], 381 + 3)
        for sid in self.clips:
            r = seadd.lookup(t, sid)
            self.assertIsNotNone(r, sid)
            sid_, flag, loop, pad, rate, vol = struct.unpack("<IBBHII", r)
            self.assertEqual((sid_, loop, rate, vol), (sid, 0, 48000, seadd.VOLUME))
            self.assertFalse(seadd.loops(sid))
        self.assertIsNone(seadd.lookup(t, 2015))                                # one past the last new id
        for sid in (1, 909, 1062, 2011):                                        # the game's own rows are untouched
            self.assertEqual(seadd.lookup(t, sid), seadd.lookup(self.vanilla_table, sid))

    def test_archive_members_decode_to_the_source(self):
        pack = sound.PsfsPack(os.path.join(self.game, SE))
        try:
            self.assertEqual(len(pack.entries), 381 + 3)
            for sid, (pcm, rate) in self.clips.items():
                se = sound.parse_se(pack.read(f"{sid:04d}.vag"))
                dec, drate = sfx.decode_msadpcm(se["wav"])
                dec = dec.mean(axis=1) if dec.ndim == 2 else dec
                self.assertEqual(drate, 48000)
                ref = sfx.resample(pcm, rate)
                n = min(len(ref), len(dec))
                self.assertLess(abs(len(ref) - len(dec)), 600)                  # same length (block padding only)
                err = ref[:n] - dec[:n]
                snr = 10 * np.log10(float(np.sum(ref[:n] ** 2)) / max(1e-12, float(np.sum(err ** 2))))
                self.assertGreater(snr, 25, (sid, snr))                          # MS-ADPCM is lossy, not wrong
            # negative control: the wrong clip is nothing like it
            se = sound.parse_se(pack.read("2013.vag"))
            dec, _ = sfx.decode_msadpcm(se["wav"])
            dec = dec.mean(axis=1) if dec.ndim == 2 else dec
            ref = sfx.resample(self.clips[2012][0], 22050)
            n = min(len(ref), len(dec))
            self.assertLess(10 * np.log10(float(np.sum(ref[:n] ** 2)) / float(np.sum((ref[:n] - dec[:n]) ** 2))), 10)
        finally:
            pack.close()

    def test_game_members_are_byte_identical_and_names_sorted(self):
        new = sound.PsfsPack(os.path.join(self.game, SE))
        old = sound.PsfsPack(str(STEAM / SE))
        try:
            self.assertEqual(new.names(), sorted(new.names()))
            for e in old.entries:
                self.assertEqual(new.read(e.name), old.read(e.name), e.name)
        finally:
            new.close()
            old.close()

    def test_whole_table_still_parses(self):
        tab = database.load_table("Sound_SE_0.dat", self.table())
        self.assertEqual(len(tab.rows), 384)
        self.assertEqual(sorted(r["id"] for r in tab.rows)[-4:], [2011, 2012, 2013, 2014])


if __name__ == "__main__":
    unittest.main()
