"""3603 / 3613 (every target) is a selector: as a place the game adds nothing (0x140088050), the map's (0, 0, 0)."""
import numpy as np

from d5lib import stage


def _stage(zero):
    return stage.Stage(stage.Setup(targets=[(120.0, 0.0, 0.0)], map_zero=zero))


def test_every_target_is_no_place():
    st = _stage((-600.0, 50.0, -120.0))
    for ref in (3603, 3613, 13603, 13613):
        assert np.allclose(st.where(ref), (-600.0, 50.0, -120.0))
    assert np.allclose(st.where(3600), (120.0, 0.0, 0.0))       # the main target is a place


def test_without_a_map_it_is_the_origin():
    assert np.allclose(_stage(None).where(3603), 0.0)


def _two(ground=(-600.0, 50.0, -120.0)):
    return stage.Stage(stage.Setup(targets=[(120.0, 0.0, 0.0), (240.0, 0.0, 0.0)], map_zero=ground))


def _targets(st):
    return stage._selected_actors(st, 3603)


def test_a_mover_shakes_every_target_where_it_stands():
    """Final Punch 29092: `6642 3603, 3603, 0, 10, 0, 0, 0` then the same with 0. The viewer sent the target to the map's corner."""
    st = _two()
    before = [t.pos.copy() for t in _targets(st)]
    assert len(before) == 2 and not np.allclose(before[0], before[1])
    stage._h_move(st, [3603, 3603, 0, 10, 0, 0, 0], 0, None)
    moved = [t.pos - b for t, b in zip(_targets(st), before)]
    assert np.allclose(moved[0], moved[1]) and np.isclose(np.linalg.norm(moved[0]), np.linalg.norm(st.off([0, 0, 0, 10, 0], 2)))
    stage._h_move(st, [3603, 3603, 0, 0, 0, 0, 0], 2, None)
    assert all(np.allclose(t.pos, b) for t, b in zip(_targets(st), before))


def test_a_group_anchor_is_the_moved_units_own_base():
    """0x1401707e0: with 3603 as the anchor a scene actor goes to its own base place, not to a target"""
    st = _two()
    ac = st.actor(1003)
    base = ac.base.copy()
    ac.pos = ac.pos + 500.0
    stage._h_move(st, [1003, 3603, 0, 0, 0, 0, 0], 0, None)
    assert np.allclose(ac.pos, base)


def test_one_target_as_anchor_is_unchanged():
    st = _two()
    stage._h_move(st, [1003, 3600, 0, 0, 0, 0, 0], 0, None)
    assert np.allclose(st.actor(1003).pos, (120.0, 0.0, 0.0))
