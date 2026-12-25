"""CHESTQUEST2B: chest quest flags (d5lib/chestquests.py, section .d5cq) -- table rules, install step, and the Unicorn
proof on the pinned exe (tools/proof_chestquests.py) with mutations the proof must catch."""
import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace

from d5lib import chestquests as C, exemap

KIT = Path(__file__).resolve().parent.parent


def _proof():
    import sys
    sys.path.insert(0, str(KIT / "tools"))
    spec = importlib.util.spec_from_file_location("proof_chestquests", KIT / "tools" / "proof_chestquests.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


try:
    import unicorn  # noqa: F401
    HAVE_UNICORN = True
except ImportError:                                     # pragma: no cover
    HAVE_UNICORN = False


class TableTests(unittest.TestCase):
    def test_normalise_kinds_names_and_order(self):
        self.assertEqual(C.normalise({"0": [12002, 12000], "silver": [12010], 2: []}), {0: [12000, 12002], 1: [12010]})

    def test_flags_outside_the_lease_are_refused(self):
        for f in (11999, 13000, 19800, 0, 1699, 11000):
            with self.assertRaisesRegex(ValueError, "outside 12000..12999"):
                C.normalise({"0": [f]})

    def test_bad_input_is_refused(self):
        with self.assertRaisesRegex(ValueError, "chest kind 3"):
            C.normalise({"3": [12000]})
        with self.assertRaisesRegex(ValueError, "twice"):
            C.normalise({"0": [12000, 12000]})
        with self.assertRaisesRegex(ValueError, "list of flag ids"):
            C.normalise({"0": 12000})
        with self.assertRaisesRegex(ValueError, "not a whole number"):
            C.normalise({"0": ["x"]})

    def test_merge_joins_kinds_and_refuses_a_flag_in_two_kinds(self):
        acc = C.merge({}, {"0": [12000]})
        C.merge(acc, {"0": [12001], "1": [12002]})
        self.assertEqual(acc, {0: [12000, 12001], 1: [12002]})
        with self.assertRaisesRegex(ValueError, "already in the normal pool"):
            C.merge(acc, {"2": [12001]})

    def test_layout(self):
        t, f = C.layout({0: [12000, 12001], 2: [12005]})
        self.assertEqual(t, [(2, 0), (0, 2), (1, 2)])
        self.assertEqual(f, [12000, 12001, 12005])

    def test_flags_without_a_quest(self):
        rows = [{"req_flag1": 12000, "req_flag2": 0}, {"req_flag1": 5}]
        self.assertEqual(C.quests_without_pool_flag({0: [12000, 12001]}, rows), [12001])


@unittest.skipUnless(HAVE_UNICORN, "unicorn not installed")
class ProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.P = _proof()
        path = cls.P.PW.find_pinned()
        cls.pinned = path.read_bytes() if path else None

    def setUp(self):
        if self.pinned is None:
            self.skipTest("pinned exe not available")

    def failed(self, receipt):
        return [c["check"] for c in receipt["checks"] if not c["ok"]]

    def test_proof_passes(self):
        r = self.P.prove(self.pinned)
        self.assertEqual(self.failed(r), [])

    def test_finalize_builds_the_exe(self):
        written = {}
        from d5lib.gamefs import EXE_FILE
        ctx = SimpleNamespace(_chest_quests={0: [12000]}, log=lambda *_: None,
                              get=lambda path: self.pinned, put=lambda path, data: written.update({path: data}))
        prev = exemap.ACTIVE
        exemap.use(exemap.translator_for(self.pinned))
        try:
            C._finalize(ctx)
        finally:
            exemap.use(prev)
        self.assertTrue(C.is_hooked(written[EXE_FILE]))

    def test_nothing_listed_writes_nothing(self):
        C._finalize(SimpleNamespace(log=print, get=lambda *_: self.fail("read"), put=lambda *_: self.fail("write")))

    def _mutate(self, old, new):
        orig = C._src

        def bad(*a, **k):
            s = orig(*a, **k)
            assert old in s
            return s.replace(old, new)
        C._src = bad
        try:
            return self.failed(self.P.prove(self.pinned))
        finally:
            C._src = orig

    def test_mutation_wrong_class_base_is_caught(self):
        self.assertTrue(self._mutate("sub ecx, 5000", "sub ecx, 5001"))

    def test_mutation_wrong_bit_is_caught(self):
        self.assertTrue(self._mutate("and ecx, 7", "and ecx, 3"))

    def test_mutation_no_flag_write_is_caught(self):
        self.assertTrue(self._mutate("or byte ptr [r10 + rdx], r8b", "nop"))


if __name__ == "__main__":
    unittest.main()
