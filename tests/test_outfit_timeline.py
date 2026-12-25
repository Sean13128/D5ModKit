"""DRPGHUM2: the staging gate of d5lib.outfit_timeline (installed art kept, animation tables from the timeline build)."""
import copy
import types
import unittest

from d5lib import outfit_timeline as ot


def bank(cells=3, pivots=2, keys=((0, 0, 1, 0, 0),), xforms=(1, 2)):
    K = [types.SimpleNamespace(time=t, flags=f, cell=c, color=co, param=p, xform=x) for (t, f, c, co, p), x in zip(keys, xforms)]
    blk = types.SimpleNamespace(id=1, animations=["a"], nodes=["n"], keys=K, cells=list(range(cells)), pivots=list(range(pivots)),
                                transforms=[0], texture_infos=[1], palette_infos=[1], pad=b"", colors=[], params=[], count9=0,
                                tex_base=0, pal_base=0)
    return types.SimpleNamespace(blocks=[blk], hdr_unk=b"", trailing=b"", textures=[1], palettes=[1])


class Gate(unittest.TestCase):
    def test_near_ignores_xform_index_only(self):
        a, b = bank(), bank()
        b.blocks[0].keys[0].xform = 99
        self.assertTrue(ot.tables_near(a, b))
        self.assertFalse(ot.tables_equal(a, b))

    def test_near_rejects_changed_cell_or_pivot_count(self):
        a = bank()
        c = bank(); c.blocks[0].keys[0].cell = 2
        d = bank(pivots=3)
        self.assertFalse(ot.tables_near(a, c))
        self.assertFalse(ot.tables_near(a, d))

    def test_installed_art_kept_and_appended_pivots_taken(self):
        built = bank(pivots=4); built.blocks[0].pivots = [10, 11, 12, 13]
        built.blocks[0].cells = ["x"] * 3
        inst = bank(pivots=2); inst.blocks[0].pivots = [20, 21]; inst.blocks[0].cells = ["i"] * 3; inst.blocks[0].id = 7
        out = ot.with_installed_art(built, inst)
        self.assertEqual(out.blocks[0].pivots, [20, 21, 12, 13])
        self.assertEqual(out.blocks[0].cells, ["i"] * 3)
        self.assertEqual(out.blocks[0].id, 7)
        self.assertEqual(built.blocks[0].cells, ["x"] * 3)      # the input is not touched


def real_bank(weapon_flag):
    """two animations: 1 (a timeline motion) and 2 (idle with an attachment key whose flag differs between builds)"""
    from d5lib import anm
    b = anm.AnmBlock(1)
    b.animations = [anm.Animation(1, 0), anm.Animation(2, 1)]
    b.nodes = [anm.Node(0, 0, 0, 0, 0, 0, 0, 1, -1, -1), anm.Node(0, 0, 0, 0, 0, 0, 1, 1, -1, -1)]
    b.keys = [anm.Key(0, 0, 1, 0, 0, 0), anm.Key(0, weapon_flag, 0, 1, 0, 0)]
    b.cells = [anm.Cell(0, 0, 0, 0, 0, 0, 1, 1, 0)] * 2
    b.transforms = [anm.Transform(0, 0, 0, 0, 100, 100, 0), anm.Transform(5, 5, 0, 0, 100, 100, 0)]
    b.pivots = [anm.Pivot(0, 0)]
    b.colors = [anm.Color((128,) * 20)]
    b.params = [0, 0, 0]
    f = anm.AnmFile.__new__(anm.AnmFile)
    f.blocks = [b]
    f.hdr_unk = b""
    f.trailing = b""
    return f


class Graft(unittest.TestCase):
    def test_only_untouched_animations_may_differ_and_are_taken_from_installed(self):
        plain, inst = real_bank(0x200), real_bank(0x100)          # idle (2) differs, motion 1 is the same
        self.assertEqual(ot.differing_animations(plain, inst), {2})
        self.assertTrue(ot.same_but_in(plain, inst, {2}))
        self.assertFalse(ot.same_but_in(plain, inst, {1}))        # a difference in a motion the timeline rewrites: no graft
        built = copy.deepcopy(plain)
        built.blocks[0].keys[0].cell = 1                             # the timeline build redrew motion 1
        out = ot.graft_animations(built, inst, [2])
        self.assertEqual(ot.animation_signature(out.blocks[0], 2), ot.animation_signature(inst.blocks[0], 2))
        self.assertEqual(out.blocks[0].keys[0].cell, 1)              # motion 1 stays the timeline's
        self.assertEqual(built.blocks[0].keys[1].flags, 0x200)       # input untouched
        self.assertEqual(len(out.blocks[0].nodes), 3)


if __name__ == "__main__":
    unittest.main()
