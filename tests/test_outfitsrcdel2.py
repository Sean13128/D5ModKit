"""OUTFITSRCDEL2: deleting a mod that defines evilities/skills/a voice another mod's outfit copied, and the install warning.

An outfit made with Outfits > Edit > Own... > Copy values from stores plain ids in `outfits.json` `own_fields`
(evilities, learned skills, ...) and its own voice id (`own_voice` + its added char.dat row).  Deleting the source
character row is safe (OUTFITSRCDEL1); deleting the mod that DEFINES those ids leaves the outfit pointing at rows
that are gone.  Offline, synthetic mods; the build test uses the clean Steam data read-only when present.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path

from d5lib import modsys, outfits

INSTALLED = "/Volumes/Data/Projects/D5/Local/Installed D5ModKit/mods"
GAME = "/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)"

CORE_ID = "Core_Character"
OUTFIT_ID = "Outfits_Pack"


def _kit(tmp):
    mm = modsys.ModManager(str(tmp))
    return mm


def _core(mm):
    m = mm.create("Core Character")
    m.save_patch("db", "Skill.dat.json", {"table": "Skill.dat", "added": [{"id": 90001, "name_EN": "Copied"}]})
    m.save_patch("evilities", "evilities.json", {"evilities": {"90001": {"family": "stats", "effects": []}}})
    m.save_patch("db", "magic.dat.json", {"table": "magic.dat", "added": [{"id": 91001, "name_EN": "Skill"}]})
    m.save_patch("voices", "voices.json", {"voices": {"7777": {"name": "Copied Voice", "lines": []}}})
    m.save_patch("overloads", "overloads.json", {"overloads": {"300": {"like": 1}}})
    return m


def _outfit(mm):
    m = mm.create("Outfits Pack")
    m.save_patch("outfits", "outfits.json", {
        "pairs": [[700, 156]], "names": {"156": "Summoner"},
        "own_fields": {"156": {
            "evilities": {"evility1": 90001, "evility2": 0, "evility3": 0, "evility4": 0},
            "skills": {"learn1_skill": 91001, "learn1_level": 8},
            "overload": {"overload_id": 300}}},
        "own_voice": [156]})
    m.save_patch("db", "char.dat.json", {"table": "char.dat", "added": [{"id": 156, "voice_id": 7777}]})
    return m


class DeletionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="outfitsrcdel2-")
        self.addCleanup(self.tmp.cleanup)
        self.mm = modsys.ModManager(self.tmp.name)
        self.core, self.outfit = _core(self.mm), _outfit(self.mm)

    def kinds(self, findings):
        return sorted((f.mod_id, f.slot, f.outfit, f.kind, f.id) for f in findings)

    def test_findings_list_every_id_only_the_deleted_mod_defines(self):
        found = outfits.deletion_findings(self.mm.all_mods(), {self.core.id})
        self.assertEqual(self.kinds(found), sorted([
            (self.outfit.id, 156, "Summoner", "evility", 90001),
            (self.outfit.id, 156, "Summoner", "skill", 91001),
            (self.outfit.id, 156, "Summoner", "overload", 300),
            (self.outfit.id, 156, "Summoner", "voice", 7777)]))
        self.assertTrue(all(f.mod_name == "Outfits Pack" and f.defined_by == ("Core Character",) for f in found))

    def test_shared_definition_in_another_mod_is_not_broken(self):
        other = self.mm.create("Second Core")
        other.save_patch("db", "Skill.dat.json", {"table": "Skill.dat", "added": [{"id": 90001}]})
        found = outfits.deletion_findings(self.mm.all_mods(), {self.core.id})
        self.assertNotIn("evility", {f.kind for f in found})
        self.assertEqual(len(found), 3)

    def test_ids_the_outfits_own_mod_defines_are_not_flagged(self):
        satisfy = self.mm.create("Satisfy")
        satisfy.save_patch("db", "Skill.dat.json", {"table": "Skill.dat", "added": [{"id": 90001}]})
        satisfy.save_patch("db", "magic.dat.json", {"table": "magic.dat", "added": [{"id": 91001}]})
        satisfy.save_patch("voices", "voices.json", {"voices": {"7777": {"name": "v", "lines": []}}})
        satisfy.save_patch("overloads", "overloads.json", {"overloads": {"300": {"like": 1}}})
        self.assertEqual(outfits.deletion_findings(self.mm.all_mods(), {self.core.id}), [])

    def test_deleting_the_outfit_and_definer_together_is_safe(self):
        self.assertEqual(outfits.deletion_findings(self.mm.all_mods(), {self.core.id, self.outfit.id}), [])

    def test_unrelated_mod_has_no_findings(self):
        other = self.mm.create("Nothing")
        self.assertEqual(outfits.deletion_findings(self.mm.all_mods(), {other.id}), [])

    def test_delete_refuses_until_forced(self):
        folder = os.path.join(self.mm.mods_dir, self.core.id)
        with self.assertRaises(outfits.OutfitDependencyError) as cm:
            self.mm.delete(self.core.id)
        msg = str(cm.exception)
        self.assertIn("Summoner", msg)
        self.assertIn("90001", msg)
        self.assertTrue(os.path.isdir(folder))
        self.mm.delete(self.core.id, force=True)
        self.assertFalse(os.path.exists(folder))
        self.assertTrue(os.path.isdir(os.path.join(self.mm.mods_dir, self.outfit.id)))

    def test_delete_many_checks_the_set_once(self):
        folder = os.path.join(self.mm.mods_dir, self.core.id)
        with self.assertRaises(outfits.OutfitDependencyError):
            self.mm.delete_many([self.core.id])
        self.assertTrue(os.path.isdir(folder))
        self.mm.delete_many([self.core.id, self.outfit.id])
        self.assertFalse(os.path.exists(folder))
        self.assertFalse(os.path.exists(os.path.join(self.mm.mods_dir, self.outfit.id)))

    def test_parsing_and_describing(self):
        mod = self.mm.get(self.outfit.id)
        refs = outfits.outfit_references(mod)
        self.assertEqual({(r.kind, r.id) for r in refs},
                         {("evility", 90001), ("skill", 91001), ("overload", 300), ("voice", 7777)})
        known = {"evility": {90001}, "skill": set(), "voice": {7777}, "overload": set()}
        missing = outfits.missing_refs(refs, known)
        self.assertEqual({(r.kind, r.id) for r in missing}, {("skill", 91001), ("overload", 300)})
        # a table that could not be read (None) does not turn into a warning
        self.assertEqual(outfits.missing_refs(refs, {"evility": None, "skill": None, "voice": None, "overload": None}), [])

    def test_describe_groups_one_outfit(self):
        found = outfits.deletion_findings(self.mm.all_mods(), {self.core.id})
        text = outfits.describe_findings(found)
        self.assertIn("Outfits Pack", text)
        self.assertIn("Summoner", text)
        self.assertIn("90001", text)
        self.assertIn("91001", text)
        self.assertIn("7777", text)
        self.assertEqual(len(text.splitlines()), 1)


@unittest.skipUnless(os.path.isdir(INSTALLED), "installed kit mods not present")
class InstalledPacksTests(unittest.TestCase):
    """The installed DRPG packs: Summoner Adell's outfit copied its evilities from the Summoner Adell character mod."""

    def test_summoner_outfit_warns_when_the_summoner_mod_is_deleted(self):
        mods = [modsys.Mod(os.path.join(INSTALLED, n)) for n in
                ("DRPG_Outfits_Adell", "DRPG_Core_SummonerAdell_166")]
        found = outfits.deletion_findings(mods, {"DRPG_Core_SummonerAdell_166"})
        got = {(f.mod_id, f.slot, f.outfit, f.kind, f.id) for f in found}
        self.assertLessEqual({("DRPG_Outfits_Adell", 163, "Summoner", "evility", i) for i in range(28184, 28188)}, got)
        self.assertEqual(outfits.deletion_findings(mods, {"DRPG_Outfits_Adell"}), [])


@unittest.skipUnless(os.path.isdir(GAME), "clean Disgaea 5 data not available")
class BuildWarningTests(unittest.TestCase):
    """The install build names the outfit and the missing id instead of installing it silently."""

    def test_build_warns_for_each_missing_own_id(self):
        from d5lib.gamefs import GameFS
        tmp = tempfile.TemporaryDirectory(prefix="outfitsrcdel2-build-")
        self.addCleanup(tmp.cleanup)
        mm = modsys.ModManager(tmp.name)
        outfit = mm.create("Outfits Pack")
        outfit.save_patch("outfits", "outfits.json", {
            "pairs": [[700, 470]], "names": {"470": "Summoner"},
            "own_fields": {"470": {
                "evilities": {"evility1": 90001, "evility2": 0, "evility3": 0, "evility4": 0},
                "skills": {"learn1_skill": 91001, "learn1_level": 8},
                "overload": {"overload_id": 300}}},
            "own_voice": [470]})
        outfit.save_patch("db", "char.dat.json", {"table": "char.dat", "added": [
            {"id": 470, "name_EN": "Summoner", "sprite_id": 13180, "color_id": 470, "voice_id": 7777}]})
        system = mm.create("Outfit System")
        system.save_patch("outfits", "system.json", {"system": True})
        fs = GameFS(GAME)
        logs = []
        modsys.build(fs, [modsys.Mod(outfit.folder), modsys.Mod(system.folder)], log=logs.append)
        hits = [l for l in logs if "Summoner" in l and "warning" in l.lower()]
        text = "\n".join(hits)
        for want in ("90001", "91001", "7777", "Outfits Pack"):
            self.assertIn(want, text)
        self.assertGreaterEqual(len(hits), 3)


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class GuiDeleteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="outfitsrcdel2-ui-")
        self.addCleanup(self.tmp.cleanup)
        self.mm = modsys.ModManager(self.tmp.name)
        self.core, self.outfit = _core(self.mm), _outfit(self.mm)

    def page(self, mods):
        from d5gui.pages import home
        from unittest.mock import patch

        class Sig:
            def emit(self, *a):
                pass

        class WS:
            def __init__(ws, mm):
                ws.mods, ws.active_mod, ws.mods_changed, ws.lines = mm, None, Sig(), []

            def set_active_mod(ws, m):
                ws.active_mod = m

            def log(ws, s):
                ws.lines.append(s)

        class Page:
            delete_mod = home.HomePage.delete_mod

            def __init__(self, ws):
                self.ws = ws

            def _mods_to_delete(self):
                return list(mods)

        ws = WS(self.mm)
        p = Page(ws)
        return p

    def test_question_warns_and_no_keeps_everything(self, ):
        from unittest.mock import patch
        from PyQt6.QtWidgets import QMessageBox
        from d5gui import savecleanup
        asked = []
        with patch.object(QMessageBox, "question", lambda parent, title, text, *a: asked.append(text) or QMessageBox.StandardButton.No), \
             patch.object(savecleanup, "mod_info", lambda ws, m: {}), \
             patch.object(savecleanup, "offer", lambda *a, **k: None):
            self.page([self.mm.get(self.core.id)]).delete_mod()
        self.assertEqual(len(asked), 1)
        self.assertIn("Summoner", asked[0])
        self.assertIn("90001", asked[0])
        self.assertTrue(os.path.isdir(os.path.join(self.mm.mods_dir, self.core.id)))

    def test_yes_deletes_the_definer_after_warning(self):
        from unittest.mock import patch
        from PyQt6.QtWidgets import QMessageBox
        from d5gui import savecleanup
        asked = []
        with patch.object(QMessageBox, "question", lambda parent, title, text, *a: asked.append(text) or QMessageBox.StandardButton.Yes), \
             patch.object(savecleanup, "mod_info", lambda ws, m: {}), \
             patch.object(savecleanup, "offer", lambda *a, **k: None):
            self.page([self.mm.get(self.core.id)]).delete_mod()
        self.assertIn("90001", asked[0])
        self.assertFalse(os.path.exists(os.path.join(self.mm.mods_dir, self.core.id)))
        self.assertTrue(os.path.isdir(os.path.join(self.mm.mods_dir, self.outfit.id)))

    def test_multi_delete_of_both_has_no_warning(self):
        from unittest.mock import patch
        from PyQt6.QtWidgets import QMessageBox
        from d5gui import savecleanup
        asked = []
        mods = [self.mm.get(self.core.id), self.mm.get(self.outfit.id)]
        with patch.object(QMessageBox, "question", lambda parent, title, text, *a: asked.append(text) or QMessageBox.StandardButton.Yes), \
             patch.object(savecleanup, "mod_info", lambda ws, m: {}), \
             patch.object(savecleanup, "offer", lambda *a, **k: None):
            self.page(mods).delete_mod()
        self.assertEqual(len(asked), 1)
        self.assertNotIn("90001", asked[0])
        self.assertFalse(os.path.exists(os.path.join(self.mm.mods_dir, self.core.id)))
        self.assertFalse(os.path.exists(os.path.join(self.mm.mods_dir, self.outfit.id)))


if __name__ == "__main__":
    unittest.main()
