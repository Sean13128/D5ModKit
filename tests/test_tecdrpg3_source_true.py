"""TECDRPG3: option source_true (Dark Eclair, Sean 2026-12-18 "keep her true to source"): the jump on the source arc without
D5's hop, still poses and the idle placed per look, resampled cells where the source draws a sprite at another size.

Offline, no game data: synthetic blocks (tests/test_drpghum1.py, tests/test_rpgidle.py) and the shipped look-339 timeline file."""
import copy
import importlib.util
import json

import pytest
import tempfile
from pathlib import Path

from d5lib import anm, drpgmap, rpgidle
from test_drpghum1 import _template

KIT = Path(__file__).resolve().parents[1]
SRC = KIT / "d5lib" / "data" / "humanoid_timeline_src"


@pytest.fixture(autouse=True)
def _no_new_slot_cells(monkeypatch):
    """TECDRPG5: with source_true a source drawing the template has no cell for gets a new cell (drpgmap._slot_cell); the synthetic
    template here lacks dash / sword1 / walk on purpose, so these tests keep the earlier rule (the previous drawing stays)"""
    monkeypatch.setattr(drpgmap, "_slot_cell", lambda *a, **k: None)


def _table(offsets=None):
    tl = json.loads((SRC / "339.json").read_text())
    tl["offsets"] = {} if offsets is None else offsets
    return tl


def _jump():
    """a D5-like jump 1051 (31 ticks, end key only): body stand 0 / squat 2 / jump 6..24 rising 26 px and back / squat 27 /
    stand 31; a weapon group node (id 0, cell 0) carrying the same hop; source front_jump of look 339"""
    b = anm.AnmBlock(1)
    b.pivots.append(anm.Pivot(0, 0))
    xs = [(0, -76), (0, -74), (8, -86), (8, -100), (8, -112), (8, -100), (8, -86), (0, -74), (0, -76),
          (-30, -149), (-30, -163), (-30, -175), (-30, -163), (-30, -149)]
    for x, y in xs:
        b.transforms.append(anm.Transform(x, y, 0, 0, 100, 100, 0))
    b.cells.extend(anm.Cell(0, 0, 0, 0, 0, 0, 8, 8, 0) for _ in range(4))
    K = lambda t, f, c, x: anm.Key(t, f, c, x, 0, 0)    # noqa: E731
    b.keys += [K(31, 5, 0, 0)]                                                                     # control 0
    body = [(0, 1, 0), (2, 2, 1), (6, 3, 2), (12, 3, 3), (15, 3, 4), (18, 3, 5), (24, 3, 6), (27, 2, 7), (31, 1, 8)]
    b.keys += [K(t, 0, c, x) for t, c, x in body]                                                  # body 1..9
    group = [(6, 9), (12, 10), (15, 11), (18, 12), (24, 13)]
    b.keys += [K(t, 0, 0, x) for t, x in group]                                                    # group 10..14
    b.nodes += [anm.Node(0, 0, 0, 0, 0, 0, 0, 1, -1, -1), anm.Node(0, 0, 0, 0, 0, 0, -1, 0, 2, -1),
                anm.Node(1, 0x100, 0, 0, 0, 0, 1, 9, -1, 3), anm.Node(0, 0, 0, 0, 0, 0, 10, 5, -1, -1)]
    b.animations.append(anm.Animation(1051, 0))
    tl = _table()
    jump = tl["clips"]["front_jump"]
    cmap = {}
    for c, name in ((1, "stand"), (2, "squat"), (3, "two_arm_up_jump")):
        sl = next(s for s in jump["seq"] if s[2] == name)
        k = next(i for i, x in enumerate(drpgmap.drpg.load_slots()["front"]) if (x["name"], x["pos"]) == (name, sl[3]))
        cmap[c] = dict(region=["front", "slot", k], mirror=0, k=0, ox=0, oy=0, rect=[8, 8], part=1.0)
    return b, cmap, tl


def _at(b, ni, t):
    cur = None
    for k in b.node_keys(b.nodes[ni]):
        if k.time <= t:
            cur = k
    return cur


def test_without_the_option_the_jump_is_stretched_as_before():
    b, cmap, tl = _jump()
    rep = drpgmap.apply_timeline(b, tl, cmap)
    assert rep[1051]["keys"] == "stretched"
    assert "mode" not in rep[1051]


def test_jump_follows_the_source_drawings_and_ticks():
    b, cmap, tl = _jump()
    rep = drpgmap.apply_timeline(b, tl, cmap, source_true=True)
    assert rep[1051]["mode"] == "source arc" and rep[1051]["ticks"] == 41
    body = b.node_keys(b.nodes[2])
    # the source: stand 0, squat 5, jump 15, stand 40 (look 339 front_jump)
    assert [(k.time, k.cell) for k in body] == [(0, 1), (5, 2), (15, 3), (40, 1)]
    ctl = b.node_keys(b.nodes[0])
    assert ctl[-1].time == 41 and ctl[-1].flags & 0xFF == 5          # the only control key: the end, at the source's stop


def test_hop_leaves_the_group_and_the_arc_moves_it():
    b, cmap, tl = _jump()
    arc = {str(t): [0, -t if t < 20 else t - 40] for t in range(41)}  # a made-up arc: up 20 px at t20 and back
    arc["40"] = [0, 0]
    drpgmap.apply_timeline(b, tl, cmap, offsets={1051: {int(k): v for k, v in arc.items()}}, source_true=True)
    body, group = 2, 3
    for t in (15, 18, 20, 25, 30, 39):
        bk, gk = _at(b, body, t), _at(b, group, t)
        assert bk.time == t                                            # a body key every tick the arc moves
        rel = b.transforms[gk.xform].y - b.transforms[bk.xform].y
        assert rel == -149 - (-86)                                     # the weapon rides with the body: no hop left
    assert b.transforms[_at(b, body, 20).xform].y == -86 - 20


def test_still_motion_moves_once_per_topmost_keyed_node():
    b, cmap = _template()
    b.animations[0] = anm.Animation(7, 0)
    x0 = [b.transforms[k.xform].x for k in b.node_keys(b.nodes[2])]
    rep = drpgmap.apply_timeline(b, _table({"7": {"0": [3, 1]}}), cmap, source_true=True)
    assert rep[7] == dict(mode="still placed", shift=[3, 1], nodes=2)       # body and its sibling weapon node
    assert [b.transforms[k.xform].x for k in b.node_keys(b.nodes[2])] == [x + 3 for x in x0]
    wx = b.node_keys(b.nodes[3])[0].xform
    assert (b.transforms[wx].x, b.transforms[wx].y) == (b.transforms[3].x + 3, b.transforms[3].y + 1)


def test_still_shift_needs_the_option():
    b, cmap = _template()
    b.animations[0] = anm.Animation(7, 0)
    rep = drpgmap.apply_timeline(b, _table({"7": {"0": [3, 1]}}), cmap)
    assert 7 not in rep


def test_scaled_key_gets_a_new_cell_with_its_scale():
    b, cmap = _template()
    n = len(b.cells)
    drpgmap.apply_timeline(b, _table({"2011": {"40": [0, 2, [1.0, 0.96]]}}), cmap, source_true=True)
    k40 = next(k for k in b.node_keys(b.nodes[2]) if k.time == 40)
    assert k40.cell == n and len(b.cells) == n + 1
    assert cmap[n]["draw_scale"] == [1.0, 0.96] and cmap[n]["region"] == cmap[3]["region"]
    assert b.transforms[k40.xform].y == b.transforms[2].y + 2


def test_segment_anchors_line_up_the_drawing_changes():
    b, cmap, tl = _jump()
    seq, _end = drpgmap.timeline_sequence([tl["clips"]["front_jump"]])
    old = sorted(b.node_keys(b.nodes[2]), key=lambda k: k.time)
    assert drpgmap._segment_anchors(old, seq, cmap) == [(0, 0), (2, 5), (6, 15), (27, 40), (31, 40)]


def test_rpgidle_shift_moves_the_planted_foot():
    from test_rpgidle import fixture
    with tempfile.TemporaryDirectory() as tmp:
        sprite, unit = fixture(Path(tmp))
        plain, a0 = rpgidle.repair_sprite(copy.deepcopy(sprite), unit)
        moved, a1 = rpgidle.repair_sprite(copy.deepcopy(sprite), unit, shift={"front": (3, -2)})
        f0, f1 = a0[0]["fixed_foot_root"], a1[0]["fixed_foot_root"]
        assert (f1[0] - f0[0], f1[1] - f0[1]) == (3, -2) and a1[0]["shift"] == [3, -2]
        assert a1[1]["fixed_foot_root"] == a0[1]["fixed_foot_root"]


def test_offsets_tool_lists_the_new_motions_only_with_the_option():
    spec = importlib.util.spec_from_file_location("drpg_humanoid_offsets", KIT / "tools" / "drpg_humanoid_offsets.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    tl = _table()
    unit = {"clips": {f"{v}_{c}": {"stop": 0.85, "timelines": [[(0.0, "a"), (0.1667, "b")]]}
                      for v in ("front", "back") for c in ("sword_atk", "damage", "wait")}}
    plain = {m for m, *_ in mod.measured_motions(tl, unit, False)}
    full = {(m, mode) for m, mode, *_ in mod.measured_motions(tl, unit, True)}
    assert plain == set(drpgmap.TIMELINE_CLIPS)
    assert {(1051, "arc"), (1057, "arc"), (7, "still"), (1067, "still"), (6001, "idle")} <= full
    idle = next(x for x in mod.measured_motions(tl, unit, True) if x[0] == 6001)
    assert idle[4] == [0, 10] and idle[5] == 51
