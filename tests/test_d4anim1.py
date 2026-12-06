"""D4ANIM1: spawn / despawn keys that carry a cell (anm_node_dispatch_attachments 0x1402f9130 tests byte +3 and the
param index, never the cell).  D4 banks carry the parent's cell on the 0x200 despawn key (Gig 340 walk 1021) and an
empty cell on the 0x100 spawn key (Arsailles 5308 1051 smoke), which the old `not k.cell` test misread."""
import unittest

from d5lib import anm
from tests.test_anm_child_actor import _file, _cells

G = dict(nested=True, game=True)


class KeysWithCellsTests(unittest.TestCase):
    def test_despawn_key_that_carries_a_picture_still_ends_the_child(self):
        f = _file()
        f.blocks[0].keys[3] = anm.Key(12, 0x200, 1, 0, 0, 0)       # t12: despawn AND the body picture
        self.assertEqual(_cells(f, 9, **G), [(10, 10), (20, 20)])
        self.assertEqual(_cells(f, 12, **G), [(10, 10)])
        self.assertEqual(_cells(f, 14, **G), [(10, 10)])

    def test_spawn_key_on_an_empty_cell_starts_the_child(self):
        f = _file()
        f.blocks[0].keys[1] = anm.Key(4, 0x100, 0, 0, 0, 0)
        f.blocks[0].cells[0] = anm.Cell(0, 0, 0, 0, 0, 0, 0, 0, 0)
        f.blocks[0].cells.append(anm.Cell(0, 0, 0, 0, 0, 0, 0, 0, 0))   # an empty cell other than cell 0
        f.blocks[0].keys[1] = anm.Key(4, 0x100, 3, 0, 0, 0)
        self.assertEqual(_cells(f, 5, **G), [(20, 20)])
        self.assertEqual(_cells(f, 9, **G), [(10, 10), (20, 20)])

    def test_despawn_with_a_negative_parameter_does_not_end_the_child(self):
        """the game's despawn needs a valid (non-negative) parameter index too (anm_node_dispatch_attachments)"""
        f = _file()
        f.blocks[0].keys[3] = anm.Key(12, 0x200, 1, 0, 0, 0xFFFF)       # t12: despawn with param -1, and the body picture
        self.assertEqual(_cells(f, 11, **G), [(10, 10), (20, 20)])
        self.assertEqual(_cells(f, 14, **G), [(10, 10), (20, 20)])

    def test_spawn_with_no_parameter_does_nothing(self):
        f = _file()
        f.blocks[0].keys[1] = anm.Key(4, 0x100, 0, 0, 0, 0xFFFF)         # param -1
        self.assertEqual(_cells(f, 9, **G), [(10, 10)])


if __name__ == "__main__":
    unittest.main()
