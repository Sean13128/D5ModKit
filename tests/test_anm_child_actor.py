"""D1CANIM1: an ordinary animation draws the child actors its 0x100 keys start (D1C-ANM-20).

The comparator for Disgaea 1 Complete (Tools/source_readers/d1c) reads 82 monster motions as different from the
installed packs only because the kit evaluator drew a 0x100 key for the one tick it is the node's active key:
Prism's weapon, Lamington's hair, Don Joaquin's sword.  In the source the key starts a child actor with its own clock
that lives until a 0x200 key (reader and Unicorn-checked game code), while the node goes on with its own keys.
"""
import unittest

from d5lib import anm


def _file():
    b = anm.AnmBlock(1)
    b.animations = [anm.Animation(1, 0), anm.Animation(8000, 3)]
    b.cells = [anm.Cell(0, 0, 0, 0, 0, 0, 0, 0, 0), anm.Cell(0, 0, 0, 0, 0, 0, 10, 10, 0),
               anm.Cell(0, 0, 0, 0, 0, 0, 20, 20, 0)]
    b.pivots = [anm.Pivot(0, 0)] if hasattr(anm, "Pivot") else []
    b.transforms = [anm.Transform(0, 0, 0, 0, 100, 100, 0)]
    b.colors = []
    b.params = [8000]
    # animation 1: root 0 (control) -> node 1 (group) -> node 2 (the body node, five keys)
    b.nodes = [anm.Node(0, 0, 0, 0, 0, 0, -1, 0, -1, 1),
               anm.Node(0, 0, 0, 0, 0, 0, -1, 0, 2, -1),
               anm.Node(0, 0, 0, 0, 0, 0, 0, 5, -1, -1),
               anm.Node(0, 0, 0, 0, 0, 0, -1, 0, -1, 4),
               anm.Node(0, 0, 0, 0, 0, 0, 5, 1, -1, -1)]
    b.keys = [anm.Key(0, 0, 1, 0, 0, 0),            # t0: the body picture (cell 1)
              anm.Key(4, 0x100, 0, 0, 0, 0),        # t4: start the child (params[0] = 8000), no picture of its own
              anm.Key(8, 0, 1, 0, 0, 0),            # t8: the body picture again, the child still lives
              anm.Key(12, 0x200, 0, 0, 0, 0),       # t12: end of the child
              anm.Key(16, 0, 1, 0, 0, 0),
              anm.Key(0, 0, 2, 0, 0, 0)]            # child animation 8000: one 20 x 20 picture
    return anm.AnmFile([b], [], [])


def _cells(f, t, **kw):
    return sorted((it.cell.w, it.cell.h) for it in anm.evaluate(f, ("id", 1), float(t), **kw) if it.cell.w)


class ChildActorTests(unittest.TestCase):
    def test_the_child_lives_from_its_0x100_key_to_the_0x200_key(self):
        f = _file()
        self.assertFalse(anm.is_stub(f, 0, 0))
        g = dict(nested=True, game=True)
        self.assertEqual(_cells(f, 2, **g), [(10, 10)])                     # before the key: the body only
        self.assertEqual(_cells(f, 5, **g), [(20, 20)])                     # the key itself: the child
        self.assertEqual(_cells(f, 9, **g), [(10, 10), (20, 20)])           # the node moved on, the child stays
        self.assertEqual(_cells(f, 11, **g), [(10, 10), (20, 20)])
        self.assertEqual(_cells(f, 12, **g), [])                            # 0x200 ends it (key without a picture)
        self.assertEqual(_cells(f, 17, **g), [(10, 10)])

    def test_without_nested_and_game_nothing_changes(self):
        f = _file()
        for kw in (dict(), dict(nested=True), dict(game=True)):
            self.assertEqual(_cells(f, 9, **kw), [(10, 10)], kw)
            self.assertEqual(_cells(f, 5, **kw), [], kw)

    def test_a_named_node_is_a_binding_not_a_child_actor(self):
        f = _file()
        f.blocks[0].nodes[2].id = 1          # D1C-ANM-20: node id 1 plays the body's motion, only anonymous nodes spawn
        self.assertEqual(_cells(f, 9, nested=True, game=True), [(10, 10)])

    def test_a_child_naming_a_motion_missing_from_the_record_draws_nothing(self):
        """DRPGCHILD1: the game resolves an anonymous node's child in the actor's OWN record and, when the motion id is
        not there, plays the record's first motion (anm_actor_select_motion 0x1402f4ba0: 'falling back to first motion',
        animation 0 = empty).  The vanilla donors of the DRPG outfit packs (anm00520/670/780/790, 6007 node 38 -> 1001)
        carry exactly such a dangling reference; merged into one block with the 1001 stub (ownanim._merge) it becomes
        live and the game draws a second, front-facing body (importer fault, not an evaluator one)."""
        f = _file()
        f.blocks[0].params = [8999]           # no animation 8999 in the record: nothing to draw
        self.assertEqual(_cells(f, 9, nested=True, game=True), [(10, 10)])
        f.blocks[0].params = [8000]           # the same key, the motion present: the child is drawn
        self.assertEqual(_cells(f, 9, nested=True, game=True), [(10, 10), (20, 20)])


if __name__ == "__main__":
    unittest.main()
