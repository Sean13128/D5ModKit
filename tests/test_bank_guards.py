"""Stage 1 fail-closed checks for Bank companion and equipment transfers."""

import json
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))
sys.path.insert(0, HERE)

from d5lib import savegame, unitbank
import unit_bank
from test_bankfeat1 import TABLE, learned
from test_unit_bank_cli import INSTALLED, VANILLA, write_save


class BankGuards(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        self.source = write_save(
            os.path.join(self.root, "source.sav"),
            army=3,
            uid=9,
            slots=[
                (0, dict(name="Killia", cls=10, serial=1)),
                (1, dict(name="Keke", cls=190, serial=5, level=7, item=123)),
                (2, dict(name="Other", cls=150, serial=6)),
            ],
        )
        self.target = write_save(
            os.path.join(self.root, "target.sav"),
            army=1,
            uid=40,
            slots=[(0, dict(name="Killia", cls=10, serial=1))],
        )
        self.bank = os.path.join(self.root, "bank")
        equipped_save = savegame.Save(self.source)
        item_at = savegame.ROSTER + savegame.UNIT + unitbank.ITEMS + unitbank.ITEM_ID
        struct.pack_into("<I", equipped_save.state, item_at, 4321)
        equipped_save.write()

    def _companion(self, path, extras=None, quarantine=None):
        doc = learned.sidecar_doc(
            path, TABLE, extras or {}, quarantine=quarantine or []
        )
        learned.sidecar_write(path + learned.SIDECAR_SUFFIX, doc)
        return doc

    def _bankfile(self):
        return os.path.join(
            self.bank,
            next(n for n in os.listdir(self.bank) if n.endswith(unit_bank.EXT)),
        )

    def test_stale_companion_refuses_import_before_save_or_bank_mutation(self):
        unit_bank.export(self.source, 1, self.bank, VANILLA)
        bank_file = self._bankfile()
        self._companion(self.target)
        changed = savegame.Save(self.target)
        changed.state[0x10] ^= 1
        changed.write()
        before = open(self.target, "rb").read()
        side_before = open(self.target + learned.SIDECAR_SUFFIX, "rb").read()
        with self.assertRaisesRegex(unit_bank.Refused, "companion is not usable"):
            unit_bank.import_(
                bank_file, self.target, INSTALLED, VANILLA, move=True, skill_ids=TABLE
            )
        self.assertEqual(open(self.target, "rb").read(), before)
        self.assertEqual(
            open(self.target + learned.SIDECAR_SUFFIX, "rb").read(), side_before
        )
        self.assertTrue(os.path.exists(bank_file))

    def test_malformed_companion_refuses_move_export_without_mutation(self):
        self._companion(self.source)
        doc = learned.sidecar_read(self.source + learned.SIDECAR_SUFFIX)
        doc["quarantine"] = [{"serial": "not-a-serial", "id": 99999}]
        learned.sidecar_write(self.source + learned.SIDECAR_SUFFIX, doc)
        before = open(self.source, "rb").read()
        side_before = open(self.source + learned.SIDECAR_SUFFIX, "rb").read()
        with self.assertRaisesRegex(unit_bank.Refused, "companion is not usable"):
            unit_bank.export(self.source, 1, self.bank, VANILLA, move=True)
        self.assertEqual(open(self.source, "rb").read(), before)
        self.assertEqual(
            open(self.source + learned.SIDECAR_SUFFIX, "rb").read(), side_before
        )
        self.assertFalse(os.path.exists(self.bank))

    def test_quarantined_learning_moves_to_new_serial_and_preserves_other_units(self):
        self._companion(
            self.source,
            extras={5: [21000], 6: [21001]},
            quarantine=[{"serial": 5, "id": 77777}, {"serial": 6, "id": 88888}],
        )
        unit_bank.export(self.source, 1, self.bank, VANILLA, move=True)
        entry = unit_bank.read_entry(self._bankfile())
        self.assertEqual(entry["learned_extra"], [21000])
        self.assertEqual(entry["learned_quarantine"], [77777])
        source_doc = learned.sidecar_read(self.source + learned.SIDECAR_SUFFIX)
        self.assertEqual(
            source_doc["units"],
            {"0000000000000006": {"learned": [21001], "name": None}},
        )
        self.assertEqual(source_doc["quarantine"], [{"serial": 6, "id": 88888}])
        result, _ = unit_bank.import_(
            self._bankfile(),
            self.target,
            INSTALLED,
            VANILLA,
            move=True,
            skill_ids=TABLE,
        )
        target_doc = learned.sidecar_read(self.target + learned.SIDECAR_SUFFIX)
        self.assertEqual(
            target_doc["units"][f"{result['serial']:016x}"]["learned"], [21000]
        )
        self.assertEqual(
            target_doc["quarantine"], [{"serial": result["serial"], "id": 77777}]
        )

    def test_extra_learning_without_target_companion_or_skill_table_refuses_before_write(
        self,
    ):
        self._companion(self.source, extras={5: [21000]})
        unit_bank.export(self.source, 1, self.bank, VANILLA)
        before = open(self.target, "rb").read()
        with self.assertRaisesRegex(unit_bank.Refused, "no Skill.dat was given"):
            unit_bank.import_(self._bankfile(), self.target, INSTALLED, VANILLA)
        self.assertEqual(open(self.target, "rb").read(), before)
        self.assertFalse(os.path.exists(self.target + learned.SIDECAR_SUFFIX))

    def test_incoming_move_preserves_legacy_equipped_item_payload(self):
        unit_bank.export(self.source, 1, self.bank, VANILLA)
        bank_file = self._bankfile()
        doc = json.loads(open(bank_file, encoding="utf-8").read())
        record = bytearray.fromhex(doc["units"][0]["record"])
        struct.pack_into("<I", record, unitbank.ITEMS + unitbank.ITEM_ID, 9876)
        doc["units"][0]["record"] = record.hex()
        with open(bank_file, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        before = open(self.target, "rb").read()
        with self.assertRaisesRegex(unit_bank.Refused, "carries legacy equipped items"):
            unit_bank.import_(bank_file, self.target, INSTALLED, VANILLA, move=True)
        self.assertEqual(open(self.target, "rb").read(), before)
        self.assertTrue(os.path.exists(bank_file))
        result, _ = unit_bank.import_(bank_file, self.target, INSTALLED, VANILLA)
        imported_save = savegame.Save(self.target)
        imported_record = bytes(
            imported_save.state[
                savegame.ROSTER + result["slot"] * savegame.UNIT : savegame.ROSTER
                + (result["slot"] + 1) * savegame.UNIT
            ]
        )
        self.assertEqual(
            [
                struct.unpack_from("<I", block, unitbank.ITEM_ID)[0]
                for _, block in unitbank.equipped(imported_record)
            ],
            [9876],
        )

    def test_move_unequips_to_source_bag_and_bank_record_is_clear(self):
        before = savegame.Save(self.source)
        original_record = bytes(
            before.state[
                savegame.ROSTER + savegame.UNIT : savegame.ROSTER + 2 * savegame.UNIT
            ]
        )
        self.assertTrue(unitbank.equipped(original_record))
        unit_bank.export(self.source, 1, self.bank, VANILLA, move=True)
        entry = unit_bank.read_entry(self._bankfile())
        self.assertEqual(unitbank.equipped(unitbank.entry_record(entry)), [])
        after = savegame.Save(self.source)
        self.assertEqual(after.army_count, 2)
        self.assertEqual(
            struct.unpack_from("<H", after.state, unitbank.BAG_COUNT)[0],
            struct.unpack_from("<H", before.state, unitbank.BAG_COUNT)[0] + 1,
        )
        self.assertEqual(unitbank.bag_free(after)[-1], unitbank.BAG_SLOTS - 1)
        self.assertEqual(
            struct.unpack_from("<I", after.state, unitbank.BAG + unitbank.ITEM_ID)[0],
            4321,
        )


if __name__ == "__main__":
    unittest.main()
