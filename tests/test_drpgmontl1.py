"""DRPGMONTL1: monster walk / attack / cast / hurt play the source clips' own drawings and ticks
(monstermap.apply_monster_timeline), not bounded by the template's cell count.

Offline, no game data: shipped timeline + role files are checked for shape, the timeline apply on a synthetic monster
block (node ids all 0, body = the node drawing positive cells), and the option plumbing."""
import inspect
import json
from pathlib import Path

from d5lib import anm, importcore, monstermap

KIT = Path(__file__).resolve().parents[1]
TL = KIT / "d5lib" / "data" / "monster_timeline_src"
ROLES = KIT / "d5lib" / "data" / "monster_roles_src"


def test_shipped_timelines_cover_the_monster_roles():
    files = sorted(TL.glob("*.json"))
    assert len(files) >= 47
    for p in files:
        clips = json.loads(p.read_text())["clips"]
        for view in ("front", "back"):
            for c in ("walk", "attack", "magic_start", "magic_end", "damage"):
                if f"{view}_{c}" in clips:                    # a look can lack a clip in its source prefab
                    seq = clips[f"{view}_{c}"]["seq"]
                    assert all(len(e) == 4 for e in seq), (p.name, f"{view}_{c}")
                    assert clips[f"{view}_{c}"]["stop"] > 0
    t = json.loads((TL / "20011.json").read_text())["clips"]
    assert t["front_attack"]["stop"] == 2.5 and len(t["front_attack"]["seq"]) == 24
    assert t["front_walk"]["loop"] is True


def test_role_files_carry_the_full_attack_and_cast_sequence():
    # DRPGMONTL1: attack = every distinct drawing of the attack clip in order (walk-in and squat included), cast =
    # magic_start then magic_end, so the role list is not shorter than the clip's drawing set.
    r = json.loads((ROLES / "20011.json").read_text())
    t = json.loads((TL / "20011.json").read_text())["clips"]
    distinct, names = [], set()
    for e in t["front_attack"]["seq"]:                    # distinct sprite names in order -> their atlas pieces
        if e[1] == "front" and e[3] not in names:
            names.add(e[3])
            distinct.append(e[2])
    assert r["front"]["attack"] == distinct
    # 20077's attack starts with its walk-in: the role names those drawings too (old file had only the 5 exclusive ones)
    r77 = json.loads((ROLES / "20077.json").read_text())
    assert 18014 in r77["front"]["attack"] and len(r77["front"]["attack"]) >= 10
    assert 11064 in r77["front"]["jump"]                          # magic01: magic_start's own first cast pose, kept


def _block(aid, end, body_cells, body_times):
    """a monster-shaped block: control node 0 > container 1 > body 2 > effect 3 (node ids all 0, as the templates)"""
    b = anm.AnmBlock(1)
    b.pivots.append(anm.Pivot(0, 0))
    for i in range(4):
        b.transforms.append(anm.Transform(i, -76, 0, 0, 100, 100, 0))
    b.cells.extend(anm.Cell(0, 0, 0, 0, 0, 0, 8, 8, 0) for _ in range(6))
    K = lambda t, f, c, x: anm.Key(t, f, c, x, 0, 0)                 # noqa: E731
    b.keys += [K(0, 1, 0, 0), K(end - 10, 4, 0, 0), K(end, 5, 0, 0)]                       # control 0..2
    b.keys += [K(t, 0, c, i) for i, (t, c) in enumerate(zip(body_times, body_cells))]      # body 3..3+n
    eff = 3 + len(body_cells)
    b.keys += [K(0, 0x100, 0, 0), K(end, 0x100, 0, 0)]                                     # effect
    b.nodes += [anm.Node(0, 0, 0, 0, 0, 0, 0, 3, -1, -1), anm.Node(0, 0, 0, 0, 0, 0, -1, 0, 2, -1),
                anm.Node(0, 0, 0, 0, 0, 0, 3, len(body_cells), -1, 3), anm.Node(0, 0x100, 0, 0, 0, 0, eff, 2, -1, -1)]
    b.animations.append(anm.Animation(aid, 0))
    matches = {c: dict(frame=c - 1) for c in set(body_cells)}
    cell_gp = {c: (0, 0) for c in set(body_cells)}
    gp_new = {c - 1: (4, 8) for c in set(body_cells)}
    frames = [dict(rgba=None) for _ in set(body_cells)]
    cache = {}

    def new_frame(nkey, mirror, k):
        if nkey not in cache:
            cache[nkey] = len(gp_new)
            gp_new[cache[nkey]] = (4, 8)
        return cache[nkey]
    pl = {c: dict(mirror=0, k=0, region=["front", "loose", c]) for c in set(body_cells)}
    new = {("front", "loose", n): dict() for n in (100, 101, 102)}
    return b, dict(matches=matches, new_frame=new_frame, new=new, gp_new=gp_new, cell_gp=cell_gp, pl=pl)


def test_attack_plays_every_source_drawing_at_its_tick_and_the_clip_length():
    b, kw = _block(2071, 20, [-1, -2, -3, -1], [0, 5, 10, 20])
    tl = {"clips": {"front_attack": {"stop": 1.0, "loop": False,
                                     "seq": [[0, "front", 100, "a"], [30, "front", 101, "b"], [60, "front", 100, "a"]]}}}
    rep = monstermap.apply_monster_timeline(b, tl, log=None, **kw)
    assert rep[2071]["ticks"] == 60 and rep[2071]["template_ticks"] == 20
    body = b.node_keys(b.nodes[2])
    assert [k.time for k in body] == [0, 30, 60]
    assert body[0].cell == body[2].cell != body[1].cell          # the repeated drawing shares one cell
    assert body[0].cell >= 100000 and body[0].cell in kw["matches"]
    ctl = b.node_keys(b.nodes[0])
    assert (ctl[-1].flags & 0xFF) == 5 and ctl[-1].time == 60
    effect = b.node_keys(b.nodes[3])
    assert effect[-1].time == 60                                  # retimed with the clip


def test_hurt_still_becomes_a_one_key_motion_at_the_damage_clip_length():
    b, kw = _block(1061, 0, [-4], [0])                             # D5 monster hurt: one still key, length 0
    tl = {"clips": {"front_damage": {"stop": 0.8833, "loop": False, "seq": [[0, "front", 102, "damage"]]}}}
    rep = monstermap.apply_monster_timeline(b, tl, log=None, **kw)
    assert rep[1061]["ticks"] == 53 and rep[1061]["template_ticks"] == 0
    assert [k.time for k in b.node_keys(b.nodes[2])] == [0]
    assert anm.animation_info(b, b.animations[0])["length"] == 53


def test_an_untied_drawing_holds_the_previous_one():
    b, kw = _block(2071, 20, [-1, -2, -3, -1], [0, 5, 10, 20])
    tl = {"clips": {"front_attack": {"stop": 1.0, "loop": False,
                                     "seq": [[0, "front", 100, "a"], [20, None, None, "x"], [40, "front", 101, "b"]]}}}
    rep = monstermap.apply_monster_timeline(b, tl, log=None, **kw)
    assert rep[2071]["held"] == 1 and [k.time for k in b.node_keys(b.nodes[2])] == [0, 40]


def test_cast_plays_magic_start_then_magic_end_back_to_back():
    b, kw = _block(1091, 20, [-1, -2, -3, -1], [0, 5, 10, 20])
    tl = {"clips": {"front_magic_start": {"stop": 1.0, "loop": False, "seq": [[0, "front", 100, "a"]]},
                    "front_magic_end": {"stop": 0.5, "loop": False, "seq": [[0, "front", 101, "b"]]}}}
    rep = monstermap.apply_monster_timeline(b, tl, log=None, **kw)
    assert rep[1091]["ticks"] == 90                              # 60 + 30 ticks, end back to back
    assert [k.time for k in b.node_keys(b.nodes[2])] == [0, 60]


def test_build_defaults_to_no_timeline_and_the_option_is_recorded_only_when_on():
    assert inspect.signature(monstermap.build).parameters["timeline"].default is None
    assert "drpg_monster_timeline" in importcore.RECORDED_OPTIONS["drpg"]
    src = (KIT / "d5lib/importers/_drpg_build.py").read_text()
    assert "options.get('drpg_monster_timeline')" in src and "monstermap.load_monster_timeline(uid)" in src
    assert "--drpg-monster-timeline" in (KIT / "tools/import_game.py").read_text()
