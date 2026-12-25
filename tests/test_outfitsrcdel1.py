"""OUTFITSRCDEL1: an outfit with values copied from an imported character, then that character (or its mod) deleted.

Offline, synthetic rows.  Install side = outfits._follow_base (the step that decides what an outfit row keeps)."""
import json
import tempfile
import unittest
from pathlib import Path

from d5lib import dbpatch, modsys, outfits
from tests.test_outfit_own_fields import char_row

CUSTOM_EV, CUSTOM_SKILL = 90001, 91001      # ids only the imported character's pack defines


def rows(with_source=True):
    r = {10: char_row(10, learn_count=0, base_HP=50, evility1=101, evility_count=1),            # Adell
         470: char_row(470, learn_count=0, sprite_id=14600, color_id=470, voice_id=0)}          # "Summoner Adell" outfit
    if with_source:
        r[3000] = char_row(3000, learn_count=1, evility1=CUSTOM_EV, evility_count=1, learn1_skill=CUSTOM_SKILL, voice_id=7777)
    return r


def copied(src):
    """what Outfits > Own > Copy values from stores: evility + skills groups, plain ints"""
    return {470: {"evilities": {f: src[f] for f in dbpatch.EVILITIES},
                  "skills": {f: src[f] for f in outfits.OWN_GROUPS["skills"][1]}}}


class SourceDeletedTests(unittest.TestCase):
    def test_outfit_keeps_values_when_source_character_row_is_gone(self):
        own = copied(rows()[3000])
        before, after = rows(), rows(with_source=False)
        outfits._follow_base(before, [[10, 470]], (), own)
        outfits._follow_base(after, [[10, 470]], (), own)
        for f in list(dbpatch.EVILITIES) + ["evility_count", "learn1_skill"]:
            self.assertEqual(before[470][f], after[470][f], f)
        self.assertEqual(after[470]["evility1"], CUSTOM_EV)
        self.assertEqual(after[470]["learn1_skill"], CUSTOM_SKILL)

    def test_pack_stores_only_ids(self):
        s = json.dumps(copied(rows()[3000]))
        self.assertIn(str(CUSTOM_EV), s)        # no definition travels with the outfit

    def test_deleting_the_character_mod_leaves_outfit_pack_untouched(self):
        with tempfile.TemporaryDirectory() as d:
            m = modsys.Mod(str(Path(d) / "outfitmod")); Path(m.folder).mkdir(parents=True)
            data = {"pairs": [[10, 470]], "own_fields": {"470": copied(rows()[3000])[470]}}
            (Path(m.folder) / "patches").mkdir()
            m.save_patch("outfits", "outfits.json", data)
            src = Path(d) / "charmod"; src.mkdir(); (src / "x").write_text("1")
            import shutil; shutil.rmtree(src)
            self.assertEqual(outfits.load_own_fields(m)[470]["evilities"]["evility1"], CUSTOM_EV)


if __name__ == "__main__":
    unittest.main()
