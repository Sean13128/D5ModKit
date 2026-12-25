"""MOUNTAUDIT1: tools/mount_audit.py (weapon mount comparison) and the DD2 mount-show-key rule.

No game data: the banks are built in memory.  Animation 1 draws a body part, carries a group and a sword mount (node 11:
a show key at time 0 whose parameter names the weapon model's motion 21, a second key at time 10 that turns the mount
by 30 degrees); animation 2 is a stub that shows animation 1 through a 0x100 key moved 100 px to the right."""
import copy
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / 'tools'))

from d5lib import anm, dd2source  # noqa: E402
import mount_audit as M  # noqa: E402


def make_bank(mount_x=5, mount_rot2=30, mount_id=11, param=21, flags0=0x100, group_x=10):
    b = anm.AnmBlock(7)
    b.params = [param, 1]
    b.cells = [anm.Cell(0, 0, 0, 0, 0, 0, 0, 0, 0), anm.Cell(0, 0, 0, 0, 0, 0, 8, 8, 0)]
    b.pivots = [anm.Pivot(0, 0)]
    b.colors = [anm.Color((128, 128, 128, 255) * 5)]
    b.transforms = [anm.Transform(group_x, 20, 0, 0, 100, 100, 0),          # 0 group
                    anm.Transform(mount_x, -3, 0, 0, 100, 100, 0),          # 1 mount, first key
                    anm.Transform(15, -3, 0, 0, 100, 100, mount_rot2),      # 2 mount, second key
                    anm.Transform(100, 0, 0, 0, 100, 100, 0),               # 3 stub child placement
                    anm.Transform(0, 0, 0, 0, 100, 100, 0)]                 # 4 body part
    b.keys = [anm.Key(0, 5, 0, 4, 0, 0),                                    # 0 control of animation 1
              anm.Key(0, 0, 0, 0, 0, 0),                                    # 1 group
              anm.Key(0, flags0, 0, 1, 0, 0), anm.Key(10, 0, 0, 2, 0, 0),   # 2, 3 mount
              anm.Key(0, 0, 1, 4, 0, 1),                                    # 4 body part (draws cell 1)
              anm.Key(0, 5, 0, 4, 0, 1),                                    # 5 control of animation 2
              anm.Key(0, 0x100, 0, 3, 0, 1)]                                # 6 stub: show animation id params[1] = 1
    b.nodes = [anm.Node(0, 0, 0, 0, 0, 0, 0, 1, -1, 1),                     # 0 root of 1
               anm.Node(0, 0, 0, 0, 0, 0, 1, 1, -1, -1),                    # 1 group, child 2
               anm.Node(mount_id, 0x100, 0, 0, 0, 0, 2, 2, -1, 3),          # 2 mount
               anm.Node(0, 0, 0, 0, 0, 0, 4, 1, -1, -1),                    # 3 body part
               anm.Node(0, 0, 0, 0, 0, 0, 5, 1, -1, 5),                     # 4 root of 2
               anm.Node(0, 0, 0, 0, 0, 0, 6, 1, -1, -1)]                    # 5 stub node
    b.nodes[1].child = 2
    b.nodes[0].next = 1
    b.nodes[4].next = 5
    b.animations = [anm.Animation(1, 0), anm.Animation(2, 4)]
    return anm.AnmFile([b], [], [])


def states(f, aid, t):
    return {n: (m, s, p) for n, m, s, p in M.mount_states(f, aid, t)}


def test_mount_world_position_through_group_and_stub():
    f = make_bank()
    m, shown, param = states(f, 1, 0)[11]
    assert (m[0, 2], m[1, 2]) == (15.0, 17.0)         # group (10, 20) + mount (5, -3)
    assert shown and param == 21
    m2, _, _ = states(f, 2, 0)[11]
    assert (m2[0, 2], m2[1, 2]) == (115.0, 17.0)      # the stub moves the shown animation 100 px right


def test_midpoint_of_an_interpolated_key_and_shown_state():
    f = make_bank()
    f.blocks[0].keys[2].flags = 0x101                 # show + interpolate towards the key at 10
    m, shown, _ = states(f, 1, 5)[11]
    assert m[0, 2] == pytest.approx(10 + 10)          # halfway between x=5 and x=15 inside the group at x=10
    assert shown
    f.blocks[0].keys[3].flags = 0x200                 # hide from the second key
    assert not states(f, 1, 10)[11][1]


def test_sample_times_add_midpoints():
    assert M.sample_times([0, 10], [4]) == [0, 2.0, 4, 7.0, 10]


def test_equal_banks_are_equal_and_gate_passes():
    src, pack = make_bank(), make_bank()
    rows = M.audit_views(src, pack, lambda aid: aid)
    assert set(rows) == {1, 2}
    assert M.gate(rows) == (True, 'every compared mount equals the source')
    assert all(r['bad'] == 0 for row in rows.values() for r in row['nodes'].values())


@pytest.mark.parametrize('pack_kwargs, field', [
    (dict(mount_x=6), 'pos'),                          # 1 px
    (dict(mount_rot2=32), 'rot'),                      # 2 degrees at the second key
    (dict(param=11), 'param'),
    (dict(flags0=0x200), 'shown'),
])
def test_each_kind_of_difference_fails_the_gate(pack_kwargs, field):
    rows = M.audit_views(make_bank(), make_bank(**pack_kwargs), lambda aid: aid)
    ok, why = M.gate(rows)
    assert not ok, why
    assert rows[1]['nodes'][11]['bad'] >= 1
    assert rows[1]['nodes'][11][field]


def test_tolerance_is_half_a_pixel_and_a_degree():
    import numpy as np
    s = (11, np.eye(3), True, 1)
    shifted = np.eye(3)
    shifted[0, 2] = 0.4
    assert M.compare_state(s, (11, shifted, True, 1))['equal']
    shifted[0, 2] = 0.6
    assert not M.compare_state(s, (11, shifted, True, 1))['equal']
    a = np.radians(0.9)
    turned = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    assert M.compare_state(s, (11, turned, True, 1))['equal']
    a = np.radians(1.2)
    turned = np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])
    assert not M.compare_state(s, (11, turned, True, 1))['equal']
    mirrored = np.diag([-1.0, 1.0, 1.0])
    assert M.compare_state(s, (11, mirrored, True, 1))['flip']


def test_two_hidden_mounts_are_equal_whatever_their_place():
    import numpy as np
    moved = np.eye(3)
    moved[0, 2] = 50
    assert M.compare_state((11, np.eye(3), False, 1), (11, moved, False, 9))['equal']
    assert not M.compare_state((11, np.eye(3), True, 1), None)['equal']        # the pack lacks a shown mount
    assert M.compare_state((11, np.eye(3), False, 1), None)['equal']


def test_negative_control_nudged_track_fails():
    """the gate must fail on a pack copy with one mount track moved by 1 px, and pass on the untouched one"""
    src, pack = make_bank(), make_bank()
    assert M.gate(M.audit_views(src, pack, lambda a: a))[0]
    nudged = M.nudge(pack, 1, 11, dx=1)
    assert nudged is not pack and pack.blocks[0].transforms[1].x == 5            # the original is untouched
    ok, why = M.gate(M.audit_views(src, nudged, lambda a: a))
    assert not ok and '1/11' in why
    rows = M.audit_views(src, nudged, lambda a: a)
    assert rows[1]['nodes'][11]['pos'] == pytest.approx(1.0)


def test_missing_source_motion_is_reported_and_fails():
    src = make_bank()
    pack = copy.deepcopy(src)
    pack.blocks[0].animations = [a for a in pack.blocks[0].animations if a.id != 1]   # the pack lacks motion 1
    rows = M.audit_views(src, pack, lambda a: a)
    assert 'missing:1' in rows
    assert not M.gate(rows)[0]
    assert 'missing:1' not in M.audit_views(src, pack, lambda a: a, report_missing=False)


def test_mount_id_sets_agree():
    assert M.MOUNT_IDS == dd2source.MOUNT_NODE_IDS


def test_drop_unresolved_attachments_keeps_weapon_show_keys():
    """MOUNTAUDIT1: the 0x100 key of a mount node names a weapon MODEL motion (21 here, not a motion of this bank)"""
    bank = make_bank(param=211)
    plain = make_bank(mount_id=0, param=211)                                    # same keys on an ordinary node
    assert dd2source.drop_unresolved_attachments(bank) == 0
    assert bank.blocks[0].keys[2].flags == 0x100
    assert dd2source.drop_unresolved_attachments(bank, keep_mounts=False) == 1   # the old behaviour
    assert bank.blocks[0].keys[2].flags == 0
    assert dd2source.drop_unresolved_attachments(plain) == 1                    # another node still cleared
    assert plain.blocks[0].keys[2].flags == 0


def test_importer_option_is_recorded_and_defaults_on():
    from d5lib import importcore
    assert 'dd2_source_mounts' in importcore.RECORDED_OPTIONS['dd2']
    assert '--no-dd2-source-mounts' in (KIT / 'tools' / 'import_game.py').read_text()


def test_source_param_past_the_table_is_not_compared():
    """D4 / DD2 shared block 14087 node 116: the source key's param index is one past the end of the table; the merged pack
    reads another value there.  The source has no param to compare, so it is not a difference; a pack that loses a real
    param is."""
    import numpy as np
    one = (11, np.eye(3), True, None)
    assert M.compare_state(one, (11, np.eye(3), True, 11))['equal']
    assert not M.compare_state((11, np.eye(3), True, 11), (11, np.eye(3), True, None))['equal']
