"""DRPGOUTFIT1: a donor child reference that dangles in the donor must not become live through ownanim._merge."""
import pytest

from d5lib import anm, ownanim


def _block(anims, params, nested_node_id=0):
    """anims: [(id, root)]; one animation 6007 whose anonymous node starts a child (params[0])."""
    b = anm.AnmBlock(1)
    b.animations = [anm.Animation(i, r) for i, r in anims]
    b.cells = [anm.Cell(0, 0, 0, 0, 0, 0, 0, 0, 0), anm.Cell(0, 0, 0, 0, 0, 0, 10, 10, 0)]
    b.pivots = [anm.Pivot(0, 0)]
    b.transforms = [anm.Transform(0, 0, 0, 0, 100, 100, 0)]
    b.colors = []
    b.params = params
    b.nodes = [anm.Node(0, 0, 0, 0, 0, 0, -1, 0, -1, 1),
               anm.Node(nested_node_id, 0, 0, 0, 0, 0, 0, 1, -1, -1)]
    b.keys = [anm.Key(0, 0x100, 0, 0, 0, 0)]
    return b


def _motion():
    b = _block([(1001, 0)], [])             # the shared stub 1001
    b.params = []
    b.nodes = [anm.Node(0, 0, 0, 0, 0, 0, -1, 0, -1, 1), anm.Node(0, 0, 0, 0, 0, 0, 0, 1, -1, -1)]
    b.keys = [anm.Key(0, 0, 1, 0, 0, 0)]
    return b


def _refs(b, ko):
    return [(k.flags & 0xFF00) for k in b.keys[ko:] if k.flags & 0xFF00]


def test_old_merge_makes_the_dangling_reference_live():
    donor = _block([(6007, 0)], [1001])      # 6007 -> 1001, not in the donor
    with pytest.raises(ValueError, match=r"\[1001\]"):
        ownanim._merge(_motion(), donor, neutralize_children=False)


def test_merge_neutralizes_a_dangling_reference():
    donor = _block([(6007, 0)], [1001])
    m = _motion()
    merged, _ = ownanim._merge(m, donor)
    assert _refs(merged, len(m.keys)) == []
    assert _refs(donor, 0) == [0x100]        # the input is not modified


def test_a_reference_that_resolves_in_the_donor_is_kept():
    donor = _block([(6007, 0), (8000, 0)], [8000])
    donor.animations = [anm.Animation(6007, 0), anm.Animation(8000, 0)]
    m = _motion()
    merged, _ = ownanim._merge(m, donor)
    assert _refs(merged, len(m.keys)) == [0x100]


def test_a_named_node_binding_is_not_touched():
    donor = _block([(6007, 0)], [1001], nested_node_id=5)
    m = _motion()
    merged, _ = ownanim._merge(m, donor)
    assert _refs(merged, len(m.keys)) == [0x100]
