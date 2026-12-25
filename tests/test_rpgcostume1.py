"""RPGCOSTUME1: a DRPG monster costume of a monster character builds its own monster set (source timeline), and a bank
with an owner-declared page shape (PAGE_HEIGHTS, ASAGI4P) is packed into those page rectangles.

Offline, synthetic frames and tables only; no game data."""
import numpy as np

from d5lib import anm, ownanim


def test_pack_spread_honours_declared_page_heights():
    sizes = [(200, 180)] * 10 + [(140, 120)] * 16 + [(60, 60)] * 20
    heights = [1024, 1024, 1024, 512]
    pos, pages = ownanim._pack_spread(sizes, 4, corner=0, exact=True, heights=heights)
    assert pages == 4 and {p for p, _, _ in pos} == {0, 1, 2, 3}      # every page carries art
    rects = []
    for (w, h), (p, x, y) in zip(sizes, pos):
        assert 0 <= p < 4 and x >= 0 and y >= 0 and x + w <= 1024 and y + h + ownanim.PAD <= heights[p], (p, x, y, w, h)
        rects.append((p, x, y, w, h))
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            if a[0] == b[0]:
                assert a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1] or a[2] + a[4] <= b[2] or b[2] + b[4] <= a[2]


def _assemble_with_heights(monkeypatch, heights, frames=4):
    block = anm.AnmBlock(1020)
    block.animations = [anm.Animation(1, 0)]
    block.nodes = [anm.Node(1, 0x100, 0, 0, 0, 0, 0, frames, -1, -1)]
    block.cells = [anm.Cell(0, 0, 0, 0, 0, 0, 0, 0, 0)] + [anm.Cell(0, 0, 0, 0, 0, 0, 32, 40, 0) for _ in range(frames)]
    block.keys = [anm.Key(0, 0, i + 1, 0, 0, 0) for i in range(frames)]
    block.transforms = [anm.Transform(0, 0, 0, 0, 100, 100, 0)]
    block.pivots = [anm.Pivot(0, 0)]
    base = anm.AnmFile([anm.AnmBlock(1020)], [], [])
    pal = np.zeros((256, 4), np.uint8)
    pal[:, 3] = 255
    for _ in range(10):
        anm.add_palette(base, pal)
    rgba = np.zeros((40, 32, 4), np.uint8)
    rgba[..., :3] = 200
    rgba[..., 3] = 255
    rendered = [{'rgba': rgba.copy()} for _ in range(frames)]
    matches = {i + 1: {'frame': i, 'dx': 0, 'dy': 0} for i in range(frames)}
    monkeypatch.setitem(ownanim.PAGE_BUDGET, 1020, len(heights))
    monkeypatch.setitem(ownanim.PAGE_HEIGHTS, 1020, heights)
    return ownanim.assemble(block, anm.AnmBlock(1), base, rendered, matches, 1020, shape=(len(heights), 0))


def test_assemble_emits_textures_of_the_declared_page_heights(monkeypatch):
    heights = ((1024, 1024), (1024, 1024), (1024, 1024), (1024, 512))
    out = _assemble_with_heights(monkeypatch, heights)
    assert [(t.width, t.height) for t in out.textures] == list(heights)
    assert sorted({c.tex for c in out.blocks[0].cells if c.w}) == [0, 1, 2, 3]
