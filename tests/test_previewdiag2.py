"""PREVIEWDIAG2: screen-layer units (6660 / 6664) and the 6c00 attach offset, from the decomp and a game recording.

- 6660 / 6664 x, y are tenths of a 720p pixel from the screen centre: D5 script_cmd_object_transform_apply 0x140171220
  and 0x140171430 compute x / 10 + 640, y / 10 + 360 (1280 - x when the context's byte 11 is set); an actor id above
  10000 moves relative to where it is; 6660's 5th value is the frames of the move.  The kit read 1080p: Flonnezilla's
  screen giant (`6660 1008, 9000, 3000, 0, 20`) stayed on screen where the game's left it.  Scene sprites are drawn 1:1
  in 720p pixels (Sexy Beam's curtain frame, 1286 x 724 sprite pixels, fills the screen); portrait cut-ins (picture
  files 10000+) keep 2/3.
- 6c00 a, b, x, y, z: script_cmd_node_attach 0x140185120 stores x / 10, y / 10, z / 10 MAP units, i.e. the operands are
  script units; the kit divided by 10 again (Flonnezilla's jets sat on one spot)."""
from types import SimpleNamespace

import numpy as np

from d5lib import stage
from d5gui.skilledit import glrender


def _screen_x(sprite, spos, quad_half=1.0, scale=1.0):
    """clip-space x range the kit draws a screen actor's one-cell sprite at"""
    cell = SimpleNamespace(w=2, h=2, x=0, y=0, unk2=0)
    q = [[-quad_half, -quad_half], [quad_half, -quad_half], [quad_half, quad_half], [-quad_half, quad_half]]
    it = SimpleNamespace(cell=cell, quad=q, color=(128, 128, 128, 255))
    got = []
    me = SimpleNamespace(
        assets=SimpleNamespace(sprite_items=lambda num, aid, t: [(None, it)]),
        _cell_texture=lambda f, it, pal: ("k", np.zeros((2, 2, 4), np.uint8)),
        atlas=SimpleNamespace(add=lambda key, rgba: (0, (0.0, 0.0, 1.0, 1.0)), sizes={"k": (2, 2)}),
        _verts=lambda p, uv, rect, col: p)
    batch = SimpleNamespace(add=lambda key, blend, page, v: got.append(v))
    ac = SimpleNamespace(sprite=sprite, exists=True, anim=31, mtime=0.0, palette=0,
                         tint=stage.Lerp([1.0, 1.0, 1.0, 1.0]), fade=stage.Lerp([1.0]),
                         scale=stage.Lerp([scale, scale, scale]), spos=stage.Lerp(list(spos)))
    glrender.GLRenderer._screen_actor(me, batch, None, 1008, ac)
    xs = got[0][:, 0]
    return float(xs.min()), float(xs.max())


def test_screen_place_is_720p():
    # 6660 1008, 9000, ...: x / 10 + 640 = 1540 of a 1280 screen -> clip x 1.406, off screen (was 0.9375, on it)
    lo, hi = _screen_x(9105, (900.0, 0.0))
    assert lo > 1.0
    # a scene sprite 640 pixels wide at 100 % spans the whole width
    lo, hi = _screen_x(9252, (0.0, 0.0), quad_half=640.0)
    assert abs(lo + 1.0) < 1e-6 and abs(hi - 1.0) < 1e-6


def test_portrait_cutin_keeps_two_thirds():
    lo, hi = _screen_x(10040, (0.0, 0.0), quad_half=540.0)    # a 1080-pixel portrait: 360 720p pixels each side
    assert abs(hi - 360.0 / 640.0) < 1e-6
    assert glrender.portrait_scale(9105) == 1.0 and abs(glrender.portrait_scale(10040) - 2 / 3) < 1e-9


def _stage():
    st = SimpleNamespace(actors={}, slots={}, q=0, mirror=[False] * 12)
    acs = {}

    def actor(a, create=True):
        return acs.setdefault(int(a) % 10000 if int(a) > 10000 else int(a),
                              SimpleNamespace(spos=stage.Lerp([0.0, 0.0])))
    st.actor = actor
    return st, acs


def test_6660_frames_and_relative_move():
    st, acs = _stage()
    stage._HANDLERS[0x6660](st, [1008, 5000, 3000, 0, 20], 0, None)
    ac = acs[1008]
    assert list(ac.spos.get()) == [0.0, 0.0]                 # moves over 20 frames, not at once
    for _ in range(20):
        ac.spos.tick()
    assert np.allclose(ac.spos.get(), [500.0, 300.0])
    stage._HANDLERS[0x6660](st, [11008, 100, -50, 0, 0], 0, None)
    assert np.allclose(acs[1008].spos.get(), [510.0, 295.0])  # 1xxxx: by x, y from where it is
    assert stage.MIRROR_ARGS[0x6660] == (11, (1,)) and stage.MIRROR_ARGS[0x6664] == (11, (1,))


def test_6c00_offset_in_script_units():
    lead = SimpleNamespace(dir=np.array([0.0, 1.0]))
    child = SimpleNamespace(follow=None, follow_off=np.zeros(3), dir=None)
    st = SimpleNamespace(actors={1001: lead, 1002: child}, slots={}, q=0)
    st.actor = lambda a, create=True: child
    st.off = lambda a, i: stage.turn_offset(a[i:i + 3], 0)
    stage._HANDLERS[0x6c00](st, [1002, 1001, -300, 0, -500], 0, None)
    assert child.follow == 1001
    assert np.allclose(child.follow_off, [-300.0, 0.0, -500.0])   # was [-30, 0, -50]
