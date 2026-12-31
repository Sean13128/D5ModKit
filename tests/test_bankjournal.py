"""Synthetic failure tests for d5lib.bankjournal (no game or save data)."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import pytest
pytest.importorskip("fcntl", reason="Managed Bank trials require POSIX file locks")
from d5lib import bankjournal


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / "journal"
        self.a = self.base / "save.bin"
        self.b = self.base / "companion.bin"
        self.a.write_bytes(b"save-old")
        self.b.write_bytes(b"comp-old")
        self.txid = "0123456789abcdef"

    def test_commit_replaces_and_deletes_and_keeps_before_images(self):
        bankjournal.commit(
            self.root,
            self.txid,
            [(self.a, b"save-old", b"save-new"), (self.b, b"comp-old", None)],
        )
        self.assertEqual(self.a.read_bytes(), b"save-new")
        self.assertFalse(self.b.exists())
        self.assertEqual(
            (self.root / "payloads" / f"{self.txid}.0.before").read_bytes(), b"save-old"
        )
        self.assertEqual(
            (self.root / "payloads" / f"{self.txid}.0.after").read_bytes(), b"save-new"
        )
        self.assertEqual(bankjournal.recover(self.root), [])
        # A committed operation id stays consumed and is idempotent.
        bankjournal.commit(
            self.root,
            self.txid,
            [(self.a, b"save-old", b"save-new"), (self.b, b"comp-old", None)],
        )

    def test_orphan_payload_from_prepare_crash_is_reused_and_txid_mismatch_refused(
        self,
    ):
        real = bankjournal._publish
        with mock.patch.object(
            bankjournal,
            "_publish",
            side_effect=OSError("crash before pending manifest"),
        ):
            with self.assertRaises(OSError):
                bankjournal.commit(
                    self.root, self.txid, [(self.a, b"save-old", b"save-new")]
                )
        bankjournal.commit(self.root, self.txid, [(self.a, b"save-old", b"save-new")])
        self.assertEqual(self.a.read_bytes(), b"save-new")
        with self.assertRaises(bankjournal.JournalError):
            bankjournal.commit(self.root, self.txid, [(self.a, b"save-new", b"other")])

    def test_atomic_replace_preserves_existing_file_mode(self):
        os.chmod(self.a, 0o640)
        bankjournal.commit(self.root, self.txid, [(self.a, b"save-old", b"save-new")])
        self.assertEqual(self.a.stat().st_mode & 0o777, 0o640)

    def test_recover_finishes_interruption_after_first_replacement(self):
        real = bankjournal._write_atomic
        interrupted = False

        def fail_after_first_target(path, data, **kw):
            nonlocal interrupted
            real(path, data, **kw)
            if path == self.a and not interrupted:
                interrupted = True
                raise OSError("simulated process interruption")

        with mock.patch.object(bankjournal, "_write_atomic", fail_after_first_target):
            with self.assertRaises(OSError):
                bankjournal.commit(
                    self.root,
                    self.txid,
                    [
                        (self.a, b"save-old", b"save-new"),
                        (self.b, b"comp-old", b"comp-new"),
                    ],
                )
        self.assertEqual(self.a.read_bytes(), b"save-new")
        self.assertEqual(self.b.read_bytes(), b"comp-old")
        self.assertEqual(bankjournal.recover(self.root), [self.txid])
        self.assertEqual(
            (self.a.read_bytes(), self.b.read_bytes()), (b"save-new", b"comp-new")
        )
        self.assertEqual(bankjournal.recover(self.root), [])

    def test_conflicting_target_blocks_without_overwrite(self):
        self.a.write_bytes(b"newer-unrelated")
        with self.assertRaises(bankjournal.Conflict):
            bankjournal.commit(
                self.root, self.txid, [(self.a, b"save-old", b"save-new")]
            )
        self.assertEqual(self.a.read_bytes(), b"newer-unrelated")
        self.assertFalse((self.root / f"{self.txid}.json").exists())

    def test_conflict_during_recovery_preserves_both_files(self):
        real = bankjournal._write_atomic

        def fail_after_first_target(path, data, **kw):
            real(path, data, **kw)
            if path == self.a:
                raise OSError("interrupt")

        with mock.patch.object(bankjournal, "_write_atomic", fail_after_first_target):
            with self.assertRaises(OSError):
                bankjournal.commit(
                    self.root,
                    self.txid,
                    [
                        (self.a, b"save-old", b"save-new"),
                        (self.b, b"comp-old", b"comp-new"),
                    ],
                )
        self.b.write_bytes(b"unexpected")
        with self.assertRaises(bankjournal.Conflict):
            bankjournal.recover(self.root)
        self.assertEqual(self.a.read_bytes(), b"save-new")
        self.assertEqual(self.b.read_bytes(), b"unexpected")

    def test_bad_ids_duplicate_targets_and_symlink_targets_are_rejected(self):
        with self.assertRaises(ValueError):
            bankjournal.commit(self.root, "../bad", [(self.a, b"save-old", b"x")])
        with self.assertRaises(ValueError):
            bankjournal.commit(
                self.root,
                self.txid,
                [(self.a, b"save-old", b"x"), (self.a, b"save-old", b"y")],
            )
        link = self.base / "alias"
        link.symlink_to(self.a)
        with self.assertRaises(bankjournal.JournalError):
            bankjournal.commit(self.root, self.txid, [(link, b"save-old", b"x")])

    def test_recovery_preflights_every_target_before_first_replacement(self):
        real_apply = bankjournal._apply
        with mock.patch.object(
            bankjournal,
            "_apply",
            side_effect=OSError("crash after durable pending manifest"),
        ):
            with self.assertRaises(OSError):
                bankjournal.commit(
                    self.root,
                    self.txid,
                    [
                        (self.a, b"save-old", b"save-new"),
                        (self.b, b"comp-old", b"comp-new"),
                    ],
                )
        self.b.write_bytes(b"unexpected")
        with self.assertRaises(bankjournal.Conflict):
            bankjournal.recover(self.root)
        self.assertEqual(self.a.read_bytes(), b"save-old")
        self.assertEqual(self.b.read_bytes(), b"unexpected")

    def test_recovery_preflights_all_payloads_before_first_replacement(self):
        with mock.patch.object(
            bankjournal,
            "_apply",
            side_effect=OSError("crash after durable pending manifest"),
        ):
            with self.assertRaises(OSError):
                bankjournal.commit(
                    self.root,
                    self.txid,
                    [
                        (self.a, b"save-old", b"save-new"),
                        (self.b, b"comp-old", b"comp-new"),
                    ],
                )
        (self.root / "payloads" / f"{self.txid}.1.after").write_bytes(b"damaged")
        with self.assertRaises(bankjournal.JournalError):
            bankjournal.recover(self.root)
        self.assertEqual(self.a.read_bytes(), b"save-old")
        self.assertEqual(self.b.read_bytes(), b"comp-old")

    def test_authenticated_manifest_tampering_blocks_recovery(self):
        real = bankjournal._write_atomic

        def fail_after_first_target(path, data, **kw):
            real(path, data, **kw)
            if path == self.a:
                raise OSError("interrupt")

        with mock.patch.object(bankjournal, "_write_atomic", fail_after_first_target):
            with self.assertRaises(OSError):
                bankjournal.commit(
                    self.root, self.txid, [(self.a, b"save-old", b"save-new")]
                )
        p = self.root / f"{self.txid}.json"
        p.write_text(p.read_text().replace("save.bin", "other.bin"))
        with self.assertRaises(bankjournal.JournalError):
            bankjournal.recover(self.root)
        self.assertEqual(self.a.read_bytes(), b"save-new")


if __name__ == "__main__":
    unittest.main()
