"""TECDRPG4: option source_true carries the source's body movement BETWEEN its sprite switches (Sean 2026-12-18 on Dark Eclair:
hurt "no movement in stage vs sources", fist "missing hop in stage"): timeline motions get a body key at each measured tick
between the source keys and the rest of the drawing rides along; the hurt plays its measured place tick by tick.

Offline, no game data: the synthetic template of tests/test_drpghum1.py and the shipped look-339 timeline file."""
import importlib.util
import json

import pytest
from pathlib import Path

from d5lib import anm, drpgmap
from test_drpghum1 import _template

KIT = Path(__file__).resolve().parents[1]
SRC = KIT / "d5lib" / "data" / "humanoid_timeline_src"


@pytest.fixture(autouse=True)
def _no_new_slot_cells(monkeypatch):
    """TECDRPG5: with source_true a source drawing the template has no cell for gets a new cell (drpgmap._slot_cell); the synthetic
    template here lacks dash / sword1 / walk on purpose, so these tests keep the earlier rule (the previous drawing stays)"""
    monkeypatch.setattr(drpgmap, "_slot_cell", lambda *a, **k: None)


def _table(offsets):
    tl = json.loads((SRC / "339.json").read_text())
    tl["offsets"] = offsets
    return tl


def _at(b, ni, t):
    cur = None
    for k in sorted(b.node_keys(b.nodes[ni]), key=lambda k: k.time):
        if k.time <= t:
            cur = k
    return cur


# sword0 is drawn from source key 40 to 55 (look 339 front_sword_atk); the source lifts the body 6 px at 45-47 and 3 px at 48-51 (50 is a source key with no template cell: sword0 stays)
OFFS = {"2011": {"40": [2, 0], "45": [2, -6], "48": [2, -3], "52": [2, 0]}}


def test_between_key_ticks_get_body_keys_with_the_drawing_in_force():
    b, cmap = _template()
    rep = drpgmap.apply_timeline(b, _table(OFFS), cmap, source_true=True)
    assert rep[2011]["mode"] == "source keys + per-tick place"
    body = {k.time: k for k in b.node_keys(b.nodes[2])}
    assert {45, 48, 52} <= set(body) and all(body[t].cell == 3 for t in (40, 45, 48, 52))
    y40 = b.transforms[body[40].xform].y
    assert [b.transforms[body[t].xform].y - y40 for t in (45, 48, 52)] == [-6, -3, 0]
    assert b.transforms[body[45].xform].x == b.transforms[body[40].xform].x      # x held from the key: 2 -> 2
    assert body[55].cell == 4 and b.transforms[body[55].xform].y == b.transforms[2].y   # next source key: no entry = no shift


def test_the_weapon_rides_the_movement_since_the_key():
    b, cmap = _template()
    drpgmap.apply_timeline(b, _table(OFFS), cmap, source_true=True)
    w40, w45, w48 = (_at(b, 3, t) for t in (40, 45, 48))
    assert w45.time == 45 and w45.flags == 0                  # inserted key: the 0x100 binding is not repeated
    assert b.transforms[w45.xform].y - b.transforms[w40.xform].y == -6
    assert b.transforms[w48.xform].y - b.transforms[w40.xform].y == -3
    assert b.transforms[w45.xform].x == b.transforms[w40.xform].x  # the key's own offset (2, 0) is not added to the weapon


def test_without_between_key_entries_nothing_changes():
    b1, c1 = _template()
    b2, c2 = _template()
    keys_only = {"2011": {"40": [2, 0]}}
    r1 = drpgmap.apply_timeline(b1, _table(keys_only), c1, source_true=True)
    r2 = drpgmap.apply_timeline(b2, _table(keys_only), c2, source_true=False)
    assert "mode" not in r1[2011] and "mode" not in r2[2011]
    assert [(k.time, k.cell, k.xform) for k in b1.node_keys(b1.nodes[2])] == \
           [(k.time, k.cell, k.xform) for k in b2.node_keys(b2.nodes[2])]


def test_per_tick_needs_the_option():
    b, cmap = _template()
    rep = drpgmap.apply_timeline(b, _table(OFFS), cmap)
    assert "mode" not in rep[2011]
    assert 45 not in {k.time for k in b.node_keys(b.nodes[2])}


def _hurt():
    """a D5 hurt 1061: end key at 0 (a held still), body + a bound weapon node"""
    b, cmap = _template()
    b.animations[0] = anm.Animation(1061, 0)
    ctl = b.nodes[0]
    ctl.first_key, ctl.num_keys = len(b.keys), 1
    b.keys.append(anm.Key(0, 5, 0, 0, 0, 0))
    body = b.nodes[2]
    body.first_key, body.num_keys = len(b.keys), 1
    b.keys.append(anm.Key(0, 0, 1, 0, 0, 0))
    w = b.nodes[3]
    w.first_key, w.num_keys = len(b.keys), 1
    b.keys.append(anm.Key(0, 0x100, 0, 3, 0, 0))
    return b, cmap


def test_hurt_shakes_tick_by_tick_and_ends_at_the_source_stop():
    b, cmap = _hurt()
    shake = {"1061": {"0": [0, -1], "2": [-3, 2], "4": [0, -1], "6": [2, -3], "8": [0, -1], "54": [0, -1]}}
    rep = drpgmap.apply_timeline(b, _table(shake), cmap, source_true=True)
    assert rep[1061]["mode"] == "still, source place per tick" and rep[1061]["ticks"] == 54 and rep[1061]["template_ticks"] == 0
    ctl = b.node_keys(b.nodes[0])
    assert ctl[-1].time == 54 and ctl[-1].flags & 0xFF == 5
    for ni, x0, y0 in ((2, 0, -76), (3, 3, -76)):
        got = [(k.time, b.transforms[k.xform].x - x0, b.transforms[k.xform].y - y0) for k in b.node_keys(b.nodes[ni])]
        assert got == [(0, 0, -1), (2, -3, 2), (4, 0, -1), (6, 2, -3), (8, 0, -1)]
    assert b.node_keys(b.nodes[3])[0].flags == 0x100 and all(k.flags == 0 for k in b.node_keys(b.nodes[3])[1:])


def test_hurt_with_one_shift_stays_a_held_still():
    b, cmap = _hurt()
    rep = drpgmap.apply_timeline(b, _table({"1061": {"0": [0, -1]}}), cmap, source_true=True)
    assert rep[1061]["mode"] == "still placed"
    assert b.node_keys(b.nodes[0])[-1].time == 0


def test_offsets_tool_hold_rule():
    spec = importlib.util.spec_from_file_location("drpg_humanoid_offsets", KIT / "tools" / "drpg_humanoid_offsets.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    d = {40: [2, 0], 45: [2, -6]}
    assert mod._held(d, 44, {0, 40, 55}) == [2, 0]
    assert mod._held(d, 47, {0, 40, 55}) == [2, -6]
    assert mod._held(d, 56, {0, 40, 55}) == [0, 0]          # a source key with no entry: no shift
