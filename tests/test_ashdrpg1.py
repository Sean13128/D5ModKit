"""ASHDRPG1: a character row at class id 1000+ (D4 Ash 18160 in the Outfits list) takes Disgaea RPG sprites by
'Moves like' (offline, synthetic tables; nothing reads the game or the installed kit)."""
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

from d5lib import colorvariants, drpg, drpgmap, modsys, outfits, ownanim
from test_drpg_outfits_k4 import Row, Table, row


class AshDrpgTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ashdrpg1-")
        self.addCleanup(self.tmp.cleanup)
        self.mod = modsys.Mod(str(Path(self.tmp.name) / "mod"))
        self.fs, self.written, self.clones = Mock(), {}, []
        st = ExitStack()
        self.addCleanup(st.close)
        p = st.enter_context
        self.ed = Table([row(18160, sprite=616, colour=18160, name_EN="Ash"), row(40, sprite=40, colour=40, height=52)])
        self.van = Table([row(40, sprite=40, colour=40, height=52)])
        self.jed = Table([])
        p(patch.object(outfits, "_char_tables", side_effect=lambda fs, mod: (self.van, self.ed)))
        p(patch.object(outfits, "_jobrank_tables", side_effect=lambda fs, mod: (Table([]), self.jed)))
        p(patch.object(outfits, "_free_generic_family", return_value=21000))
        p(patch.object(outfits.dbpatch, "diff_table", return_value={}))
        p(patch.object(drpg, "unit_sheets", return_value=None))
        p(patch.object(drpg, "unit_extras", return_value={}))
        p(patch.object(drpgmap, "own_map_path", return_value=str(Path(__file__))))
        p(patch.object(drpgmap, "load_hands", return_value={}))
        self.build = p(patch.object(drpgmap, "build", return_value=(Mock(to_bytes=lambda: b"body"), {})))
        p(patch.object(ownanim, "with_id", return_value=Mock(to_bytes=lambda: b"copy")))
        p(patch.object(outfits.sprites, "motion_block", return_value=None))
        p(patch.object(outfits.sprites, "sprite_vpath", return_value="x"))
        p(patch.object(outfits.anm, "parse", return_value=Mock()))
        p(patch.object(outfits, "save_source"))
        p(patch.object(outfits, "_save_parts"))
        p(patch.object(colorvariants, "repartition", return_value={}))
        p(patch.object(outfits, "_resident_icon", return_value=None))
        p(patch.object(outfits, "_clone", side_effect=lambda fs, mod, s, d: self.clones.append((s, d)) or True))
        p(patch.object(self.mod, "write_file", side_effect=self.written.__setitem__))

    def test_class_row_needs_a_template(self):
        self.assertTrue(outfits.class_needs_template(self.fs, self.mod, 18160))
        self.assertFalse(outfits.class_needs_template(self.fs, self.mod, 40))     # a unique below 1000
        self.assertFalse(outfits.class_needs_template(self.fs, self.mod, 18170))  # no such row

    def test_without_template_it_says_what_to_choose(self):
        with self.assertRaisesRegex(ValueError, "moves like"):
            outfits.create_drpg_outfit(self.fs, self.mod, 18160, 20091, "X", log=lambda *_: None)

    def test_outfit_for_ash_builds(self):
        r = outfits.create_drpg_outfit(self.fs, self.mod, 18160, 20091, "Beach", log=lambda *_: None, template=40)
        self.assertEqual((r["slot"], r["sprite"]), (21000, 21000))
        twin = self.ed.find(21000)
        self.assertEqual((twin["sprite_id"], twin["height"]), (21000, 52))        # the template's body
        self.assertEqual(self.build.call_args[0][2], 40)                          # the template's poses
        self.assertEqual(outfits.load(self.mod), [[18160, 21000]])
        self.assertIn("Anime/ANM_HI_JP.dat/anm21001.lzs", self.written)
        self.assertEqual(outfits.load_own(self.mod), [21000, 21001])
        self.assertIn((10040, 31000), self.clones)


if __name__ == "__main__":
    unittest.main()
