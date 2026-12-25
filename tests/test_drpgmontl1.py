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
                    assert all(len(e) == 4 or (len(e) == 5 and e[4] and all(isinstance(x, int) for x in e[4])) for e in seq), (p.name, f"{view}_{c}")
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


def test_timeline_draws_the_clip_drawing_upright_not_turned_like_the_replaced_cell():
    """RPGORIENT1: a region the build drew turned 90 degrees (a lying template pose, k 3) is not reused for the clip: the
    clip's drawing is its own upright frame (k 0), whatever the old key's twin placement was."""
    b, kw = _block(1091, 20, [-1, -2, -3, -1], [0, 5, 10, 20])
    kw["pl"] = {c: dict(mirror=0, k=3, region=["front", "loose", c]) for c in (-1, -2, -3)}   # the old cells are turned
    asked = []

    def new_frame(nkey, mirror, k):
        asked.append((nkey, mirror, k))
        fi = 200 + len(asked)
        kw["gp_new"][fi] = (4, 8)
        return fi
    kw["new_frame"] = new_frame
    turned = ("front", "loose", 100)
    kw["gp_new"][90] = kw["gp_new"][91] = (4, 8)
    tl = {"clips": {"front_magic_start": {"stop": 1.0, "loop": False,
                                          "seq": [[0, "front", 101, "a"], [20, "front", 100, "b"]]},
                    "front_magic_end": {"stop": 0.5, "loop": False, "seq": [[0, "front", 101, "a"]]}}}
    # the build already drew region 100 turned (frame 90, k 3): the clip must not reuse it
    monstermap.apply_monster_timeline(b, tl, log=None, frame_src={90: (turned, 0, 3, (0, 0))}, **kw)
    assert asked and all(k == 0 for _n, _m, k in asked)
    assert (turned, 0, 0) in asked
    # an upright frame the build already drew IS reused (no second copy of the picture)
    asked.clear()
    b2, kw2 = _block(1091, 20, [-1, -2, -3, -1], [0, 5, 10, 20])
    kw2["pl"] = kw["pl"]
    kw2["new_frame"] = new_frame
    kw2["gp_new"] = kw["gp_new"]
    monstermap.apply_monster_timeline(b2, tl, log=None, frame_src={91: (turned, 0, 0, (0, 0))}, **kw2)
    assert (turned, 0, 0) not in asked


def _pieces_kw(b_end=20):
    import numpy as np
    b, kw = _block(1091, b_end, [-1, -2, -3, -1], [0, 5, 10, 20])
    rect = lambda x, y, w, h: dict(img=np.full((h, w, 4), 255, np.uint8), org=(x, y), size=(w, h))     # noqa: E731
    pool = {("front", "loose", 100): rect(10, 10, 20, 30), ("front", "loose", 101): rect(40, 30, 8, 8),
            ("front", "loose", 102): rect(10, 10, 4, 4)}
    kw["new"].update(pool)
    made = {}
    frames = [dict(rgba=np.zeros((1, 1, 4), np.uint8)) for _ in range(400)]

    def new_frame(nkey, mirror, k):
        fk = (nkey, mirror, k)
        if fk not in made:
            made[fk] = 300 + len(made)
            img = np.ascontiguousarray(monstermap.drpgmap._untransform(kw["new"][nkey]["img"], mirror, k))
            frames[made[fk]] = dict(rgba=img)
            kw["gp_new"][made[fk]] = (img.shape[1] / 2, img.shape[0])
            fs[made[fk]] = (nkey, mirror, k, (0, 0))
        return made[fk]
    fs = {}
    kw.update(new_frame=new_frame, frame_src=fs, frames=frames)
    return b, kw, made, pool


def test_timeline_joins_the_detached_pieces_of_a_source_sprite_and_stands_on_the_main_piece():
    """RPGPIECES1: an entry with other piece numbers draws one joined drawing (all pieces at their atlas offsets); its
    ground point is the main piece's, not the lowest speck's."""
    b, kw, made, pool = _pieces_kw()
    tl = {"clips": {"front_magic_start": {"stop": 1.0, "loop": False,
                                          "seq": [[0, "front", 101, "a"], [20, "front", 100, "b", [101]]]},
                    "front_magic_end": {"stop": 0.5, "loop": False, "seq": [[0, "front", 100, "b"]]}}}
    monstermap.apply_monster_timeline(b, tl, log=None, specks=pool, **kw)
    comp = [k for k in kw["new"] if k[2] >= 9000000]
    assert len(comp) == 1
    c = kw["new"][comp[0]]
    assert c["org"] == (10, 10) and c["size"] == (38, 30) and c["img"].shape[:2] == (30, 38)
    assert (c["img"][..., 3] > 0).sum() == 20 * 30 + 8 * 8                       # both pieces, at their atlas offsets
    fi = made[(comp[0], 0, 0)]
    # the speck ends at row 28 and the main piece at row 30: ground y is the main piece's bottom either way; the joined
    # drawing's x is the main piece's centre (10), not the whole drawing's (19)
    assert kw["gp_new"][fi][1] == 30.0 and abs(kw["gp_new"][fi][0] - 9.5) < 0.1
    assert (("front", "loose", 100), 0, 0) in made                                # the plain frame stays for the clip's other keys


def test_joined_drawings_fall_back_to_the_main_piece_when_the_pages_are_over(monkeypatch):
    b, kw, made, pool = _pieces_kw()
    tl = {"clips": {"front_magic_start": {"stop": 1.0, "loop": False,
                                          "seq": [[0, "front", 101, "a"], [20, "front", 100, "b", [101]]]},
                    "front_magic_end": {"stop": 0.5, "loop": False, "seq": [[0, "front", 100, "b"]]}}}
    from d5lib import ownanim
    # the bank holds one page unless a joined drawing (38 px wide) is among the frames
    monkeypatch.setattr(ownanim, "_pack", lambda sizes, corner=None: (None, 2 if any(w == 38 for w, _h in sizes) else 1))
    monkeypatch.setattr(ownanim, "_pack_spread", lambda sizes, n, corner=None, exact=False: (None, 2 if any(w == 38 for w, _h in sizes) else 1))
    monstermap.apply_monster_timeline(b, tl, log=None, specks=pool, page_budget=1, **kw)
    drawn = {m["frame"] for m in kw["matches"].values()}
    assert not any(nk[0][2] >= 9000000 and fi in drawn for nk, fi in made.items())


def _cast_and_attack_kw():
    """_pieces_kw plus a second motion (attack 2071) on the same block; the cast's new drawings are 100/101 (20 and 8 px
    wide), the attack's 102/103 (4 and 6 px wide)"""
    import numpy as np
    b, kw, made, pool = _pieces_kw()
    K = lambda t, f, c, x: anm.Key(t, f, c, x, 0, 0)                 # noqa: E731
    k0, n0 = len(b.keys), len(b.nodes)
    b.keys += [K(0, 1, 0, 0), K(10, 4, 0, 0), K(20, 5, 0, 0)]
    b.keys += [K(t, 0, c, i) for i, (t, c) in enumerate(zip([0, 5, 10, 20], [-1, -2, -3, -1]))]
    b.keys += [K(0, 0x100, 0, 0), K(20, 0x100, 0, 0)]
    b.nodes += [anm.Node(0, 0, 0, 0, 0, 0, k0, 3, -1, -1), anm.Node(0, 0, 0, 0, 0, 0, -1, 0, n0 + 2, -1),
                anm.Node(0, 0, 0, 0, 0, 0, k0 + 3, 4, -1, n0 + 3), anm.Node(0, 0x100, 0, 0, 0, 0, k0 + 7, 2, -1, -1)]
    b.animations.append(anm.Animation(2071, n0))
    rect = lambda x, y, w, h: dict(img=np.full((h, w, 4), 255, np.uint8), org=(x, y), size=(w, h))     # noqa: E731
    kw["new"].update({("front", "loose", 102): rect(10, 10, 4, 4), ("front", "loose", 103): rect(10, 10, 6, 6)})
    tl = {"clips": {"front_magic_start": {"stop": 1.0, "loop": False, "seq": [[0, "front", 100, "a"], [20, "front", 101, "b"]]},
                    "front_magic_end": {"stop": 0.5, "loop": False, "seq": [[0, "front", 100, "a"]]},
                    "front_attack": {"stop": 1.0, "loop": False, "seq": [[0, "front", 102, "a"], [30, "front", 103, "b"]]}}}
    return b, kw, made, tl


def test_page_budget_keeps_the_cast_drawings_and_holds_the_attack_back(monkeypatch):
    """RPGCAST1: the new drawings of both motions together are over the page count, one motion's alone are not: the cast
    (first in priority) is drawn, the attack stays on its own drawings (the old all-or-nothing held both back)."""
    b, kw, made, tl = _cast_and_attack_kw()
    from d5lib import ownanim

    def pages(sizes):
        widths = {w for w, _h in sizes}
        return 2 if (8 in widths and 6 in widths) else 1               # cast's 8 px drawing + attack's 6 px drawing = a second page
    monkeypatch.setattr(ownanim, "_pack", lambda sizes, corner=None: (None, pages(sizes)))
    monkeypatch.setattr(ownanim, "_pack_spread", lambda sizes, n, corner=None, exact=False: (None, pages(sizes)))
    rep = monstermap.apply_monster_timeline(b, tl, log=None, page_budget=1, **kw)
    drawn = {m["frame"] for m in kw["matches"].values()}
    cast = {fi for (nk, _m, _k), fi in made.items() if nk[2] in (100, 101)}
    attack = {fi for (nk, _m, _k), fi in made.items() if nk[2] in (102, 103)}
    assert cast and cast <= drawn
    assert attack and not attack & drawn
    assert rep[1091]["dropped_drawings"] == len(attack)              # the report counts the held drawings


def test_join_pieces_off_draws_the_main_piece_only():
    b, kw, made, pool = _pieces_kw()
    tl = {"clips": {"front_magic_start": {"stop": 1.0, "loop": False,
                                          "seq": [[0, "front", 101, "a"], [20, "front", 100, "b", [101]]]},
                    "front_magic_end": {"stop": 0.5, "loop": False, "seq": [[0, "front", 100, "b"]]}}}
    monstermap.apply_monster_timeline(b, tl, log=None, specks=pool, join_pieces=False, **kw)
    assert not [k for k in kw["new"] if k[2] >= 9000000]
    assert "join_pieces=not options.get('drpg_no_pieces')" in (KIT / "d5lib/importers/_drpg_build.py").read_text()


def test_extra_layer_sequences_follow_the_clips_back_to_back_and_hide_where_a_clip_lacks_the_layer():
    """RPGBOARD1: a layer (name sign) of magic_start continues through magic_end; a clip without it hides it."""
    a = {"stop": 0.5, "layers": [dict(path="f_board", above=True, seq=[[0, "front", 7, -3, -9, 0.0], [5, "front", 7, -3, -12, 10.0, 4.0, 5.0]])]}
    b = {"stop": 0.1, "layers": []}
    c = {"stop": 0.1}
    (lay,) = monstermap.extra_sequences([a, b])
    assert lay["path"] == "f_board" and lay["above"] is True
    assert lay["seq"] == [(0, "front", 7, -3, -9, 0.0, None), (5, "front", 7, -3, -12, 10.0, (4.0, 5.0)), (30, None, None, 0, 0, 0.0, None)]
    assert monstermap.extra_sequences([c, c]) == []                       # no layer anywhere: nothing (the other 46 looks)


def test_name_sign_is_a_sibling_node_above_or_below_the_body_and_follows_its_drawing():
    """RPGBOARD1: the board's node is a child of the body's parent (head = on top, tail = behind), its keys sit at the
    layer's ticks and the body's key ticks, standing at the offset from the body drawing; no layer = no new node."""
    import numpy as np
    b, kw, made, pool = _pieces_kw()
    kw["new"][("front", "loose", 200)] = dict(img=np.full((6, 10, 4), 255, np.uint8), org=(30, 0), size=(10, 6))
    clip = {"stop": 1.0, "loop": False, "seq": [[0, "front", 100, "a"], [30, "front", 101, "b"]],
            "layers": [dict(path="f_board", above=True, seq=[[0, "front", 200, 2, -20, 0.0], [45, "front", 200, 2, -25, 20.0, 5.0, 3.0]]),
                       dict(path="b_board", above=False, seq=[[0, "front", 200, 4, -22, 0.0]])]}
    end = {"stop": 0.5, "loop": False, "seq": [[0, "front", 100, "b"]]}
    n0 = len(b.nodes)
    rep = monstermap.apply_monster_timeline(b, {"clips": {"front_magic_start": clip, "front_magic_end": end}}, log=None, **kw)
    assert len(b.nodes) == n0 + 2 and set(rep[1091]["layers"]) == {"f_board", "b_board"}
    top, back = rep[1091]["layers"]["f_board"]["node"], rep[1091]["layers"]["b_board"]["node"]
    assert b.nodes[1].child == top and b.nodes[top].next == 2             # above: head of the container's children
    last = 2
    while b.nodes[last].next >= 0:
        last = b.nodes[last].next
    assert last == back                                                    # behind: the tail
    keys = b.node_keys(b.nodes[top])
    assert [k.time for k in keys] == [0, 30, 45, 60] and all(k.cell for k in keys[:3]) and keys[3].cell == 0   # magic_end has no sign
    body = {k.time: k for k in b.node_keys(b.nodes[2])}
    c0, cb = kw["matches"][keys[0].cell], kw["matches"][body[0].cell]
    f0 = kw["frames"][c0["frame"]]["rgba"]
    assert f0.shape[:2] == (6, 10)                                         # the board's own drawing
    # the table's offset (2, -20) is the board piece's top-left from the body piece's: both frames start at their piece's corner
    assert c0["dx"] - cb["dx"] == 2 and c0["dy"] - cb["dy"] == -20
    assert kw["matches"][keys[2].cell]["frame"] != c0["frame"]             # the rotated board is its own drawing
    assert any(9500000 <= k[2] < 9600000 for k in kw["new"])
    # a clip without layers adds nothing
    b2, kw2, _m, _p = _pieces_kw()
    monstermap.apply_monster_timeline(b2, {"clips": {"front_magic_start": {k: v for k, v in clip.items() if k != "layers"}, "front_magic_end": end}}, log=None, **kw2)
    assert len(b2.nodes) == 4


def test_only_hado_ships_extra_layers_and_their_offsets_are_whole_pixels():
    """RPGBOARD1: 20078 carries the name sign (f_board / b_board, own-atlas piece 6052); every other shipped timeline has none."""
    with_layers = {}
    for p in sorted(TL.glob("*.json")):
        for name, c in json.loads(p.read_text())["clips"].items():
            for lay in c.get("layers") or ():
                with_layers.setdefault(p.stem, set()).add(lay["path"])
                for e in lay["seq"]:
                    assert e[1] is None or (isinstance(e[3], int) and isinstance(e[4], int) and e[2] == 6052), (p.name, name, e)
    assert with_layers == {"20078": {"f_board", "b_board"}}
