"""Recruiter Bank journal coordinator tests on synthetic saves only."""

import hashlib, json, tempfile, unittest, sys
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pytest
pytest.importorskip("fcntl", reason="Managed Bank trials require POSIX file locks")
from d5lib import bankjournal, recruitbank, savegame
from test_unit_bank_cli import INSTALLED, VANILLA, write_save

REV = "a" * 64
ROWS = [{"id": 190, "slot": 7, "pack": "D4_Unique_190", "outfits": []}]


class RecruitBankTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "bank"
        self.save = self.base / "Save_010.sav"
        write_save(
            str(self.save),
            army=2,
            uid=9,
            slots=[
                (0, dict(name="Killia", cls=10, serial=1)),
                (1, dict(name="Keke", cls=190, serial=5, level=7)),
            ],
        )
        s = savegame.Save(str(self.save))
        s.finish_quest(7)
        s.write()
        self.ticket = self.base / "ticket.txt"

    def issue(
        self,
        direction,
        class_id=190,
        serial=5,
        bankid="-",
        extra=0,
        revision=REV,
        path=None,
    ):
        path = path or self.save
        self.ticket.write_text(
            f"{revision} 10 {hashlib.sha256(path.read_bytes()).hexdigest()} {direction} {class_id} {serial} {bankid} {extra}\n"
        )

    def apply(self):
        return recruitbank.apply(
            self.root, self.save, self.ticket, REV, ROWS, INSTALLED, VANILLA, []
        )

    def test_deposit_then_withdraw_round_trip_consumes_ticket_and_owner(self):
        self.issue("deposit")
        deposited = self.apply()
        self.assertEqual(deposited["class_id"], 190)
        self.assertFalse(self.ticket.exists())
        self.assertFalse(
            any(u.cls == 190 for u in savegame.Save(str(self.save)).units())
        )
        self.assertEqual(recruitbank.available(self.root), {190: deposited["bankid"]})
        # A withdrawal is a fresh ticket bound to the current save revision and an explicit bank id.
        self.issue("withdraw", serial=0, bankid=deposited["bankid"])
        restored = self.apply()
        self.assertEqual(restored["bankid"], deposited["bankid"])
        units = [u for u in savegame.Save(str(self.save)).units() if u.cls == 190]
        self.assertEqual(len(units), 1)
        self.assertEqual(recruitbank.available(self.root), {})
        idx = json.loads((self.root / "ownership.json").read_text())
        self.assertIn(deposited["bankid"], idx["consumed"])
        self.assertTrue(
            (self.root / "entries" / (deposited["bankid"] + ".json")).is_file()
        )

    def test_outfit_learning_and_replayed_index(self):
        from d5lib import learned

        rows = [dict(ROWS[0], id=150, outfits=[190])]
        table = list(range(1, 1050))
        companion = Path(str(self.save) + ".d5learn.json")
        companion.write_text(
            json.dumps(learned.sidecar_doc(str(self.save), table, {5: [1010]}))
        )

        def finish():
            return recruitbank.apply(
                self.root, self.save, self.ticket, REV, rows, INSTALLED, VANILLA, table
            )

        self.issue("deposit", class_id=150, extra=1)
        bid = finish()["bankid"]
        self.assertEqual(recruitbank.available(self.root), {150: bid})
        index = self.root / "ownership.json"
        before = index.read_bytes()
        self.issue("withdraw", class_id=150, serial=0, bankid=bid)
        finish()
        saved = savegame.Save(str(self.save))
        (unit,) = [u for u in saved.units() if u.cls == 190]
        self.assertNotEqual(unit.serial, 5)
        self.assertEqual(unit.level, 7)
        self.assertTrue(saved.quest_state(7)[0])
        self.assertEqual(
            json.loads(companion.read_bytes())["units"][f"{unit.serial:016x}"][
                "learned"
            ],
            [1010],
        )
        self.assertEqual(recruitbank.available(self.root), {})
        index.write_bytes(before)
        with self.assertRaises(recruitbank.Refused):
            recruitbank.available(self.root)
        index.unlink()
        with self.assertRaises(recruitbank.Refused):
            recruitbank.available(self.root)

    def test_stale_save_hash_and_revision_are_refused_without_ticket_consumption(self):
        self.issue("deposit")
        raw = self.save.read_bytes()
        self.save.write_bytes(raw + b"x")
        with self.assertRaises(recruitbank.Refused):
            self.apply()
        self.assertTrue(self.ticket.exists())
        self.save.write_bytes(raw)
        self.issue("deposit", revision="b" * 64)
        with self.assertRaises(recruitbank.Refused):
            self.apply()
        self.assertTrue(self.ticket.exists())

    def test_withdraw_checks_owner_revision_and_pack(self):
        self.issue("deposit")
        bid = self.apply()["bankid"]
        self.issue("withdraw", serial=0, bankid=bid)
        wrong_rows = [{**ROWS[0], "pack": "DifferentPack"}]
        with self.assertRaises(recruitbank.Refused):
            recruitbank.apply(
                self.root,
                self.save,
                self.ticket,
                REV,
                wrong_rows,
                INSTALLED,
                VANILLA,
                [],
            )
        self.assertTrue(self.ticket.exists())

    def test_available_is_read_only_and_refuses_pending_journal(self):
        self.issue("deposit")
        self.apply()
        mode = self.root.stat().st_mode
        before = self.root.stat().st_mtime_ns
        snapshot = {
            p.relative_to(self.root): p.read_bytes()
            for p in self.root.rglob("*")
            if p.is_file()
        }
        self.assertEqual(
            recruitbank.available(self.root),
            {190: next(iter(recruitbank.available(self.root).values()))},
        )
        self.assertEqual(self.root.stat().st_mode, mode)
        self.assertEqual(self.root.stat().st_mtime_ns, before)
        self.assertEqual(
            snapshot,
            {
                p.relative_to(self.root): p.read_bytes()
                for p in self.root.rglob("*")
                if p.is_file()
            },
        )
        target = self.base / "pending"
        target.write_bytes(b"old")
        real = bankjournal._write_atomic

        def interrupt(path, data, **kw):
            real(path, data, **kw)
            if path == target:
                raise OSError("injected interruption")

        with mock.patch.object(bankjournal, "_write_atomic", interrupt):
            with self.assertRaises(OSError):
                bankjournal.commit(
                    self.root, "0123456789abcdef", [(target, b"old", b"new")]
                )
        before = self.root.stat().st_mtime_ns
        with self.assertRaises(recruitbank.Refused):
            recruitbank.available(self.root)
        self.assertEqual(self.root.stat().st_mtime_ns, before)

    def test_available_refuses_malformed_owner_index(self):
        self.issue("deposit")
        self.apply()
        index = json.loads((self.root / "ownership.json").read_text())
        index["active"]["bad-id"] = {
            "class_id": 1,
            "base_class": 1,
            "revision": REV,
            "pack": "x",
            "entry_sha256": "0" * 64,
        }
        (self.root / "ownership.json").write_text(json.dumps(index))
        with self.assertRaises(recruitbank.Refused):
            recruitbank.available(self.root)

    def test_bank_is_pinned_to_first_save_path(self):
        self.issue("deposit")
        self.apply()
        other = self.base / "other" / "Save_010.sav"
        other.parent.mkdir()
        other.write_bytes(self.save.read_bytes())
        ticket = self.base / "other-ticket.txt"
        ticket.write_text(
            f"{REV} 10 {hashlib.sha256(other.read_bytes()).hexdigest()} deposit 10 1 - 0\n"
        )
        with self.assertRaises(recruitbank.Refused):
            recruitbank.apply(
                self.root,
                other,
                ticket,
                REV,
                [{"id": 10, "slot": 7, "pack": "x"}],
                INSTALLED,
                VANILLA,
                [],
            )
        self.assertTrue(ticket.exists())

    def test_available_refuses_a_changed_active_payload(self):
        self.issue("deposit")
        bid = self.apply()["bankid"]
        (self.root / "entries" / (bid + ".json")).write_bytes(b"changed")
        with self.assertRaises(recruitbank.Refused):
            recruitbank.available(self.root)

    def test_quarantine_without_extended_learning_survives(self):
        from d5lib import learned

        table = list(range(1, 1050))
        companion = Path(str(self.save) + ".d5learn.json")
        companion.write_text(
            json.dumps(
                learned.sidecar_doc(
                    str(self.save), table, {}, quarantine=[dict(serial=5, id=2001)]
                )
            )
        )

        def finish():
            return recruitbank.apply(
                self.root, self.save, self.ticket, REV, ROWS, INSTALLED, VANILLA, table
            )

        self.issue("deposit")
        bid = finish()["bankid"]
        self.issue("withdraw", serial=0, bankid=bid)
        finish()
        (unit,) = [u for u in savegame.Save(str(self.save)).units() if u.cls == 190]
        self.assertEqual(
            json.loads(companion.read_bytes())["quarantine"],
            [dict(serial=unit.serial, id=2001)],
        )
