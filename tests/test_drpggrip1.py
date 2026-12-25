"""DRPGGRIP1: weapon-attack weapons mounted on the source holder (d5lib/drpggrips.py, tools/drpg_grip_audit.py).

Offline, no game data: a synthetic template block, the model boxes stubbed."""
import math

import numpy as np
import pytest

from d5lib import anm, drpggrips, grips, importcore

import importlib.util
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("drpg_grip_audit", KIT / "tools" / "drpg_grip_audit.py")
audit_tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit_tool)


@pytest.fixture(autouse=True)
def _boxes(monkeypatch):
    # sword model: anim 11 upright (y -129..43), anim 1 the same picture 40 px lower
    boxes = {(11, 11): (-10, -129, 10, 43), (11, 1): (-10, -89, 10, 83)}
    monkeypatch.setattr(drpggrips, "model_box", lambda fs, nid, prm: boxes[(nid, prm)])


def _block():
    """control node, game root > body node (id 1) moved by its key, a sword node 11 under it shown 2..40 with params 11 then 1"""
    b = anm.AnmBlock(1)
    b.pivots.append(anm.Pivot(0, 0))
    b.transforms += [anm.Transform(0, 0, 0, 0, 100, 100, 0), anm.Transform(10, -70, 0, 0, 100, 100, 0),
                     anm.Transform(3, -20, 0, 0, 100, 100, 30)]
    b.params += [11, 1]
    K = anm.Key
    b.keys += [K(46, 5, 0, 0, 0, 0)]                                                   # control 0
    b.keys += [K(0, 0, 1, 1, 0, 0)]                                                    # body 1
    b.keys += [K(2, 0x100, 0, 2, 0, 0), K(20, 0x100, 0, 2, 0, 1), K(40, 0x200, 0, 2, 0, 1)]   # sword 2..4
    b.nodes += [anm.Node(0, 0, 0, 0, 0, 0, 0, 1, -1, 1), anm.Node(0, 0, 0, 0, 0, 0, -1, 0, 2, -1),
                anm.Node(1, 0x100, 0, 0, 0, 0, 1, 1, 3, -1), anm.Node(11, 0x100, 0, 0, 0, 0, 2, 3, -1, -1)]
    b.animations.append(anm.Animation(2011, 0))
    return b


def _rot(deg, x, y, flip=False):
    r = math.radians(deg)
    M = np.array([[math.cos(r), -math.sin(r), x], [math.sin(r), math.cos(r), y], [0, 0, 1.0]])
    return M @ np.diag([-1.0, 1, 1]) if flip else M


def _row(t, M, shown=1, lerp=0, gun="f"):
    return [t, M[0, 0], M[1, 0], M[0, 1], M[1, 1], M[0, 2], M[1, 2], shown, lerp, gun]


def _data():
    """source: hidden 0..4, shown 5..39 turning from 0 to 90 degrees (linear 5 -> 25, held after), hidden from 40"""
    return {"motions": {"2011": {"clip": "front_sword_atk", "end": 46, "keys": [
        _row(0, _rot(0, 0, -60), shown=0), _row(5, _rot(0, 12, -60), lerp=1), _row(25, _rot(90, 30, -50)),
        _row(40, _rot(90, 30, -50), shown=0)]}}}


def test_world_at_interpolates_only_toward_a_lerp_row():
    rows = _data()["motions"]["2011"]["keys"]
    M, shown, gun = drpggrips.world_at(rows, 15)
    assert shown and np.allclose(M[:2, 2], [21, -55])
    M, shown, _ = drpggrips.world_at(rows, 30)
    assert shown and np.allclose(M[:2, 2], [30, -50])
    assert not drpggrips.world_at(rows, 2)[1] and not drpggrips.world_at(rows, 44)[1]


def test_param_offset_takes_the_tip_aligned_shift():
    assert np.allclose(drpggrips.param_offset(None, 11, 1), [0, 40])
    assert np.allclose(drpggrips.param_offset(None, 11, 11), [0, 0])


def test_mount_from_picture_puts_the_hand_point_on_the_origin_blade_up():
    P = np.array([[1.0, 0, 100], [0, -1.0, 50], [0, 0, 1]])        # picture frame in D5 (y flipped), origin at (100, 50)
    M = drpggrips.mount_from_picture(P, (0, -85), 12)             # spear: no along-axis adjustment
    assert np.allclose(M[:2, 2], [100, 135])                        # the hand: 85 px below the picture's centre in D5
    assert np.allclose(M[:2, :2] @ [0, -1], [0, -1])                # model -y (blade up) is D5 up


def test_apply_puts_the_weapon_on_the_source_mount_and_the_audit_passes():
    b = _block()
    rep = drpggrips.apply(b, _data(), None)
    assert rep[2011]["keys"] >= 3 and rep[2011]["shown_ticks"] == 35
    res = audit_tool.audit(type("F", (), {"blocks": [b]})(), _data(), None)
    assert audit_tool.gate(res) == [], res
    r = res[2011]
    assert r["ticks"] == 35 and r["vis_mismatch"] == 0 and r["pos_max"] <= 1.0 and r["ang_max"] <= 1.0
    # the template's param change at 20 (11 -> 1) stays a show key, its picture shift is taken out
    keys = b.node_keys(b.nodes[3])
    k20 = [k for k in keys if k.time == 20]
    assert k20 and k20[0].flags & grips.SHOW and b.params[k20[0].param] == 1
    # the weapon appears at 5 and goes at 40
    assert [k.time for k in keys if k.flags & grips.HIDE] == [0, 40] or [k.time for k in keys if k.flags & grips.HIDE] == [40]


def test_negative_control_a_nudged_hand_point_fails_the_gate():
    b = _block()
    drpggrips.apply(b, _data(), None)
    bad = _data()
    for r in bad["motions"]["2011"]["keys"]:
        r[5] += 4.0                                                 # the hand point moved 4 px
    res = audit_tool.audit(type("F", (), {"blocks": [b]})(), bad, None)
    fails = audit_tool.gate(res)
    assert any("position" in f for f in fails), res


def test_template_mount_fails_the_gate():
    b = _block()                                                    # not rewritten: the template's D5 hand
    fails = audit_tool.gate(audit_tool.audit(type("F", (), {"blocks": [b]})(), _data(), None))
    assert fails


def test_mirrored_source_gives_a_mirrored_key():
    d = _data()
    d["motions"]["2011"]["keys"] = [_row(0, _rot(10, 5, -60, flip=True)), _row(46, _rot(10, 5, -60, flip=True))]
    b = _block()
    drpggrips.apply(b, d, None)
    res = audit_tool.audit(type("F", (), {"blocks": [b]})(), d, None)
    assert audit_tool.gate(res) == [], res
    assert any(b.transforms[k.xform].sx < 0 or b.transforms[k.xform].sy < 0 for k in b.node_keys(b.nodes[3]))


def test_option_is_recorded_only_when_on():
    assert "drpg_source_grips" in importcore.RECORDED_OPTIONS["drpg"]


def test_a_late_cell_less_parent_group_is_opened_from_the_source_first_tick():
    b = _block()
    b.keys[1] = anm.Key(6, 0, 0, 1, 0, 0)                          # the body group (no cell) starts at 6
    d = _data()
    d["motions"]["2011"]["keys"][0][7] = 1                          # the source shows the weapon from 0
    rep = drpggrips.apply(b, d, None)
    assert rep[2011]["opened_parents"] == [2]
    res = audit_tool.audit(type("F", (), {"blocks": [b]})(), d, None)
    assert res[2011]["vis_mismatch"] == 0 and audit_tool.gate(res) == [], res


def test_a_partial_model_picture_is_replaced_by_the_whole_one_with_the_same_record(monkeypatch):
    boxes = {(12, 21): (-10, -159, 10, 50), (12, 47): (-5, -40, 5, 10)}
    monkeypatch.setattr(drpggrips, "model_box", lambda fs, nid, prm: boxes[(nid, prm)])
    b = anm.AnmBlock(1)
    b.params += [47, 3, 9, 21, 0, 0]
    assert drpggrips.model_param(None, 12, 47) == 21 and drpggrips.model_param(None, 12, 21) == 21
    i = drpggrips._param_index(b, 21, 0)
    assert b.params[i:i + 3] == [21, 3, 9] and i == 6          # appended: no record [21, 3, 9] yet
    assert drpggrips._param_index(b, 21, 0) == i                 # found the second time
    assert drpggrips.model_param(None, 14, 11, "b") == drpggrips.CANON["14b"]
