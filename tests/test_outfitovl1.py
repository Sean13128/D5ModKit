"""OUTFITOVL1: an outfit can have an Overload of its own (`own_fields` group `overload`).

The game reads a unit's Overload from the class row it currently wears (0x14015DBF0 -> char.dat +0xCC), so the outfit
row only has to keep its own id: no switch hook, no unit copy, no outfitapply mask.  Offline, synthetic rows only.

Prior art: tests/test_outfit_own_fields.py (the own-fields dialog test), tests/test_drpg_k5_modshare.py (the pack
fixture), d5lib/outfitapply.masks, d5lib/modshare._apply.
"""
import contextlib
import json
import os
import tempfile
import unittest
from unittest import mock

from d5lib import outfitapply, outfits, modshare, modsys


class Row(dict):
    def set(self, key, value):
        self[key] = value


def char_row(cid, **kw):
    r = {f for g in outfits.OWN_GROUPS.values() for f in g[1]}
    r = {f: 0 for f in r}
    r.update(id=cid, sprite_id=cid, color_id=cid, body_type=0, voice_id=0, evility_count=0, name_EN=f"row{cid}",
             learn1_skill=0)
    r.update(kw)
    return Row(r)


def rows():
    base = char_row(10, overload_id=1)
    a = char_row(470, sprite_id=14600, color_id=470, overload_id=1)
    b = char_row(480, sprite_id=14610, color_id=480, overload_id=1)
    return {10: base, 470: a, 480: b}


class FollowTests(unittest.TestCase):
    def test_no_declaration_follows_the_character(self):
        r = rows()
        r[10].set("overload_id", 7)                  # a mod changed the character's Overload
        outfits._follow_base(r, [[10, 470], [10, 480]])
        self.assertEqual((r[470]["overload_id"], r[480]["overload_id"]), (7, 7))

    def test_own_overload_is_kept_and_the_other_outfit_follows(self):
        r = rows()
        own = {470: {"overload": {"overload_id": 300}}}
        outfits._follow_base(r, [[10, 470], [10, 480]], (), own)
        self.assertEqual(r[470]["overload_id"], 300)
        self.assertEqual(r[480]["overload_id"], 1)

    def test_own_zero_means_no_overload(self):
        r = rows()
        outfits._follow_base(r, [[10, 470]], (), {470: {"overload": {"overload_id": 0}}})
        self.assertEqual(r[470]["overload_id"], 0)

    def test_the_humanoid_template_keep_is_overridden_by_an_own_overload(self):
        # a mixed look (monster body of a humanoid character or back) keeps HUMANOID_FIELDS from its body template,
        # overload included; an own overload still wins
        r = rows()
        r[470].set("body_type", 1)
        r[470].set("overload_id", 66)                # the body template's (donor's)
        outfits._follow_base(r, [[10, 470]], (), {470: {"overload": {"overload_id": 300}}})
        self.assertEqual(r[470]["overload_id"], 300)
        self.assertEqual(r[470]["body_type"], 1)     # the body still follows its template

    def test_the_overload_group_alone_builds_no_switch_hook(self):
        own = {470: {"overload": {"overload_id": 300}}}
        self.assertEqual(outfitapply.masks(own), {})
        masks = outfitapply.masks({**own, 480: {"movement": {"MOV": 3}}})
        self.assertEqual(masks, {480: outfitapply.OWN_BITS["movement"]})


class ImporterRuleTests(unittest.TestCase):
    def test_a_look_of_a_game_character_follows_it(self):
        van = [{"id": 10}, {"id": 510}]
        self.assertIsNone(outfits.look_own_overload(van, 510))

    def test_a_look_of_an_added_character_gets_no_donor_overload(self):
        van = [{"id": 10}]                          # 102 is the importer's Zed row: built on a motion donor
        self.assertEqual(outfits.look_own_overload(van, 102), 0)
        self.assertEqual(outfits.OWN_GROUPS["overload"], ("Overload", ("overload_id",)))


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="outfitovl1-")
        self.addCleanup(self.tmp.cleanup)
        self.mod = modsys.Mod(str(__import__("pathlib").Path(self.tmp.name) / "pack"))
        outfits.save(self.mod, [[10, 470], [10, 480]])

    def test_own_overload_round_trips(self):
        g = outfits.set_own_fields(self.mod, 470, {"overload": {"overload_id": 300, "bogus": 1}})
        self.assertEqual(g, {"overload": {"overload_id": 300}})
        self.assertEqual(outfits.load_own_fields(self.mod), {470: {"overload": {"overload_id": 300}}})
        self.assertEqual([int(p[1]) for p in outfits.load(self.mod)], [470, 480])   # pairs untouched

    def test_an_editor_save_keeps_it(self):
        outfits.set_own_fields(self.mod, 480, {"overload": {"overload_id": 0}})
        outfits.save(self.mod, outfits.load(self.mod))
        self.assertEqual(outfits.load_own_fields(self.mod), {480: {"overload": {"overload_id": 0}}})


# ---------------------------------------------------------------------------------------------- modshare remap
ICON_64 = 817


class Vanilla:
    def __init__(self, ids):
        self.rows = [{"id": int(i), "char_id": int(i), "sort_order": int(i)} for i in ids]

    def find(self, i):
        return next((r for r in self.rows if r["id"] == int(i)), None)


class FS:
    def read(self, vpath):
        return b""


def make_pack(root, name, cls, art, base=94):
    mod = modsys.Mod(os.path.join(root, name))
    mod.meta.update({"name": name, "version": "1.0"})
    mod.save_meta()
    mod.save_patch("db", "char.dat.json", {"table": "char.dat", "added": [
        {"id": cls, "name_EN": "Zed", "sprite_id": art, "color_id": art, "overload_id": 0}]})
    mod.save_patch("db", "OverlordSkill.dat.json", {"table": "OverlordSkill.dat", "added": [
        {"id": 300, "name_EN": "Zed's Own", "script_id": 300}]})
    mod.save_patch("outfits", "outfits.json", {
        "pairs": [[base, cls]],
        "colours": {str(cls): art},
        "own_sprites": [art, art + 1],
        "own_fields": {str(cls): {"overload": {"overload_id": 300}}},
    })
    for n in (art, art + 1):
        mod.write_file(f"Anime/ANM_HI_JP.dat/anm{n:05d}.lzs", b"")
    return mod


class ModshareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="outfitovl1-share-")
        self.addCleanup(self.tmp.cleanup)
        self.van = Vanilla([1, 2, 3, 94])
        self.patches = contextlib.ExitStack()
        self.addCleanup(self.patches.close)
        self.patches.enter_context(mock.patch("d5lib.database.load_table",
                                              lambda name, _b: Vanilla(range(13000))))
        self.patches.enter_context(mock.patch("d5lib.sprites.used_sprite_numbers", lambda fs: set()))

    def test_an_outfits_own_overload_moves_with_the_overload_claim(self):
        pkg = make_pack(self.tmp.name, "pkg", 30100, 14000)
        modshare.apply(pkg, {"overload": {300: 350}})
        d = json.loads(json.dumps(pkg.load_patch("outfits", "outfits.json")))
        self.assertEqual(d["own_fields"]["30100"]["overload"]["overload_id"], 350)
        row = pkg.load_patch("db", "char.dat.json")["added"][0]
        self.assertEqual(row["overload_id"], 0)            # the row itself has none (the own value is the claim)
        ovl = pkg.load_patch("db", "OverlordSkill.dat.json")["added"][0]
        self.assertEqual(ovl["id"], 350)

    def test_an_unmoved_overload_is_left_alone(self):
        pkg = make_pack(self.tmp.name, "pkg", 30100, 14000)
        modshare.apply(pkg, {"class": {30100: 30101}})
        d = pkg.load_patch("outfits", "outfits.json")
        self.assertEqual(d["own_fields"]["30101"]["overload"]["overload_id"], 300)


# ---------------------------------------------------------------------------------------------- GUI dialog
class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="outfitovl1-ui-")
        self.addCleanup(self.tmp.cleanup)
        self.mod = modsys.Mod(str(__import__("pathlib").Path(self.tmp.name) / "pack"))
        outfits.save(self.mod, [[10, 470]])
        from types import SimpleNamespace
        self.svc = SimpleNamespace(table=lambda m: SimpleNamespace(rows=list(rows().values())),
                                   ref_tooltips=lambda m: {})

    def dialog(self):
        from unittest.mock import patch
        from d5gui import outfitown
        names = {1: "Killia's", 300: "Zed's Own"}
        with patch("d5gui.pages.characters.table_names", lambda svc, m: names):
            return outfitown.OwnFieldsDialog(self.svc, self.mod, 10, 470, "Hero", "Awakened")

    def test_the_picker_lists_the_overloads_and_starts_on_the_characters(self):
        d = self.dialog()
        w = d.widgets["overload_id"][1]
        self.assertEqual(w.value(), 1)                        # the character's Overload, prefilled
        self.assertGreaterEqual(w.findText("300 · Zed's Own"), 0)

    def test_ticking_the_group_saves_the_chosen_overload(self):
        d = self.dialog()
        self.assertEqual(d.save(), {})
        d.groups["overload"].setChecked(True)
        d.widgets["overload_id"][1].set_value(300)
        self.assertEqual(d.save(), {"overload": {"overload_id": 300}})
        self.assertEqual(outfits.load_own_fields(self.mod), {470: {"overload": {"overload_id": 300}}})

    def test_none_is_an_own_value(self):
        d = self.dialog()
        d.groups["overload"].setChecked(True)
        d.widgets["overload_id"][1].set_value(0)
        self.assertEqual(d.save(), {"overload": {"overload_id": 0}})


if __name__ == "__main__":
    unittest.main()
