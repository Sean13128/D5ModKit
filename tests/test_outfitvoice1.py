"""OUTFITVOICE1: Disgaea RPG outfit looks of D5's own characters get their own voices (synthetic banks only).

Pack shape = DRPG_Outfits_*: outfit rows added by the pack, pairs [base, row], drpg_units.json {look: row}.
Base look 2 (the character's own recordings); look 39 = the same waves (follows), look 96 = 2's waves + new ones
(own), looks 40 and 181 = the same new recordings (one shared voice), look 50 = only a silent placeholder (follows),
look 60 = no bank (follows)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from d5lib import drpgvoice as dv
from d5lib import importcore, outfits, voices

from test_drpgvoice import mk_acb, mk_awb, mk_bundle, tone  # noqa: E402

CUES = ("voice_attack", "voice_damage", "voice_dead", "voice_sp01")


def bank(folder, look, waves):
    """a bank whose cues play `waves` (bytes) in order"""
    d = folder / dv.BANKS / str(look)
    d.mkdir(parents=True)
    cues = {c: [i] for i, c in enumerate(CUES[:len(waves)])}
    (d / f"{look}_acb").write_bytes(mk_bundle(mk_acb(cues)))
    (d / f"{look}_awb").write_bytes(mk_bundle(mk_awb(dict(enumerate(waves)))))


def wav(tag, n):
    return b"HCA\0" + bytes([tag, n]) * 6


class OutfitVoices(unittest.TestCase):
    ROWS = {39: 473, 40: 474, 96: 475, 181: 476, 50: 477, 60: 478}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.source = root / "source"
        base = [wav(1, i) for i in range(4)]
        new = [wav(2, i) for i in range(4)]
        bank(self.source, 2, base)
        bank(self.source, 39, base)
        bank(self.source, 96, base[:3] + [wav(3, 0)])
        bank(self.source, 40, new)
        bank(self.source, 181, new)
        bank(self.source, 50, [wav(9, 0)])
        self.mod = root / "DRPG_Outfits_Test"
        (self.mod / "patches/db").mkdir(parents=True)
        (self.mod / "patches/outfits").mkdir(parents=True)
        (self.mod / "mod.json").write_text(json.dumps(dict(name="DRPG Outfits Test", requires=["Outfit_System"])))
        (self.mod / "patches/db/char.dat.json").write_text(json.dumps(dict(
            table="char.dat", added=[dict(id=r, voice_id=10) for r in self.ROWS.values()])))
        self.outfits_doc = dict(pairs=[[10, r] for r in self.ROWS.values()], names={"474": "Tyrant"})
        (self.mod / "patches/outfits/outfits.json").write_text(json.dumps(self.outfits_doc, indent=1))
        (self.mod / "patches/outfits/drpg_units.json").write_text(json.dumps({str(k): v for k, v in self.ROWS.items()}))
        # wave tag 9 is the source's silent placeholder
        self.decode = mock.patch.object(dv, "decode_hca", lambda hca: tone(0.05, 0) if hca[4] == 9 else tone())
        self.decode.start()
        self.lease = {40: 7300, 96: 7301, 50: 7302}

    def tearDown(self):
        self.decode.stop()
        self.tmp.cleanup()

    def rows(self):
        return {r["id"]: r["voice_id"] for r in json.loads((self.mod / "patches/db/char.dat.json").read_text())["added"]}

    def test_plan_groups_same_recordings_and_keeps_base_and_missing_banks_on_the_character(self):
        pl = dv.plan_outfit_voices(self.mod, self.source, 2)
        d = {e["look"]: (e["decision"], e["group"]) for e in pl["looks"]}
        self.assertEqual(d, {39: ("base", None), 40: ("own", 40), 50: ("own", 50), 60: ("base", None),
                             96: ("own", 96), 181: ("own", 40)})
        self.assertEqual(pl["groups"], {40: [40, 181], 50: [50], 96: [96]})
        self.assertIn("same recordings", next(e["reason"] for e in pl["looks"] if e["look"] == 39))

    def test_apply_imports_one_voice_per_group_declares_own_rows_and_passes_the_gate(self):
        r = dv.apply_outfit_voices(self.mod, self.source, 2, lease=self.lease, names={474: "Test (Tyrant)"})
        self.assertEqual(self.rows(), {473: 10, 474: 7300, 475: 7301, 476: 7300, 477: 10, 478: 10})
        doc = json.loads((self.mod / "patches/outfits/outfits.json").read_text())
        self.assertEqual(doc["own_voice"], [474, 475, 476])
        self.assertEqual(doc["names"], self.outfits_doc["names"])
        data = json.loads((self.mod / "patches/voices/voices.json").read_text())["voices"]
        self.assertEqual(sorted(data), ["7300", "7301"])                    # 50 (silent) imported nothing
        self.assertTrue(data["7300"]["name"].startswith("Test (Tyrant)"))
        self.assertEqual([v["looks"] for v in r["voices"]], [[40, 181], [96]])
        silent = next(e for e in r["looks"] if e["look"] == 50)
        self.assertEqual(silent["decision"], "base")
        self.assertIn("no audible", silent["reason"])
        ok, problems, _ = dv.voice_gate(self.mod)
        self.assertTrue(ok, problems)
        self.assertEqual(importcore.mod_claims(self.mod)["voice"], {7300, 7301})
        self.assertTrue((self.mod / "patches/voices" / dv.OUTFIT_RECEIPT).is_file())

    def test_follow_base_keeps_only_the_declared_rows(self):
        dv.apply_outfit_voices(self.mod, self.source, 2, lease=self.lease)
        from d5lib import modsys

        class R(dict):
            def keys(self):
                return list(super().keys())

            def set(self, k, v):
                self[k] = v

        own = outfits.load_own_voice(modsys.Mod(str(self.mod)))
        rows = {10: R(id=10, voice_id=10, body_type=0, sprite_id=1, color_id=0)}
        for rid, v in self.rows().items():
            rows[rid] = R(id=rid, voice_id=v, body_type=0, sprite_id=rid, color_id=0)
        rows[10]["voice_id"] = 15                         # a mod changes the character's voice
        outfits._follow_base(rows, [[10, r] for r in self.ROWS.values()], own)
        self.assertEqual({r: rows[r]["voice_id"] for r in self.ROWS.values()},
                         {473: 15, 474: 7300, 475: 7301, 476: 7300, 477: 15, 478: 15})

    def test_rerun_is_stable_and_base_mode_restores_the_old_pack(self):
        before = {p.relative_to(self.mod): p.read_bytes() for p in self.mod.rglob("*") if p.is_file()}
        dv.apply_outfit_voices(self.mod, self.source, 2, lease=self.lease)
        first = sorted(p.name for p in (self.mod / "patches/voices").iterdir())
        dv.apply_outfit_voices(self.mod, self.source, 2, lease=self.lease)
        self.assertEqual(sorted(p.name for p in (self.mod / "patches/voices").iterdir()), first)
        dv.apply_outfit_voices(self.mod, self.source, 2, mode="base")
        self.assertFalse((self.mod / "patches/voices").exists())
        self.assertEqual(self.rows(), {r: 10 for r in self.ROWS.values()})
        after = {p.relative_to(self.mod): p.read_bytes() for p in self.mod.rglob("*") if p.is_file()}
        self.assertEqual(set(after), set(before))
        self.assertEqual(json.loads(after[Path("patches/outfits/outfits.json")]), self.outfits_doc)

    def test_a_declaration_the_user_made_for_another_row_is_kept(self):
        doc = dict(self.outfits_doc, own_voice=[999])
        doc["pairs"].append([10, 999])
        (self.mod / "patches/outfits/outfits.json").write_text(json.dumps(doc))
        dv.apply_outfit_voices(self.mod, self.source, 2, lease=self.lease)
        self.assertEqual(json.loads((self.mod / "patches/outfits/outfits.json").read_text())["own_voice"],
                         [474, 475, 476, 999])

    def test_a_group_without_a_lease_follows_and_is_reported(self):
        r = dv.apply_outfit_voices(self.mod, self.source, 2, lease={96: 7301})
        self.assertEqual(self.rows()[474], 10)
        self.assertTrue(any("no recorded outfit voice lease" in k["reason"] for k in r["not_imported"]))
        self.assertTrue(dv.voice_gate(self.mod)[0])

    def test_lease_allocation_is_recorded_unique_and_in_the_drpg_block(self):
        f = Path(self.tmp.name) / "leases.json"
        got = dv.allocate_outfit_leases({(40, "A"), (96, "A")}, path=f)
        again = dv.allocate_outfit_leases({(40, "A"), (96, "A"), (5, "B")}, path=f)
        self.assertEqual({k: again[k] for k in got}, got)
        self.assertEqual(len(set(again.values())), 3)
        self.assertTrue(set(again.values()).isdisjoint(dv.leases().values()))
        self.assertTrue(all(7000 <= v <= 7499 for v in again.values()))


class RecordedLeases(unittest.TestCase):
    def test_recorded_outfit_leases_are_unique_outside_the_core_leases_and_claimed(self):
        ol = dv.outfit_leases()
        if not ol:
            self.skipTest("no outfit voice leases recorded")
        ids = [v for v, _m in ol.values()]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(set(ids).isdisjoint(dv.leases().values()))
        self.assertTrue(all(7000 <= v <= 7499 for v in ids))
        self.assertTrue(all(m.startswith("DRPG_Outfits_") for _v, m in ol.values()))
        claimed = {i for s, _o, c in importcore.lease_claims() if s == "drpg-outfit-voice" for i in c.get("voice", ())}
        self.assertEqual(claimed, set(ids))


if __name__ == "__main__":
    unittest.main()
