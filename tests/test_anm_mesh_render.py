"""render_items(game_blend=True): a mesh node's UV offsets and an additive cell, as the game draws them."""
import numpy as np

from d5lib import anm


def bank(unk2, uv_shift):
    b = anm.AnmBlock(1)
    b.animations = [anm.Animation(1, 0)]
    b.nodes = [anm.Node(0, 0, 0, 0, 0, 0, -1, 0, -1, -1), anm.Node(0, 0, 0, 0, 1, 0, 0, 1, -1, -1)]
    b.keys = [anm.Key(0, 0, 1, 0, 0, 0)]
    b.cells = [anm.Cell(0, 0, 0, 0, 0, 0, 0, 0, 0), anm.Cell(0, 0, unk2, 0, 0, 0, 4, 4, 0)]
    pts = [(0, 0), (8, 0), (8, 8), (0, 8), (4, 4)] + [(uv_shift, 0)] * 5
    b.pivots = [anm.Pivot(*p) for p in pts]
    b.transforms = [anm.Transform(0, 0, 0, 0, 100, 100, 0)]
    b.colors = [anm.Color((128, 128, 128, 255) * 5)]
    px = np.zeros((4, 8, 4), np.uint8)
    px[:, :4] = (255, 100, 0, 0)        # A R G B: left half dark red
    px[:, 4:] = (255, 0, 100, 0)        # right half dark green
    return anm.AnmFile([b], [anm.Image8(b"\x00\x01\x01\x01", 8, 4, 1, px.tobytes())], [])


def centre(f, **kw):
    items = anm.evaluate(f, ("id", 1), 0, game=True)
    img, _ = anm.render_items(f, items, bounds=(0, 0, 8, 8), background=(10, 10, 10, 255), **kw)
    return tuple(img.getpixel((4, 4))[:3])


def test_uv_offsets_move_the_sample_only_with_game_blend():
    f = bank(0, 4)
    assert centre(f, game_blend=True) == (0, 100, 0)
    assert centre(f) == (100, 0, 0)


def test_additive_cell_adds_light():
    assert centre(bank(0x200, 0), game_blend=True) == (110, 10, 10)
    assert centre(bank(0, 0), game_blend=True) == (100, 0, 0)
