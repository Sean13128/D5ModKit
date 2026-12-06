"""DRPGHUM1: humanoid walk / cast / weapon attacks play the source clips' own drawings and ticks (drpgmap.apply_timeline).

Offline, no game data: shipped timeline files are checked for shape, apply_timeline on a synthetic template block."""
import json
from pathlib import Path

from d5lib import anm, drpgmap, importcore

KIT = Path(__file__).resolve().parents[1]
SRC = KIT / "d5lib" / "data" / "humanoid_timeline_src"


def test_every_shipped_timeline_has_every_clip_with_the_source_stop_time():
    files = sorted(SRC.glob("*.json"))
    assert len(files) >= 188
    for p in files:
        clips = json.loads(p.read_text())["clips"]
        for view in ("front", "back"):
            for c in ("walk", "magic_start", "magic_end", "fist_atk", "sword_atk", "spear_atk", "arrow_atk", "gun_atk", "ax_atk", "jump"):
                assert f"{view}_{c}" in clips, (p.name, view, c)
        assert clips["front_sword_atk"]["stop"] == 1.7667 and clips["front_sword_atk"]["seq"][0][:3] == [0.0, "front", "stand"]
        assert clips["front_walk"]["loop"] is True


def _template():
    """control node 0, game root 1 > body node (id 1) with stand / sword0 / sword2 / stand, a weapon node; events at 8 and 20, end 46"""
    b = anm.AnmBlock(1)
    b.pivots.append(anm.Pivot(0, 0))
    for i in range(4):
        b.transforms.append(anm.Transform(i, -76, 0, 0, 100, 100, 0))
    b.cells.extend(anm.Cell(0, 0, 0, 0, 0, 0, 8, 8, 0) for _ in range(5))
    K = lambda t, f, c, x: anm.Key(t, f, c, x, 0, 0)    # noqa: E731
    b.keys += [K(8, 4, 0, 0), K(20, 4, 0, 0), K(46, 5, 0, 0)]                         # control 0..2
    b.keys += [K(0, 0, 1, 0), K(2, 0, 3, 1), K(20, 0, 4, 2), K(40, 0, 2, 3), K(46, 0, 1, 0)]   # body 3..7
    b.keys += [K(2, 0x100, 0, 3), K(40, 0x200, 0, 3)]                                 # weapon 8..9
    b.nodes += [anm.Node(0, 0, 0, 0, 0, 0, 0, 3, -1, -1), anm.Node(0, 0, 0, 0, 0, 0, -1, 0, 2, -1),
                anm.Node(1, 0x100, 0, 0, 0, 0, 3, 5, -1, 3), anm.Node(11, 0x100, 0, 0, 0, 0, 8, 2, -1, -1)]
    b.animations.append(anm.Animation(2011, 0))
    cmap = {c: dict(region=["front", "slot", k], mirror=0, k=0, ox=0, oy=0, rect=[8, 8], part=1.0)
            for c, k in ((1, 0), (2, 44), (3, 22), (4, 24))}      # stand, squat, attack_sword 0, attack_sword 2
    return b, cmap


def test_sword_attack_plays_source_drawings_at_source_ticks():
    b, cmap = _template()
    tl = json.loads((SRC / "339.json").read_text())
    rep = drpgmap.apply_timeline(b, tl, cmap)
    assert rep[2011]["ticks"] == 106 and rep[2011]["template_ticks"] == 46
    a = b.animations[0]
    ctl = b.node_keys(b.nodes[a.root])
    assert [k.flags for k in ctl][-1] & 0xFF == 5 and ctl[-1].time == 106
    body = b.node_keys(b.nodes[2])
    # the source's order: stand 0, squat 5, (dash 10: no template cell here), squat 30, stand 35, sword0 40, (sword1 50: none), sword2 55,
    # squat 75, (walk 80: none), squat 100, stand 105
    assert [(k.time, k.cell) for k in body] == [(0, 1), (5, 2), (30, 2), (35, 1), (40, 3), (55, 4), (75, 2), (100, 2), (105, 1)]
    assert body[-1].time == 105
    # events move to the tick the source first shows the drawing the template held at the event (sword0 at 40, sword2 at 55)
    assert [k.time for k in ctl if k.flags & 0xFF == 4] == [40, 55]
    # the weapon node follows the same time map (spawn at the first event's warp, not scaled by 106/46)
    weapon = b.node_keys(b.nodes[3])
    assert weapon[-1].time > weapon[0].time >= 0


def test_old_timing_is_46_ticks_without_the_option():
    b, _ = _template()
    info = anm.animation_info(b, b.animations[0])
    assert info["length"] == 46


def test_option_is_recorded_only_when_on():
    assert "drpg_humanoid_timeline" in importcore.RECORDED_OPTIONS["drpg"]


def test_offsets_shift_only_the_named_key_with_a_new_transform():
    b, cmap = _template()
    tl = json.loads((SRC / "339.json").read_text())
    n0 = len(b.transforms)
    drpgmap.apply_timeline(b, tl, cmap, offsets={2011: {40: [3, -4]}})
    body = b.node_keys(b.nodes[2])
    k40 = next(k for k in body if k.time == 40)
    k55 = next(k for k in body if k.time == 55)
    assert len(b.transforms) == n0 + 1 and k40.xform == n0
    assert (b.transforms[k40.xform].x, b.transforms[k40.xform].y) == (b.transforms[1].x + 3, b.transforms[1].y - 4)
    assert k55.xform == 2


def test_shipped_offsets_are_relative_to_the_stand_and_cover_every_motion():
    offs = drpgmap.load_offsets()
    assert set(offs) >= set(drpgmap.TIMELINE_CLIPS)
    assert offs[2011][10] != [0, 0]                    # the dash: the template's lunge offset is not the source's
