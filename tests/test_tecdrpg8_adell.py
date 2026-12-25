"""TECDRPG8: hand pieces that take the body's pixels, near-white details, nearly invisible texels, skin filed as a detail.  No game data."""
import json
from pathlib import Path

import numpy as np
import pytest

from d5lib import anm, colorvariants as cv, outfit_timeline as ot

SRC = Path(__file__).resolve().parents[1] / "d5lib" / "data" / "humanoid_timeline_src"


class Tex:
    indexed = True

    def __init__(self, a):
        self.data = np.asarray(a, np.uint8).tobytes()


class Bank:
    def __init__(self, pal, ix, variants=1):
        self.textures, self.shape = [Tex(ix)], np.shape(ix)
        self.palettes = [np.array(pal, np.uint8) for _ in range(variants)]


def _fake(monkeypatch):
    monkeypatch.setattr(anm, "get_palette", lambda b, v: b.palettes[v].copy())
    monkeypatch.setattr(anm, "set_palette", lambda b, v, p: b.palettes.__setitem__(v, p))
    monkeypatch.setattr(anm, "texture_indices", lambda b, i: np.frombuffer(b.textures[i].data, np.uint8).reshape(b.shape))


def _pal(**c):
    p = np.zeros((256, 4), np.uint8)
    for k, v in c.items():
        p[int(k[1:])] = v
    return p


def test_drop_faint_empties_only_the_faint_texels_of_both_banks(monkeypatch):
    _fake(monkeypatch)
    full = Bank(_pal(i1=(0, 0, 0, 13), i2=(9, 9, 9, 30), i3=(9, 9, 9, 31), i4=(9, 9, 9, 255)), [[0, 1, 2], [3, 4, 1]])
    split = Bank(_pal(i7=(0, 0, 0, 133), i8=(9, 9, 9, 255)), [[0, 7, 7], [7, 8, 7]])        # the split merged 13, 30 and 31
    assert ot.drop_faint(full, split, 30) == 3
    assert anm.texture_indices(full, 0).tolist() == [[0, 0, 0], [3, 4, 0]]
    assert anm.texture_indices(split, 0).tolist() == [[0, 0, 0], [7, 8, 0]]


DARK, RED, WHITE, GREY = (12, 12, 14, 255), (200, 0, 40, 255), (230, 230, 230, 255), (90, 70, 74, 255)


def _teeth(monkeypatch):
    """a dark mouth whose teeth (white, with a grey edge) the split drew as one dark blend, which also stands elsewhere"""
    _fake(monkeypatch)
    full = Bank(_pal(i1=DARK, i2=RED, i3=WHITE, i4=GREY), [[1, 1, 1, 1, 1, 1, 1, 4], [1, 3, 3, 4, 1, 1, 1, 1], [2, 2, 2, 2, 2, 2, 2, 2]])
    split = Bank(_pal(i16=DARK, i32=RED, i17=(107, 64, 74, 255)),
                 [[16, 16, 16, 16, 16, 16, 16, 17], [16, 17, 17, 17, 16, 16, 16, 16], [32] * 8], variants=3)
    info = {"entries": {"16": {"part": 1, "core": 16}, "17": {"part": 2, "core": 17, "blend": [16, 32]}, "32": {"part": 2, "core": 32}}}
    return full, split, info


def test_light_details_come_back_with_the_patch_around_them(monkeypatch):
    full, split, info = _teeth(monkeypatch)
    before = [p.copy() for p in split.palettes]
    assert cv.light_details(split, full, info) == 3
    ix = anm.texture_indices(split, 0)
    assert [tuple(anm.get_palette(split, 0)[k]) for k in ix[1, 1:4]] == [WHITE, WHITE, GREY]
    assert ix[0, 7] == 17 and set(ix[1, 1:4] // 16) == {3}             # the blend far from the teeth stays; one free row is used
    keep = [int(k) for k, e in info["entries"].items() if e.get("keep")]
    assert keep == [48, 49] and len(split.palettes) == 3
    for v, p in enumerate(split.palettes):
        assert np.array_equal(p[keep], split.palettes[0][keep])          # the same in every colour
        assert np.array_equal(np.delete(p, keep, 0), np.delete(before[v], keep, 0))


def test_kept_entries_survive_a_new_derivation(monkeypatch):
    full, split, info = _teeth(monkeypatch)
    cv.light_details(split, full, info)
    split.palettes[2][48] = (1, 2, 3, 255)
    cv._keep_entries(split, info)
    assert tuple(split.palettes[2][48]) == WHITE


def test_light_details_do_nothing_when_the_split_kept_the_light(monkeypatch):
    _fake(monkeypatch)
    full, split = Bank(_pal(i3=WHITE), [[3, 3]]), Bank(_pal(i16=WHITE), [[16, 16]])
    info = {"entries": {"16": {"part": 1, "core": 16}}}
    assert cv.light_details(split, full, info) == 0 and list(info["entries"]) == ["16"]


# ---------------------------------------------------------------------------------------------- hand pieces
def _hand_bank(places=((0, 1, 1),), turn=0):
    """one 16 x 8 page: body cell 1 (8 x 8 at 0,0; colour 1, its hand 5 at 2..3, 2..4) and hand piece cell 2 (4 x 4 at 10,0; colour 7, one empty
    corner); one motion 2011 + i per place (body x, piece x, piece y)"""
    b = anm.AnmBlock(1)
    b.cells += [anm.Cell(0, 0, 0, 0, 0, 0, 0, 0, 0), anm.Cell(0, 0, 0, 0, 0, 0, 8, 8, 0), anm.Cell(0, 0, 0, 0, 10, 0, 4, 4, 0)]
    b.pivots.append(anm.Pivot(0, 0))
    for i, (bx, px, py) in enumerate(places):
        x, k, n = len(b.transforms), len(b.keys), len(b.nodes)
        b.transforms += [anm.Transform(0, 0, 0, 0, 100, 100, turn), anm.Transform(bx, 0, 0, 0, 100, 100, 0), anm.Transform(px, py, 0, 0, 100, 100, 0)]
        b.keys += [anm.Key(9, 5, 0, x, 0, 0), anm.Key(0, 0, 0, x, 0, 0), anm.Key(0, 0, 2, x + 2, 0, 0), anm.Key(0, 0, 1, x + 1, 0, 0)]
        b.nodes += [anm.Node(0, 0, 0, 0, 0, 0, k, 1, n + 1, -1), anm.Node(0, 0, 0, 0, 0, 0, k + 1, 1, n + 2, -1),
                    anm.Node(2, 0x100, 0, 0, 0, 0, k + 2, 1, -1, n + 3), anm.Node(1, 0x100, 0, 0, 0, 0, k + 3, 1, -1, -1)]
        b.animations.append(anm.Animation(2011 + i, n))
    page = np.zeros((8, 16), np.uint8)
    page[:8, :8] = 1
    page[2:5, 2:4] = 5
    page[0:4, 10:14] = 7
    page[0, 10] = 0

    class File:
        blocks, textures = [b], [Tex(page)]

        def all_animations(self):
            return [(0, i, a) for i, a in enumerate(b.animations)]
    return File()


@pytest.fixture
def pages(monkeypatch):
    monkeypatch.setattr(anm, "texture_indices", lambda a, i: np.frombuffer(a.textures[i].data, np.uint8).reshape(8, 16))


@pytest.mark.parametrize("turn", [0, 90])
def test_hand_piece_takes_the_body_pixels_and_keeps_its_outline(pages, turn):
    a = _hand_bank(turn=turn)
    body = anm.texture_indices(a, 0)[:, :8].copy()
    assert ot.hand_from_body(a, [2011]) == {2: 15}
    ix = anm.texture_indices(a, 0)
    assert ix[0:4, 10:14].tolist() == [[0, 1, 1, 1], [1, 5, 5, 1], [1, 5, 5, 1], [1, 5, 5, 1]]
    assert np.array_equal(ix[:, :8], body)


def test_hand_piece_outside_the_body_becomes_empty(pages):
    a = _hand_bank(places=((0, 6, 1),))
    ot.hand_from_body(a, [2011])
    assert anm.texture_indices(a, 0)[0:4, 10:14].tolist() == [[0, 1, 0, 0], [1, 1, 0, 0], [1, 1, 0, 0], [1, 1, 0, 0]]


def test_hand_outline_moves_the_outline_inside_the_cell(pages):
    a = _hand_bank()
    ot.hand_from_body(a, [2011], {"2011": {"0": [0, -1]}})
    assert anm.texture_indices(a, 0)[0:4, 10:14].tolist() == [[1, 1, 1, 1], [1, 5, 5, 1], [1, 5, 5, 1], [0, 0, 0, 0]]


def test_other_motions_are_left_alone_and_a_shared_piece_is_refused(pages):
    a = _hand_bank()
    before = a.textures[0].data
    assert ot.hand_from_body(a, [2051]) == {} and a.textures[0].data == before
    two = _hand_bank(places=((0, 1, 1), (0, 2, 1)))
    with pytest.raises(ValueError, match="hand piece 2"):
        ot.hand_from_body(two, [2011])


SKIN, CLOTH = (205, 155, 133, 255), (30, 40, 120, 255)


def test_skin_detail_joins_its_twin_and_colour_0_does_not_change(monkeypatch):
    _fake(monkeypatch)
    ran = []
    monkeypatch.setattr(cv, "derive_parts", lambda s, b, info, **kw: ran.append(sorted(info["entries"])))
    pal = _pal(i2=SKIN, i3=CLOTH, i4=SKIN, i67=SKIN, i68=(244, 208, 188, 255), i80=CLOTH)
    b = Bank(pal, [[2, 3, 4], [67, 68, 80]], variants=2)
    before = pal[anm.texture_indices(b, 0)].copy()
    info = {"entries": {"2": {"part": 7, "core": 68, "detail": True}, "3": {"part": 5, "core": 80, "detail": True},
                        "4": {"part": 5, "core": 80, "detail": True}, "67": {"part": 7, "core": 68},
                        "68": {"part": 7, "core": 68, "skin": True}, "80": {"part": 5, "core": 80}}}
    assert cv.skin_details(b, None, info) == [(2, 67)]                  # 3: cloth; 4: a part without skin
    assert anm.texture_indices(b, 0).tolist() == [[67, 3, 4], [67, 68, 80]]
    assert np.array_equal(anm.get_palette(b, 0)[anm.texture_indices(b, 0)], before)
    assert ran == [["3", "4", "67", "68", "80"]]


def test_skin_details_without_a_twin_changes_nothing(monkeypatch):
    _fake(monkeypatch)
    monkeypatch.setattr(cv, "derive_parts", lambda *a, **k: (_ for _ in ()).throw(AssertionError("derived")))
    b = Bank(_pal(i2=SKIN, i68=(244, 208, 188, 255)), [[2, 68]])
    info = {"entries": {"2": {"part": 7, "detail": True}, "68": {"part": 7, "skin": True}}}
    assert cv.skin_details(b, None, info) == [] and anm.texture_indices(b, 0).tolist() == [[2, 68]]


def test_only_these_looks_ask_for_the_new_steps():
    keys = ("hand_from_body", "hand_outline", "light_details", "drop_faint", "skin_details")
    got = {k: {p.stem for p in SRC.glob("*.json") if json.loads(p.read_text()).get(k)} for k in keys}
    assert got == {"hand_from_body": {"101", "126", "148", "200", "216", "233", "257", "316", "384"}, "hand_outline": {"101"}, "light_details": {"126"},
                   "drop_faint": {"233", "257", "316", "384"}, "skin_details": {"166"}}
