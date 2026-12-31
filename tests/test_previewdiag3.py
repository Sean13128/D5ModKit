"""PREVIEWDIAG3: what the game draws with a screen-layer actor, from a recording of Dazzling Eyes (Save1, 2026-11-28)
and PREVIEWDIAG1's recording of Flonnezilla.

- Bars and dim come with a portrait cut-in only.  Dazzling Eyes' portrait (6411: picture file 10040, anim 8000): black
  bars rows 0-84 and 290-359 of 360, the battle at 0.56.  Flonnezilla's screen-layer giant (6460 on 1008, sprite 9105):
  neither; the kit drew both for any screen actor.
- The portrait is 2/3 of its 336 x 1080 pixels: x 377-518 of the 640-wide capture at rest, the kit 378-517 at 2/3.
- cmd_6492 (unit_depth_set) also moves the sprite nearer in the depth TEST, not only in the sort (game sprite depth =
  clip.w + owner+72, owner+72 = -(depthArg + value / 20)): Flonnezilla's jet 1002 was hidden behind the sky backdrop."""
from types import SimpleNamespace

import numpy as np

from d5lib import stage
from d5gui.skilledit import glrender


class _Atlas:
    def white_rect(self):
        return 0, (0.0, 0.0, 0.0, 0.0)


def _renderer():
    r = object.__new__(glrender.GLRenderer)
    r.atlas, r.show_grid, r.map, r.show_area, r.show_shadows = _Atlas(), False, None, False, False
    r.hidden_slots, r.particles = set(), None
    r._screen_actor = lambda batch, st, a, ac: 1.0
    r._actor = lambda *a, **k: None
    return r


def _bars(sprite):
    st = SimpleNamespace(screen=SimpleNamespace(back=SimpleNamespace(get=lambda: [[0, 0, 0]] * 4),
                                                map_color=stage.Lerp([1.0, 1.0, 1.0, 0.0]), fade=stage.Lerp([0.0])),
                         actors={1008: SimpleNamespace(screen=True, sprite=sprite)}, slots={})
    view = SimpleNamespace(right=np.array([1.0, 0, 0]), up=np.array([0, 1.0, 0]), fwd=np.array([0, 0, 1.0]))
    world, screen = _renderer().build(st, view, 640, 360)
    return sorted(k for _, k, *_ in screen.items if k >= 5e8)


def test_bars_and_dim_only_with_a_portrait():
    assert _bars(10040) == [5e8, 5e8 + 1, 5e8 + 1]            # dim + the two bars (Dazzling Eyes' portrait)
    assert _bars(9105) == []                                  # Flonnezilla's screen giant: none (was dim + bars)
    assert glrender.is_portrait(10040) and not glrender.is_portrait(9105)


def test_portrait_two_thirds():
    assert abs(glrender.portrait_scale(10040) - 2 / 3) < 1e-9 and glrender.portrait_scale(9252) == 1.0


def test_6492_reaches_the_depth_test():
    got = []
    r = object.__new__(glrender.GLRenderer)
    it = SimpleNamespace(cell=SimpleNamespace(w=2, h=2, x=0, y=0, unk2=0), quad=[[-1, -1], [1, -1], [1, 1], [-1, 1]],
                         color=(128, 128, 128, 255))
    r.assets = SimpleNamespace(sprite=lambda num: (None, {21}), sprite_items=lambda *a, **k: [(None, it)],
                               weapon=lambda w: None)
    r.weapon = None
    r._cell_texture = lambda f, it, pal: ("k", np.zeros((2, 2, 4), np.uint8))
    r.atlas = SimpleNamespace(add=lambda key, rgba: (0, (0.0, 0.0, 1.0, 1.0)), sizes={"k": (2, 2)})
    batch = SimpleNamespace(add=lambda key, blend, page, v, queue=0: got.append((key, v)))
    ac = SimpleNamespace(sprite=9105, exists=True, tint=stage.Lerp([1.0, 1.0, 1.0, 1.0]), dir=np.array([0.0, 1.0]),
                         mtime=0.0, anim=-21, copy=None, seek=0.0, releases=(), scale=stage.Lerp([1.5, 1.5, 1.5]),
                         angle=0.0, pivot=(0.0, 0.0), pix=stage.Lerp([0.0, 0.0]), offset=stage.Lerp([0.0, 0.0, 0.0]),
                         palette=0, depth=25.0, place=lambda st: np.array([0.0, 1000.0, -15318.0]))
    cam = (np.array([1.0, 0, 0]), np.array([0, 1.0, 0]), np.array([0, 0, 1.0]))
    glrender.GLRenderer._actor(r, batch, None, 1002, ac, None, cam)
    assert got
    assert np.allclose(got[0][1][:, 13], 25.0 * stage.MAP)      # 6492 1002, 500: 25 map units nearer (was 0)
