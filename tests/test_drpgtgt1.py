"""DRPGTGT1: real target copies on the screen layer (cmd_6410 / 6460 / 6660 / 65a0 / 6482 / 6500 / 6510 /
6492 / 6488 / 6420) and screen-layer depth order.

These exercise the offline preview only: StageSim state and glrender's screen path.  The command meanings come from
disgaea5.exe: script_cmd_unit_spawn 0x140169b10 (6410), unit_copy_appearance 0x14014a220, unit_copy_facing_scale
0x14014cca0, script_cmd_unit_draw_mode_set 0x14016b170 (6460), script_cmd_object_transform_apply 0x140171220 (6660:
x/10+640, y/10+360, z=50-o/10), script_cmd_unit_motion_set 0x14016cf40 (6500 exact animation),
script_cmd_unit_turn_set 0x14016d090 -> unit_set_pose 0x14014a000 (6510 motion page by facing),
script_cmd_unit_scale_set 0x14016e840 (65a0 sx/sy; sz used only by a type-2 model),
script_cmd_unit_depth_set 0x14016c120 (6492 value/20), script_cmd_unit_color_alpha_set 0x14016b8f0 (6482),
script_cmd_unit_visible_set 0x14016be00 (6488), script_cmd_unit_destroy 0x14016a9b0 (6420),
ui_sprite_draw 0x14014ad70 (screen branch), anm_owner_update_transform 0x1402f3f20 (screen mode),
anm_owner_render_special_mode 0x1402f1a90, draw_layer6_build_sort_keys 0x14030b000.
"""
import numpy as np
from types import SimpleNamespace

from d5lib import choreo, script, stage
from d5gui.skilledit import glrender


def _sim(code, **setup):
    ev = {1: script.Event(1, [script.Ins(c, list(a)) for c, a in code] + [script.Ins(0x0108)])}
    return stage.StageSim(choreo.simulate(ev, 1), stage.Setup(**setup))


def test_6410_target_copy_on_screen_state():
    ss = _sim([
        (0x65a0, [3600, 0, 150, 50, 100]),          # the real target's scale (copied by unit_copy_facing_scale)
        (0x6410, [1010, 3600]),
        (0x6460, [1010, 1]),
        (0x6660, [1010, 2656, -528, 150, 0]),       # x/10, y/10, o=150 -> screen z 50 - 15 = 35
        (0x65a0, [1010, 0, 120, 80, 300]),          # 2D sprite uses sx, sy; sz ignored by unit_apply_scale
        (0x6482, [1010, 60, 0]),
        (0x6500, [1010, -1067]),
        (0x6492, [1010, 310]),
    ], target_sprite=14930, target_palette=2)
    st = ss.at(0)
    ac = st.actors[1010]
    assert ac.exists and ac.screen and ac.copy == 3600
    assert ac.sprite == 14930 and ac.palette == 2
    assert np.allclose(ac.spos.get(), [265.6, -52.8])
    assert abs(float(ac.sz.get()[0]) - 35.0) < 1e-9
    assert np.allclose(ac.scale.get(), [1.2, 0.8, 3.0])
    assert abs(float(ac.tint.get()[3]) - 0.6) < 1e-9
    assert ac.anim == -1067 and ac.depth == 15.5
    # scale was copied from the target before the helper's own 65a0
    ss2 = _sim([(0x65a0, [3600, 0, 150, 50, 100]), (0x6410, [1010, 3600])], target_sprite=14930)
    assert np.allclose(ss2.at(0).actors[1010].scale.get(), [1.5, 0.5, 1.0])


def test_6410_area_target_look_and_fallback():
    # 3001 is placed when targets has 2 entries; a per-target sprite table overrides target_sprite for it
    ss = _sim([(0x6410, [1011, 3001])], target_sprite=14930, target_sprites=[14930, 2010],
              targets=[(120.0, 0.0, 0.0), (240.0, 0.0, 0.0)])
    assert ss.at(0).actors[3001].sprite == 2010
    assert ss.at(0).actors[1011].sprite == 2010
    # a copy of an area target not placed on the preview stage still gets the configured look
    ss2 = _sim([(0x6410, [1012, 3002]), (0x6410, [1013, 3001])], target_sprite=14930)
    st = ss2.at(0)
    assert st.actors[1012].sprite == 14930 and st.actors[1013].sprite == 14930


def test_6510_motion_picks_front_or_back_page():
    ss = _sim([(0x6410, [1010, 3600]), (0x6510, [1010, 106, 0])], target_sprite=14930)
    ac = ss.at(0).actors[1010]
    assert ac.anim is None and ac.motion == 106 and ac.motion_set
    # 6500 replaces it with an exact animation id
    ss2 = _sim([(0x6410, [1010, 3600]), (0x6510, [1010, 106, 0]), (0x6500, [1010, 1])], target_sprite=14930)
    ac2 = ss2.at(0).actors[1010]
    assert ac2.anim == 1 and not ac2.motion_set


class _Item:
    def __init__(self, quad=None):
        self.cell = SimpleNamespace(w=2, h=2, x=0, y=0, unk2=0)
        self.quad = quad or [[-1, -1], [1, -1], [1, 1], [-1, 1]]
        self.color = (128, 128, 128, 255)


class _Assets:
    """records which animation the screen path asks a sprite bank for"""
    def __init__(self):
        self.calls = []
        self.items = []

    def anim_for(self, num, motion, back=False):
        aid = int(motion) * 10 + (7 if back else 1)
        self.calls.append(("anim_for", num, motion, back, aid))
        return aid

    def own_anim(self, look, aid):
        return aid

    def sprite_items(self, look, aid, t, **kw):
        self.calls.append(("items", look, aid))
        return [(None, self.items[len(self.calls) % len(self.items)])] if self.items else []


class _Atlas:
    def white_rect(self):
        return 0, (0.0, 0.0, 0.0, 0.0)

    def add(self, key, rgba):
        return 0, (0.0, 0.0, 1.0, 1.0)

    def __init__(self):
        self.sizes = {"k": (2, 2)}


class _Batch:
    def __init__(self):
        self.records = []

    def add(self, key, blend, page, v, **kw):
        self.records.append((key, v))


def _renderer(assets):
    r = object.__new__(glrender.GLRenderer)
    r.assets = assets
    r.atlas = _Atlas()
    r._cell_texture = lambda f, it, pal: ("k", np.zeros((2, 2, 4), np.uint8))
    r._verts = lambda p, uv, rect, col: p
    return r


CAM = (np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.0, 1.0]))


def _draw_screen(ac, assets):
    r = _renderer(assets)
    r._screen_cam = CAM
    batch = _Batch()
    r._screen_actor(batch, None, 1010, ac)
    return batch.records


def test_screen_target_copy_draws_its_bank_with_6510_motion_and_mirror():
    ss = _sim([(0x6410, [1010, 3600]), (0x6460, [1010, 1]), (0x6660, [1010, 0, 0, 0, 0]),
               (0x65a0, [1010, 0, 100, 100, 100]), (0x6482, [1010, 100, 0]),
               (0x6510, [1010, 106, 0])], target_sprite=14930)
    st = ss.at(0)
    ac = st.actors[1010]
    ac.dir = np.array([0.0, 1.0])                 # facing the camera (front page)
    assets = _Assets()
    assets.items = [_Item()]
    recs = _draw_screen(ac, assets)
    assert recs and ("items", 14930, 1061) in assets.calls
    assert ("items", 14930, 8000) not in assets.calls
    # 6500 exact animation id (negative = mirrored) bypasses the motion page
    assets2 = _Assets()
    assets2.items = [_Item([[0, -1], [10, -1], [10, 1], [0, 1]])]
    ac.anim, ac.motion_set = -1067, False
    recs2 = _draw_screen(ac, assets2)
    assert ("items", 14930, 1067) in assets2.calls
    # mirroring negates x around the actor's screen position (cx=0 here: the quad lies on the other side)
    assert float(recs2[0][1][:, 0].max()) <= 1e-6
    assert float(recs2[0][1][:, 0].min()) < -0.001


def _screen_copy(angle=0.0, anim=1, scale=None, pivot=None, quad=None):
    """a target copy at screen (100, 50) on look 14930, ready for _draw_screen"""
    ss = _sim([(0x6410, [1010, 3600]), (0x6460, [1010, 1]),
               (0x6660, [1010, 1000, 500, 0, 0]), (0x65a0, [1010, 0, 100, 100, 100]),
               (0x6500, [1010, anim])], target_sprite=14930)
    ac = ss.at(0).actors[1010]
    ac.angle = angle
    if scale is not None:
        ac.scale = stage.Lerp([scale[0], scale[1], 1.0])
    if pivot is not None:
        ac.pivot = pivot
    assets = _Assets()
    assets.items = [_Item(quad or [[-5, -10], [5, -10], [5, 10], [-5, 10]])]
    recs = _draw_screen(ac, assets)
    v = recs[0][1]
    return v[:, 0] * glrender.SCREEN_HALF[0], -v[:, 1] * glrender.SCREEN_HALF[1]   # 720p screen pixels


def test_screen_rotation_90_swaps_bbox_around_anchor():
    x0, y0 = _screen_copy(angle=0.0)
    x9, y9 = _screen_copy(angle=90.0)
    k = 2.0 / 3.0                                # look 14930: 10000+ range, anm_owner_render_special_mode 0.67
    # upright: 10 px wide x 20 px tall; turned 90 clockwise: 20 wide x 10 tall, same anchor (100, 50)
    assert abs((x0.min() + x0.max()) / 2 - 100.0) < 1e-6 and abs((y0.min() + y0.max()) / 2 - 50.0) < 1e-6
    assert abs((x0.max() - x0.min()) - 10.0 * k) < 1e-6 and abs((y0.max() - y0.min()) - 20.0 * k) < 1e-6
    assert abs((x9.max() - x9.min()) - 20.0 * k) < 1e-6 and abs((y9.max() - y9.min()) - 10.0 * k) < 1e-6
    assert abs((x9.min() + x9.max()) / 2 - 100.0) < 1e-6 and abs((y9.min() + y9.max()) / 2 - 50.0) < 1e-6
    # positive angle is clockwise in y-down sprite pixels: a point to the right (+x) of the anchor moves down (+y)
    xr, yr = _screen_copy(angle=90.0, quad=[[10, 0], [11, 0], [11, 1], [10, 1]])
    assert abs((xr.min() + xr.max()) / 2 - 100.0) < 2.0   # ~ -y small: stays near the anchor column
    assert yr.min() > 50.0 + 6.0                  # 10 px right -> 10 * k below the anchor


def test_screen_rotation_composes_with_mirror_and_sx_sy():
    # mirror (negative 6500 anim) is part of the scale: sx = -|sx| is applied BEFORE the turn (special_mode matrix
    # diag(sx, sy) * R), so a point at +x starts left and +90 turns it up (y-down negative), not down
    xm, ym = _screen_copy(angle=90.0, anim=-1, quad=[[10, 0], [11, 0], [11, 1], [10, 1]])
    assert ym.max() < 50.0 - 6.0
    assert abs((xm.min() + xm.max()) / 2 - 100.0) < 2.0
    # non-uniform 65a0 scale (sx 200%, sy 100%, look k = 2/3): (10, 0) scales to (40/3, 0), then +90 turns it
    # down by 40/3 px; rotating first and scaling after would give only 20/3 px
    xn, yn = _screen_copy(angle=90.0, scale=(2.0, 1.0), quad=[[10, 0], [11, 0], [11, 1], [10, 1]])
    assert abs(yn.min() - (50.0 + 40.0 / 3.0)) < 1e-4
    # pivot 0 0 turns about the actor's screen anchor; a nonzero pivot y (operand 333 -> stored 999) moves the centre
    xp, yp = _screen_copy(angle=180.0, pivot=(0.0, 999.0), quad=[[0, 0], [0, 0], [0, 0], [0, 0]])
    assert abs(yp.min() - (50.0 + 2.0 * (-999.0 * 0.0625 * 2.0 / 3.0))) < 1e-4


def test_6488_and_6420_hide_and_destroy_target_copy():
    ss = _sim([(0x6410, [1010, 3600]), (0x6460, [1010, 1]),
               (0x6488, [1010, 0]), (0x6488, [1010, 1]), (0x6420, [1010])], target_sprite=14930)
    st = ss.at(0)
    ac = st.actors[1010]
    assert ac.exists is False and ac.destroyed is True


def _screen_state_at_depth(depth, anim=1, sprite=14930):
    ss = _sim([(0x6402, [1001, 2010]), (0x6460, [1001, 1]), (0x6500, [1001, anim]),
               (0x6492, [1001, depth]), (0x6410, [1010, 3600]), (0x6460, [1010, 1]),
               (0x6500, [1010, anim]), (0x6492, [1010, depth])], target_sprite=sprite)
    st = ss.at(0)
    return st.actors[1001]


def test_6492_orders_screen_actors_and_6660_operand4_is_depth():
    # the target copy at depth 310 sits between bank actors at 300 and 320 (smaller game view depth = nearer)
    ss = _sim([
        (0x6402, [1001, 2010]), (0x6402, [1002, 2010]), (0x6410, [1010, 3600]),
        (0x6460, [1001, 1]), (0x6460, [1002, 1]), (0x6460, [1010, 1]),
        (0x6660, [1001, 0, 0, 0, 0]), (0x6660, [1002, 0, 0, 0, 0]), (0x6660, [1010, 0, 0, 0, 0]),
        (0x6492, [1001, 320]), (0x6492, [1002, 300]), (0x6492, [1010, 310]),
        (0x6500, [1001, 1]), (0x6500, [1002, 1]), (0x6500, [1010, 1]),
    ], target_sprite=14930)
    st = ss.at(0)
    keys = {1001: glrender.screen_actor_key(st.actors[1001]),
            1002: glrender.screen_actor_key(st.actors[1002]),
            1010: glrender.screen_actor_key(st.actors[1010])}
    assert keys[1002] < keys[1010] < keys[1001]          # 300 farther, 310, 320 nearer (drawn later)
    # rendering in actor order 1001 (320), 1010 (310), 1002 (300) sorts back to front on the depth key
    order = sorted([1001, 1010, 1002], key=lambda a: keys[a])
    assert order == [1002, 1010, 1001]
    # 6660 operand 4 o: larger o -> smaller z (50 - o/10) -> nearer; negative o -> deeper
    ss2 = _sim([(0x6410, [1010, 3600]), (0x6460, [1010, 1]), (0x6492, [1010, 0]),
                (0x6660, [1010, 0, 0, 500, 0])], target_sprite=14930)
    ac = ss2.at(0).actors[1010]
    assert abs(float(ac.sz.get()[0]) - 0.0) < 1e-9     # 50 - 500/10
    ss3 = _sim([(0x6410, [1010, 3600]), (0x6460, [1010, 1]), (0x6492, [1010, 0]),
                (0x6660, [1010, 0, 0, 500, 20])], target_sprite=14930)
    ac3 = ss3.at(0).actors[1010]                         # tweened over 20 frames: tick f0 has moved 1/20 (47.5)
    assert abs(float(ac3.sz.get()[0]) - 47.5) < 1e-9
    for _ in range(19):
        ac3.sz.tick()
    assert abs(float(ac3.sz.get()[0]) - 0.0) < 1e-9


def test_no_cutin_bars_for_drpgtarget_look():
    # a 10000+ DRPG battle look (14930) on the screen layer is not a 6411 portrait cut-in: no bars / 40% dim
    r = object.__new__(glrender.GLRenderer)
    r.atlas, r.show_grid, r.map, r.show_area, r.show_shadows = _Atlas(), False, None, False, False
    r.hidden_slots, r.particles = set(), None
    r._screen_actor = lambda batch, st, a, ac: 1.0
    r._actor = lambda *a, **k: None
    screen = SimpleNamespace(back=stage.Lerp([[0, 0, 0]] * 4), map_color=stage.Lerp([1.0, 1.0, 1.0, 0.0]),
                             fade=stage.Lerp([0.0]))
    view = SimpleNamespace(right=np.array([1.0, 0, 0]), up=np.array([0, 1.0, 0]), fwd=np.array([0, 0, 1.0]))
    ac = SimpleNamespace(screen=True, sprite=14930, portrait=False)
    st = SimpleNamespace(screen=screen, actors={1010: ac}, slots={})
    _, scr = r.build(st, view, 640, 360)
    assert not [k for _, k, *_ in scr.items if k >= 5e8]
    ac.portrait = True
    _, scr = r.build(st, view, 640, 360)
    assert sorted(k for _, k, *_ in scr.items if k >= 5e8) == [5e8, 5e8 + 1, 5e8 + 1]
