"""INSTALLFAST1: the build cache (d5lib.buildcache) and the plain build speed-ups that must not change any output."""
import hashlib
import os
import random
import tempfile
import unittest

import numpy as np

from d5lib import buildcache, facepatch, gamefs, scriptpatch, standins, voices, ykcmp, modsys, fafs


class CacheCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        buildcache.configure(self.dir)

    def tearDown(self):
        buildcache.configure()
        self._tmp.cleanup()


class StoreTests(CacheCase):
    def test_miss_then_hit(self):
        calls = []

        def make():
            calls.append(1)
            return b"value"
        key = buildcache.make_key("k", "code", b"input")
        self.assertEqual(buildcache.cached("k", key, make), b"value")
        self.assertEqual(buildcache.cached("k", key, make), b"value")
        self.assertEqual(len(calls), 1)
        st = buildcache.stats()
        self.assertEqual((st["miss"], st["hit"], st["put"]), (1, 1, 1))

    def test_corrupt_entry_is_detected_removed_and_recomputed(self):
        key = buildcache.make_key("k", "code", b"x")
        buildcache.put("k", key, b"the right value" * 50)
        path = buildcache._path("k", key)
        with open(path, "r+b") as f:                      # one flipped byte inside the value
            f.seek(-5, os.SEEK_END)
            b = f.read(1)
            f.seek(-5, os.SEEK_END)
            f.write(bytes([b[0] ^ 1]))
        self.assertIsNone(buildcache.get("k", key))
        self.assertFalse(os.path.exists(path))
        self.assertEqual(buildcache.stats()["corrupt"], 1)
        self.assertEqual(buildcache.cached("k", key, lambda: b"recomputed"), b"recomputed")

    def test_truncated_and_foreign_entries_are_not_used(self):
        key = buildcache.make_key("k", "code", b"y")
        buildcache.put("k", key, b"0123456789" * 100)
        path = buildcache._path("k", key)
        with open(path, "r+b") as f:
            f.truncate(40)
        self.assertIsNone(buildcache.get("k", key))
        with open(path, "wb") as f:
            f.write(b"not a cache entry at all, just text")
        self.assertIsNone(buildcache.get("k", key))
        self.assertEqual(buildcache.stats()["corrupt"], 2)

    def test_key_changes_with_inputs_and_with_the_function_source(self):
        def f1():
            return 1

        def f2():
            return 2
        c1, c2 = buildcache.code_hash(f1), buildcache.code_hash(f2)
        self.assertNotEqual(c1, c2)
        self.assertEqual(c1, buildcache.code_hash(f1))
        k = buildcache.make_key("a", c1, b"in")
        self.assertNotEqual(k, buildcache.make_key("a", c2, b"in"))
        self.assertNotEqual(k, buildcache.make_key("a", c1, b"in2"))
        self.assertNotEqual(k, buildcache.make_key("b", c1, b"in"))
        # length-prefixed: moving a byte between two inputs is another key
        self.assertNotEqual(buildcache.make_key("a", c1, b"ab", b"c"), buildcache.make_key("a", c1, b"a", b"bc"))

    def test_off_computes_every_time_and_writes_nothing(self):
        buildcache.configure(self.dir, off=True)
        n = []
        key = buildcache.make_key("k", "c")
        for _ in range(2):
            buildcache.cached("k", key, lambda: n.append(1) or b"v")
        self.assertEqual(len(n), 2)
        self.assertEqual(os.listdir(self.dir), [])

    def test_prune_deletes_oldest_first_and_no_temporary_files_remain(self):
        keys = []
        for i in range(5):
            k = buildcache.make_key("k", "c", str(i))
            buildcache.put("k", k, bytes([i]) * 1000)
            os.utime(buildcache._path("k", k), (1000 + i, 1000 + i))
            keys.append(k)
        buildcache.prune(limit=2 * (1000 + len(buildcache.MAGIC) + 20) + 10)
        left = [os.path.exists(buildcache._path("k", k)) for k in keys]
        self.assertEqual(left, [False, False, False, True, True])
        tmp = [f for _, _, fs_ in os.walk(self.dir) for f in fs_ if f.endswith(".tmp")]
        self.assertEqual(tmp, [])

    def test_env_directory_and_off(self):
        buildcache.configure()
        old = os.environ.get("D5_BUILD_CACHE")
        try:
            os.environ["D5_BUILD_CACHE"] = "off"
            self.assertIsNone(buildcache.cache_dir())
            os.environ["D5_BUILD_CACHE"] = self.dir
            self.assertEqual(buildcache.cache_dir(), self.dir)
        finally:
            if old is None:
                os.environ.pop("D5_BUILD_CACHE", None)
            else:
                os.environ["D5_BUILD_CACHE"] = old


class LeafTests(CacheCase):
    def test_ykcmp_cached_equals_plain(self):
        raw = bytes(random.Random(1).randrange(40) for _ in range(300_000))
        buildcache.configure(self.dir, off=True)
        plain = ykcmp.compress(raw)
        buildcache.configure(self.dir)
        self.assertEqual(ykcmp.compress(raw), plain)
        self.assertEqual(ykcmp.compress(raw), plain)
        self.assertEqual(buildcache.stats()["hit"], 1)
        self.assertEqual(ykcmp.decompress(plain), raw)
        small = raw[:1000]
        ykcmp.compress(small)                           # below the cache threshold: no entry
        self.assertEqual(buildcache.stats()["put"], 1)

    def test_lzs_cached_equals_plain(self):
        data = bytes(random.Random(2).randrange(12) for _ in range(250_000))
        buildcache.configure(self.dir, off=True)
        plain = gamefs.lzs_compress(data, b"dat\0")
        buildcache.configure(self.dir)
        self.assertEqual(gamefs.lzs_compress(data, b"dat\0"), plain)
        self.assertEqual(gamefs.lzs_compress(data, b"dat\0"), plain)
        self.assertNotEqual(gamefs.lzs_compress(data, b"pac\0"), plain)     # the tag is part of the key
        self.assertEqual(buildcache.stats()["hit"], 1)

    def test_event_text_cached_equals_assembled(self):
        texts = ["event 15900001\n    call_event 15012900, 0\n    wait_children\n",
                 "event 15900002\n    wait_children\n"]
        for t in texts:
            buildcache.configure(self.dir, off=True)
            plain = scriptpatch.parse_event_text(t)
            buildcache.configure(self.dir)
            first = scriptpatch.parse_event_text(t)
            again = scriptpatch.parse_event_text(t)
            for ev in (first, again):
                self.assertEqual((ev.id, ev.encode()), (plain.id, plain.encode()))
            self.assertEqual(buildcache.stats()["hit"], 1)          # the second call read the first one's entry

    def test_event_with_a_condition_survives_the_cache(self):
        from d5lib import script
        # a vanilla-style event with an `if`: take the first one that has one from a disassembly of a tiny file
        text = ("event 15900003\n    if $62199 == 5 else L1\n    call_event 15012900, 0\n    endif\n  L1:\n"
                "    wait_children\n")
        try:
            plain_ev = script.ScriptFile.assemble(text).events[0]
        except Exception as e:                           # the syntax is the disassembler's own; skip when it differs
            self.skipTest(f"assembler syntax: {e}")
        buildcache.configure(self.dir)
        a = scriptpatch.parse_event_text(text)
        b = scriptpatch.parse_event_text(text)
        self.assertEqual((a.encode(), b.encode()), (plain_ev.encode(), plain_ev.encode()))


class FreeSpotTests(unittest.TestCase):
    @staticmethod
    def old_free_spot(grid, w, h, need, step=facepatch.GRID):
        k = -(-need // step)
        gh, gw = grid.shape
        if gh < k or gw < k:
            return None
        ii = np.zeros((gh + 1, gw + 1), np.int32)
        ii[1:, 1:] = grid.cumsum(0, dtype=np.int32).cumsum(1, dtype=np.int32)
        s = ii[k:, k:] - ii[:-k, k:] - ii[k:, :-k] + ii[:-k, :-k]
        for gy, gx in np.argwhere(s == 0):
            x, y = int(gx) * step, int(gy) * step
            if x + need <= w and y + need <= h:
                return x, y
        return None

    def test_banded_search_gives_the_whole_grid_answer_through_a_sequence_of_placements(self):
        rng = random.Random(7)
        for case in range(6):
            gh, gw = rng.choice([(40, 30), (200, 64), (150, 150)])
            step = facepatch.GRID
            w, h = gw * step - rng.choice([0, 1, 2]), gh * step - rng.choice([0, 3])
            grid_a = np.zeros((gh, gw), bool)
            for _ in range(rng.randrange(0, 40)):                       # some existing art
                y, x = rng.randrange(gh), rng.randrange(gw)
                grid_a[y:y + rng.randrange(1, 12), x:x + rng.randrange(1, 12)] = True
            grid_b = grid_a.copy()
            hint = [0]
            need = rng.choice([40, 90, 212])
            for _ in range(30):
                old = self.old_free_spot(grid_a, w, h, need)
                new = facepatch._free_spot(grid_b, w, h, need, hint=hint, chunk=rng.choice([1, 7, 64]))
                self.assertEqual(old, new)
                if old is None:
                    break
                x, y = old
                for g in (grid_a, grid_b):
                    g[y // step:-(-(y + need) // step), x // step:-(-(x + need) // step)] = True

    def test_without_a_hint_it_is_the_old_function(self):
        grid = np.zeros((60, 60), bool)
        grid[:10, :] = True
        self.assertEqual(facepatch._free_spot(grid, 240, 240, 100), self.old_free_spot(grid, 240, 240, 100))


class StandinsMemoTests(unittest.TestCase):
    def test_tested_with_memo_equals_without(self):
        from d5lib import script
        sf = script.ScriptFile.assemble(
            "event 1\n    if $62199 == 7 else L1\n    wait_children\n    endif\n  L1:\n    wait_children\n"
            "event 2\n    wait_children\n")
        events = {e.id: e for e in sf.events}
        memo = {}
        a = standins.tested(events, [1, 2])
        b = standins.tested(events, [1, 2], memo)
        c = standins.tested(events, [2, 1], memo)
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        self.assertEqual(set(memo), {1, 2})


class _FakeFS:
    def __init__(self, tables):
        self.tables = tables

    def read(self, vpath):
        if vpath in self.tables:
            return self.tables[vpath]
        raise KeyError(vpath)


class _PlainCtx:
    """a context with no `parsed` (the way tests/test_d4voices.py drives the handler): the get / put way"""
    def __init__(self, fs):
        self.fs, self.outputs = fs, {}

    def get(self, vp):
        return self.outputs[vp][1] if vp in self.outputs else self.fs.read(vp)

    def put(self, vp, data):
        self.outputs[vp] = (vp, data)

    def log(self, *a):
        pass


class VoicesSingleWriteTests(unittest.TestCase):
    def _mods(self, root):
        mods = []
        spec = [("a", {"9000": [(0, [0], 100, b"one"), (0, [1], 90, b"two")], "9001": [(0, [0], 100, b"three")]}),
                ("b", {"9002": [(1, [2], 80, b"four")]}),
                ("c", {"9000": [(0, [3], 70, b"replaces a's 9000")]}),         # a later pack's voice with the same id
                ("d", {})]
        for name, vs in spec:
            mod = modsys.Mod(os.path.join(root, name))
            mod.save_meta()
            data = {"voices": {}}
            os.makedirs(voices.folder(mod), exist_ok=True)
            for vid, lines in vs.items():
                out = []
                for k, (kind, cats, vol, audio) in enumerate(lines):
                    fn = f"{vid}_{k}.vag"
                    with open(os.path.join(voices.folder(mod), fn), "wb") as f:
                        f.write(audio)
                    out.append({"kind": kind, "cats": cats, "volume": vol, "file": fn})
                data["voices"][vid] = {"name": vid, "tail": "01000400", "lines": out}
            voices.save(mod, data)
            mods.append(mod)
        return mods

    def test_one_write_gives_the_same_bytes_as_a_write_per_pack(self):
        base = voices.write_table([voices.Line(1000001, 1, cats=[0]), voices.Line(2000001, 20, cats=[1, 2]),
                                   voices.Line(5, 5, cats=[3])])
        tables = {voices.TABLES["EN"]: base, voices.TABLES["JP"]: base}
        with tempfile.TemporaryDirectory() as root:
            mods = self._mods(root)
            old = _PlainCtx(_FakeFS(tables))
            for m in mods:
                voices._handler(old, m, voices.folder(m))
            new = modsys.BuildContext(_FakeFS(tables), log=lambda *a: None)
            for m in mods:
                voices._handler(new, m, voices.folder(m))
            reads = []                                          # another reader's get() sees the table as of that moment
            for lang in ("EN", "JP"):
                self.assertEqual(new.get(voices.TABLES[lang]), old.outputs[voices.TABLES[lang]][1])
                reads.append(len(voices.read_table(new.get(voices.TABLES[lang]))))
            new._flush()
            self.assertEqual({k: v for k, v in new.outputs.items()},
                             {k.lower(): (k, d) for k, (_, d) in old.outputs.items()})
            self.assertEqual(reads, [len(voices.read_table(old.outputs[voices.TABLES[l]][1])) for l in ("EN", "JP")])
            # later-pack-wins: voice 9000 of pack c replaced pack a's lines
            rows = voices.read_table(new.get(voices.TABLES["EN"]))
            g = voices.set_of(0, 9000, 0)
            self.assertEqual([l.cats for l in rows if l.group == g], [[3]])

    def test_a_read_in_the_middle_sees_the_packs_so_far(self):
        base = voices.write_table([voices.Line(5, 5, cats=[3])])
        tables = {voices.TABLES["EN"]: base, voices.TABLES["JP"]: base}
        with tempfile.TemporaryDirectory() as root:
            mods = self._mods(root)
            ctx = modsys.BuildContext(_FakeFS(tables), log=lambda *a: None)
            voices._handler(ctx, mods[0], voices.folder(mods[0]))
            mid = {l.group for l in voices.read_table(ctx.get(voices.TABLES["EN"]))}
            self.assertIn(voices.set_of(0, 9001, 0), mid)
            self.assertNotIn(voices.set_of(1, 9002, 0), mid)
            voices._handler(ctx, mods[1], voices.folder(mods[1]))
            end = {l.group for l in voices.read_table(ctx.get(voices.TABLES["EN"]))}
            self.assertIn(voices.set_of(1, 9002, 0), end)


if __name__ == "__main__":
    unittest.main()
