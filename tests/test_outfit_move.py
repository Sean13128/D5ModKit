"""Move outfits to another mod (d5lib.outfits.move_outfits).

Two throwaway mods in a temp folder; the char.dat / JobRank.dat tables are the clean game's (read-only), the anm files
are small stand-ins.  Skipped when the clean Disgaea 5 data is not on this machine.
"""
import json
import os
import shutil
import tempfile
import unittest

from d5lib import database, dbpatch, modsys, outfits

GAME = "/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)"
ANM = "Anime/ANM_HI_JP.dat/anm{:05d}.lzs"


def sprite_files(N, slot):
    return [N, N + 1, N + 2, N + 10000, N + 10001, slot + 2, slot + 10000]


@unittest.skipUnless(os.path.isdir(GAME), "clean Disgaea 5 data not available")
class OutfitMoveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from d5lib.gamefs import GameFS
        cls.fs = GameFS(GAME)

    def setUp(self):
        base = os.environ.get("TMPDIR") or tempfile.gettempdir()
        self.tmp = tempfile.mkdtemp(prefix="outfitmove-", dir=base)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.mm = modsys.ModManager(self.tmp)
        self.src = self.mm.create("Source Mod")
        self.dst = self.mm.create("Target Mod")
        self.log = []

    # -- builders
    def add_rows(self, mod, ids, sprite, base_row=10):
        van, ed = outfits._char_tables(self.fs, mod)
        tmpl = next(r for r in van.rows if r["id"] == base_row)
        for i in ids:
            r = tmpl.copy()
            r.set("id", i)
            r.set("sprite_id", sprite)
            r.set("color_id", i)
            outfits.put_row(ed, r)
        mod.save_patch("db", "char.dat.json", dbpatch.diff_table(van, ed))

    def put_file(self, rel, data, mod=None):
        p = os.path.join((mod or self.src).patches_dir, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)

    def add_outfit(self, slot, N, base=10, name=None, rich=True, mod=None, sprite_in_files=True):
        mod = mod or self.src
        self.add_rows(mod, [slot], N)
        data = outfits._data(mod)
        data.setdefault("pairs", []).append([base, slot])
        data.setdefault("names", {})[str(slot)] = name or f"Outfit {slot}"
        data.setdefault("own_sprites", []).extend([N, N + 1])
        if rich:
            data.setdefault("portraits", {})[str(slot)] = "own"
            data.setdefault("own_voice", []).append(slot)
            data.setdefault("own_fields", {})[str(slot)] = {"weapon_mastery": {"mastery_sword": 33}}
            data.setdefault("icons", {})[str(slot)] = [900000 + slot, 900817 + slot]
        mod.save_patch("outfits", "outfits.json", data)
        outfits.save(mod, outfits.load(mod))
        if sprite_in_files:
            for n in sprite_files(N, slot):
                mod.write_file(ANM.format(n), f"anm{n}".encode())
        self.put_file(f"outfits/face_{slot}.png", b"face%d" % slot, mod)
        self.put_file(f"outfits/parts_{N}.json", b"{}", mod)
        self.put_file(f"outfits/source_{N}.anm", b"src%d" % N, mod)
        self.put_file(f"outfits/partmap_{N}/part1.png", b"p1", mod)
        self.put_file(f"outfits/portrait_{N + 10000}.json", b"{}", mod)
        self.put_file(f"characters/portrait_{N + 10000}.json", b"{}", mod)
        self.put_file(f"grips/{N}.json", b"{}", mod)
        return N

    def tree(self, mod):
        out = {}
        for root, _, files in os.walk(mod.folder):
            for fn in files:
                p = os.path.join(root, fn)
                with open(p, "rb") as f:
                    out[os.path.relpath(p, mod.folder)] = f.read()
        return out

    def all_files(self, mod, N, slot):
        return [mod.file_path(ANM.format(n)) for n in sprite_files(N, slot)] + [
            os.path.join(mod.patches_dir, *r.split("/")) for r in (
                f"outfits/face_{slot}.png", f"outfits/parts_{N}.json", f"outfits/source_{N}.anm",
                f"outfits/partmap_{N}/part1.png", f"outfits/portrait_{N + 10000}.json",
                f"characters/portrait_{N + 10000}.json", f"grips/{N}.json")]

    def row_ids(self, mod):
        _, ed = outfits._char_tables(self.fs, mod)
        van = database.load_table("char.dat", self.fs.read(outfits.CHAR))
        vrows = {r["id"]: r.to_dict() for r in van.rows}
        return {r["id"] for r in ed.rows if r["id"] not in vrows or r.to_dict() != vrows[r["id"]]}

    # -- tests
    def test_everything_arrives_and_leaves_and_the_rest_stays(self):
        self.add_outfit(470, 13370)          # a reserved dummy row
        self.add_outfit(471, 13380)          # an added row
        self.add_outfit(480, 13390)          # stays behind
        self.put_file("outfits/event_sheets.json", json.dumps({"471": {"7002": 13385}}).encode())
        self.src.write_file(ANM.format(13385), b"sheet")
        self.put_file("outfits/drpg_units.json", json.dumps({"u1": 471, "u2": 480}).encode())
        before = self.tree(self.src)
        plans = outfits.move_outfits(self.fs, self.src, self.dst, [470, 471], log=self.log.append)
        self.assertEqual([p["slot"] for p in plans], [470, 471])
        # target: records, rows, files
        self.assertEqual({tuple(p) for p in outfits.load(self.dst)}, {(10, 470), (10, 471)})
        self.assertEqual(outfits.load_names(self.dst), {470: "Outfit 470", 471: "Outfit 471"})
        d = outfits._data(self.dst)
        self.assertEqual(d["portraits"], {"470": "own", "471": "own"})
        self.assertEqual(d["own_voice"], [470, 471])
        self.assertEqual(sorted(d["own_sprites"]), [13370, 13371, 13380, 13381])
        self.assertEqual(outfits.load_own_fields(self.dst)[471], {"weapon_mastery": {"mastery_sword": 33}})
        self.assertEqual(d["icons"]["470"], [900470, 900817 + 470])
        self.assertEqual(self.row_ids(self.dst), {470, 471})
        self.assertIn(outfits.SYSTEM_MOD_ID, self.dst.meta["requires"])
        for N, slot in ((13370, 470), (13380, 471)):
            for p in self.all_files(self.dst, N, slot):
                self.assertTrue(os.path.exists(p), p)
            for p in self.all_files(self.src, N, slot):
                self.assertFalse(os.path.exists(p), p)
        self.assertTrue(self.dst.has_file(ANM.format(13385)))
        self.assertFalse(self.src.has_file(ANM.format(13385)))
        self.assertEqual(self.dst.load_patch("outfits", "event_sheets.json"), {"471": {"7002": 13385}})
        self.assertEqual(self.dst.load_patch("outfits", "drpg_units.json"), {"u1": 471})
        self.assertEqual(self.dst.read_file(ANM.format(13371)), b"anm13371")
        # source: the staying outfit is untouched, the moved ones are gone from every record
        self.assertEqual(outfits.load(self.src), [[10, 480]])
        self.assertEqual(self.row_ids(self.src), {480})
        s = outfits._data(self.src)
        self.assertEqual((s["names"], s["own_voice"], s["own_sprites"], s["portraits"]),
                         ({"480": "Outfit 480"}, [480], [13390, 13391], {"480": "own"}))
        self.assertEqual(list(s["icons"]), ["480"])
        self.assertEqual(self.src.load_patch("outfits", "event_sheets.json"), None)
        self.assertEqual(self.src.load_patch("outfits", "drpg_units.json"), {"u2": 480})
        for p in self.all_files(self.src, 13390, 480):
            self.assertTrue(os.path.exists(p), p)
        # nothing else of the source changed
        after = self.tree(self.src)
        gone = {k for k in before if k not in after}
        self.assertTrue(all(any(t in k for t in ("13370", "13371", "13372", "23370", "23371", "472", "10470", "13380",
                                                 "13381", "13382", "23380", "23381", "473", "10471", "13385",
                                                 "_471", "_470", "event_sheets"))
                            for k in gone), gone)
        self.assertEqual(len(self.log), 2)

    def test_into_a_mod_that_has_its_own_outfit(self):
        self.add_outfit(470, 13370)
        self.add_outfit(480, 13390, mod=self.dst)
        outfits.move_outfits(self.fs, self.src, self.dst, [470])
        self.assertEqual({tuple(p) for p in outfits.load(self.dst)}, {(10, 470), (10, 480)})
        self.assertEqual(self.row_ids(self.dst), {470, 480})
        self.assertEqual(outfits.load(self.src), [])
        self.assertEqual(self.row_ids(self.src), set())
        self.assertIsNone(self.src.load_patch("outfits", "outfits.json"))
        self.assertIsNone(self.src.load_patch("db", "char.dat.json"))

    def test_generic_family_moves_with_its_jobrank_rows(self):
        van, ed = outfits._char_tables(self.fs, self.src)
        jvan, jed = outfits._jobrank_tables(self.fs, self.src)
        rows = {r["id"]: r for r in ed.rows}
        jrows = {r["id"]: r for r in jed.rows}
        T = 9500
        for k in (0, 1):
            r = rows[1010 + k].copy()
            r.set("id", T + k)
            r.set("sprite_id", T)
            ed.rows.append(r)
            j = jrows[1010 + k].copy()
            j.set("id", T + k)
            jed.rows.append(j)
        self.src.save_patch("db", "char.dat.json", dbpatch.diff_table(van, ed))
        self.src.save_patch("db", "JobRank.dat.json", dbpatch.diff_table(jvan, jed))
        outfits.save(self.src, [[1010, T]], own_sprites=[T, T + 1], names={T: "Family"})
        nums = [T, T + 1, T + 2] + list(range(T + 10000, T + 10000 + outfits.GENERIC_COLOURS))
        for n in nums:
            self.src.write_file(ANM.format(n), b"f")
        outfits.move_outfits(self.fs, self.src, self.dst, [T])
        self.assertEqual(self.row_ids(self.dst), {T, T + 1})
        self.assertEqual({r["id"] for r in outfits._jobrank_tables(self.fs, self.dst)[1].rows}
                         - {r["id"] for r in outfits._jobrank_tables(self.fs, self.dst)[0].rows}, {T, T + 1})
        for n in nums:
            self.assertTrue(self.dst.has_file(ANM.format(n)))
            self.assertFalse(self.src.has_file(ANM.format(n)))
        self.assertEqual(self.row_ids(self.src), set())
        self.assertEqual(outfits._jobrank_tables(self.fs, self.src)[1].rows.__len__(), len(jvan.rows))

    def test_clash_refuses_and_changes_nothing(self):
        for label, prep in (
                ("slot", lambda: self.add_outfit(470, 13999, mod=self.dst)),
                ("sprite", lambda: self.add_outfit(471, 13370, mod=self.dst)),
                ("file", lambda: self.dst.write_file(ANM.format(13371), b"mine")),
                ("patch file", lambda: self.put_file("outfits/parts_13370.json", b"{}", self.dst)),
                ("row", lambda: self.add_rows(self.dst, [470], 1))):
            with self.subTest(label):
                self.setUp()
                self.add_outfit(470, 13370)
                self.add_outfit(480, 13390)
                prep()
                a, b = self.tree(self.src), self.tree(self.dst)
                with self.assertRaises(outfits.OutfitMoveError) as cm:
                    outfits.move_outfits(self.fs, self.src, self.dst, [470, 480])
                self.assertTrue(cm.exception.problems)
                self.assertEqual(self.tree(self.src), a)
                self.assertEqual(self.tree(self.dst), b)

    def test_unknown_slot_and_same_mod_refused(self):
        self.add_outfit(470, 13370)
        with self.assertRaises(outfits.OutfitMoveError):
            outfits.move_outfits(self.fs, self.src, self.dst, [999])
        with self.assertRaises(outfits.OutfitMoveError):
            outfits.move_outfits(self.fs, self.src, self.src, [470])
        self.assertEqual(outfits.load(self.src), [[10, 470]])

    def test_shared_sprite_moves_only_together(self):
        self.add_outfit(470, 13370)
        self.add_outfit(480, 13380)
        self.add_rows(self.src, [470, 480], 13370)              # both outfits use sprite 13370
        before = self.tree(self.src)
        with self.assertRaises(outfits.OutfitMoveError) as cm:
            outfits.move_outfits(self.fs, self.src, self.dst, [470])
        self.assertIn("480", " ".join(cm.exception.problems))
        self.assertEqual(self.tree(self.src), before)
        self.assertEqual(self.tree(self.dst), {"mod.json": self.tree(self.dst)["mod.json"]})
        outfits.move_outfits(self.fs, self.src, self.dst, [470, 480])
        self.assertEqual(outfits.load(self.src), [])
        self.assertEqual({tuple(p) for p in outfits.load(self.dst)}, {(10, 470), (10, 480)})
        self.assertTrue(self.dst.has_file(ANM.format(13370)))

    def test_own_ids_the_source_defines_are_refused(self):
        self.add_outfit(470, 13370)
        self.add_outfit(480, 13380)
        data = outfits._data(self.src)
        data["own_fields"]["470"] = {"skills": {"learn1_skill": 8888, "learn1_level": 1}}
        data["own_fields"]["480"] = {"overload": {"overload_id": 77}}
        self.src.save_patch("outfits", "outfits.json", data)
        self.src.save_patch("db", "magic.dat.json", {"table": "magic.dat", "added": [{"id": 8888}]})
        with self.assertRaises(outfits.OutfitMoveError) as cm:
            outfits.move_outfits(self.fs, self.src, self.dst, [470])
        self.assertIn("8888", str(cm.exception))
        # an id the source does not define is fine; so is 480 once its overload is the game's
        self.src.save_patch("skills", "skills.json", {"skills": {str(1000000 + 77): {}}})
        with self.assertRaises(outfits.OutfitMoveError):
            outfits.move_outfits(self.fs, self.src, self.dst, [480])
        data["own_fields"]["470"] = {"skills": {"learn1_skill": 5, "learn1_level": 1}}
        self.src.save_patch("outfits", "outfits.json", data)
        self.src.save_patch("db", "magic.dat.json", None)
        outfits.move_outfits(self.fs, self.src, self.dst, [470])
        self.assertEqual(outfits.load_own_fields(self.dst)[470]["skills"]["learn1_skill"], 5)

    def test_failure_while_copying_puts_the_target_back(self):
        self.add_outfit(470, 13370)
        self.add_outfit(480, 13380, mod=self.dst)
        a, b = self.tree(self.src), self.tree(self.dst)
        real = outfits._verify_move

        def boom(*args):
            raise RuntimeError("verify failed")
        outfits._verify_move = boom
        try:
            with self.assertRaises(RuntimeError):
                outfits.move_outfits(self.fs, self.src, self.dst, [470])
        finally:
            outfits._verify_move = real
        self.assertEqual(self.tree(self.src), a)
        self.assertEqual(self.tree(self.dst), b)


if __name__ == "__main__":
    unittest.main()
