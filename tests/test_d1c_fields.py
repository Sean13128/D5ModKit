"""D1CFIELDS1: source battle fields reach the built D1C row, and the audit gate catches it when they do not.

Synthetic bytes only (no game data).  The negative controls are the point: the importer used to leave these fields on
the D5 donor row and nothing noticed.  One optional check reads the real table when D1C_SOURCE_ROOT names a romfs folder.
"""
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path

from d5lib import d1cfieldaudit as audit, database, nativeimports, sourcefidelity
from d5lib.importers import _d1c_batch as batch

STRIDE = 224
SAMPLES = {  # id: (move, jump, throw, counter, move type)   the numbers measured in the real table
    1: (6, 20, 5, 2, 0),        # Laharl
    1140: (6, 25, 5, 1, 0),     # Strider (Scout rank)
    1150: (4, 12, 5, 1, 0),     # EDF Soldier
    2180: (6, 20, 0, 2, 1),     # Vampire: cannot lift, flies-ish move type 1
    2580: (7, 40, 0, 3, 2),     # Lamington: move type 2 stays donor
    9000: (0, 0, 0, 0, 0),      # a Cannon-like row: nothing carried but the counter and move type
}


def source_row(cid, move, jump, throw, counter, mtype):
    row = bytearray(STRIDE)
    row[0x4B] = jump
    struct.pack_into("<H", row, 0x5E, cid)
    struct.pack_into("<H", row, 0x66, throw)
    row[0x7C], row[0x7E], row[0x8E] = move, mtype, counter
    return bytes(row)


def table(ids=SAMPLES):
    rows = [source_row(i, *v) for i, v in ids.items()]
    raw = struct.pack("<II", len(rows), len(rows)) + b"".join(rows)
    return raw + b"\0" * ((-len(raw)) % 16)


class DecodeTests(unittest.TestCase):
    def test_carried_values_per_sample(self):
        for cid, (move, jump, throw, counter, mtype) in SAMPLES.items():
            fields, prov = batch.battle_fields(source_row(cid, move, jump, throw, counter, mtype))
            want = {}
            if move: want["MOV"] = move
            if jump: want["JMP"] = jump
            if throw: want["throw"] = throw
            want["counter"] = counter
            if mtype in (0, 1): want["move_type"] = mtype
            self.assertEqual(fields, want, cid)
            self.assertEqual(set(prov), set(fields))
            self.assertTrue(all(p["kind"] == "source-exact" for p in prov.values()))

    def test_offsets_are_not_neighbours(self):
        """Each field is read at its own offset: changing a neighbouring byte must not move it."""
        base = bytearray(source_row(1, 6, 20, 5, 2, 0))
        for off in (0x4A, 0x4C, 0x64, 0x7A, 0x7D, 0x7F, 0x8C, 0x8F):
            row = bytearray(base)
            row[off] = 99
            fields, _ = batch.battle_fields(bytes(row))
            self.assertEqual({k: fields[k] for k in ("MOV", "JMP", "throw", "counter", "move_type")},
                             dict(MOV=6, JMP=20, throw=5, counter=2, move_type=0), hex(off))

    def test_wrong_row_size_is_refused(self):
        with self.assertRaises(ValueError):
            batch.battle_fields(b"\0" * 200)

    def test_parse_table_attaches_the_fields(self):
        rows = batch.parse_table(table(), "test")
        self.assertEqual(rows[0]["battle_fields"]["MOV"], 6)
        self.assertEqual(rows[4]["battle_fields"], dict(MOV=7, JMP=40, counter=3))   # 2580: throw 0 and move type 2 stay donor


class OptionTests(unittest.TestCase):
    def setUp(self):
        # D1CTEXT1: the packet also reads the source description; these rows are synthetic, so there is none
        from unittest import mock
        patcher = mock.patch("d5lib.importers._d1c_text.slots", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        batch.set_options(source_fields=True)

    def table_row(self):
        return batch.parse_table(table(), "test")[0]

    def packet(self):
        row = dict(name="Laharl", title="Overlord", body=1)
        return batch.unique_source_packet(row, self.table_row(), "sha", [])["ranks"][0]

    def test_option_on_adds_battle_fields_to_the_rank(self):
        batch.set_options(source_fields=True)
        rank = self.packet()
        self.assertEqual(rank["battle_fields"], dict(MOV=6, JMP=20, throw=5, counter=2, move_type=0))

    def test_option_off_leaves_the_rank_as_before(self):
        batch.set_options(source_fields=False)
        rank = self.packet()
        self.assertNotIn("battle_fields", rank)
        self.assertNotIn("battle_provenance", rank)


class RowTests(unittest.TestCase):
    def donor(self):
        row = database.Table("char.dat", database.get_schema("char.dat")).new_row()
        for k, v in dict(MOV=9, JMP=33, throw=7, counter=4, move_type=1, attack_range=3, mastery_fist=44).items():
            row.set(k, v)
        return row

    def description(self):
        profile = dict(id=1, name="Laharl", base=[10] * 8, aptitudes=[100] * 8,
                       evidence=dict(sha256="a" * 64, row_sha256="b" * 64))
        return sourcefidelity.from_profile(profile, game="d1c", edition="test", rank_count=1)

    def test_old_path_keeps_the_donor(self):
        row, report = nativeimports._gameplay_row(self.donor(), self.description(), 5)
        self.assertEqual((row["MOV"], row["JMP"], row["throw"], row["counter"]), (9, 33, 7, 4))
        self.assertNotIn("battle_source_fields", report)

    def test_new_path_writes_only_the_carried_fields(self):
        battle, _ = batch.battle_fields(source_row(2180, 6, 20, 0, 2, 1))
        row, report = nativeimports._gameplay_row(self.donor(), self.description(), 5, battle=battle)
        # throw 0 (Vampire cannot lift in D1) stays on the donor; the rest is the source row
        self.assertEqual((row["MOV"], row["JMP"], row["throw"], row["counter"], row["move_type"]), (6, 20, 7, 2, 1))
        self.assertEqual((row["attack_range"], row["mastery_fist"]), (3, 44))      # out of scope: donor untouched
        self.assertEqual(sorted(report["battle_source_fields"]), ["JMP", "MOV", "counter", "move_type"])


def make_pack(root, name, ids, values):
    """A minimal built pack: mod.json source ranks and one char.dat row per rank holding `values[i]` fields."""
    pack = Path(root) / name
    (pack / "patches/db").mkdir(parents=True)
    (pack / "mod.json").write_text(json.dumps(dict(source_import=dict(source_ranks=[dict(id=i) for i in ids]))))
    (pack / "patches/db/char.dat.json").write_text(json.dumps(dict(table="char.dat", added=values)))
    return pack


def carried(cid):
    return batch.battle_fields(source_row(cid, *SAMPLES[cid]))[0]


class AuditTests(unittest.TestCase):
    def run_audit(self, packs_values):
        with tempfile.TemporaryDirectory() as tmp:
            for name, ids, values in packs_values:
                make_pack(tmp, name, ids, values)
            return audit.run(tmp, table())

    def donor_row(self, cid):
        return dict(MOV=9, JMP=33, throw=7, counter=4, move_type=1)

    def test_donor_built_pack_fails(self):
        report = self.run_audit([("D1C_Unique_1", [1], [self.donor_row(1)])])
        self.assertEqual(report["failed_packs"], ["D1C_Unique_1"])
        self.assertEqual({m["field"] for m in report["packs"][0]["mismatches"]}, {"MOV", "JMP", "throw", "counter", "move_type"})

    def test_source_built_pack_passes_and_donor_fields_are_listed_not_failed(self):
        values = [dict(self.donor_row(c), **carried(c)) for c in (2180, 9000)]
        report = self.run_audit([("D1C_Class_x", [2180, 9000], values)])
        self.assertEqual(report["failed_packs"], [])
        donor = {(d["rank"], d["field"]) for d in report["packs"][0]["donor"]}
        self.assertIn((0, "throw"), donor)          # Vampire throw 0
        self.assertIn((1, "MOV"), donor)            # the Cannon-like row
        self.assertIn((1, "JMP"), donor)

    def test_off_by_one_fails(self):
        row = dict(self.donor_row(1), **carried(1))
        row["JMP"] += 1
        report = self.run_audit([("D1C_Unique_1", [1], [row])])
        self.assertEqual([(m["field"], m["source"], m["built"]) for m in report["packs"][0]["mismatches"]], [("JMP", 20, 21)])

    def test_move_type_2_keeps_any_donor_value(self):
        row = dict(self.donor_row(2580), **carried(2580))
        self.assertEqual(self.run_audit([("D1C_Unique_2580", [2580], [row])])["failed_packs"], [])

    def test_rank_count_mismatch_raises(self):
        with self.assertRaises(ValueError):
            self.run_audit([("D1C_Unique_1", [1, 1140], [self.donor_row(1)])])

    def test_render_marks_fail_and_pass(self):
        good = dict(self.donor_row(1), **carried(1))
        text = audit.render(self.run_audit([("D1C_Unique_1", [1], [self.donor_row(1)]), ("D1C_Unique_2", [1], [good])]))
        self.assertIn("FAIL D1C_Unique_1", text)
        self.assertIn("PASS D1C_Unique_2", text)


@unittest.skipUnless(os.environ.get("D1C_SOURCE_ROOT"), "set D1C_SOURCE_ROOT to a romfs folder to check the real table")
class RealTableTests(unittest.TestCase):
    def test_laharl_scout_edf_vampire_from_the_game_table(self):
        from d5lib.importers import _d1c_source as src
        src.use(src.data(os.environ["D1C_SOURCE_ROOT"]))
        rows = audit.load_rows(src.member(src.TABLE_MEMBER))
        for cid in (1, 1140, 1150, 2180):
            fields, _ = batch.battle_fields(rows[cid])
            move, jump, throw, counter, mtype = SAMPLES[cid]
            self.assertEqual((fields["MOV"], fields["JMP"], fields.get("throw", 0), fields["counter"], fields["move_type"]),
                             (move, jump, throw, counter, mtype), cid)


if __name__ == "__main__":
    unittest.main()
