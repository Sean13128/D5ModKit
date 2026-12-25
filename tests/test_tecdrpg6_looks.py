"""TECDRPG6: labels from the atlas's Unity sprite names, the wait clip's extra layers, and the refined colour split.  No game data."""
import json
import sys
import types
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from d5lib import colorvariants as cv, drpg, drpgmap, drpgscan, rpgclips

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT / "tools"))


def pic(v, at=(2, 3), size=(20, 12)):
    a = np.zeros(size + (4,), np.uint8)
    a[at[1]:at[1] + 5, at[0]:at[0] + 4] = (v, v, v, 255)
    return a


SLOTS = {"back": [{"name": "stand", "view": "back", "pos": 0, "w": 12, "h": 20}, {"name": "attack_ax", "view": "back", "pos": 0, "w": 12, "h": 20},
                  {"name": "attack_ax", "view": "back", "pos": 1, "w": 12, "h": 20}]}


# ---------------------------------------------------------------- labels
def test_named_frames_ranks_the_sprite_numbers(monkeypatch, tmp_path):
    sp = {"attack_ax03": (pic(30), (0, 0)), "stand": (pic(10), (0, 0)), "attack_ax02": (pic(20, (1, 4)), (0, 0)), "dash_hand": (pic(9), (0, 0))}
    monkeypatch.setattr(drpgscan, "sheet_sprites", lambda root, uid, role: sp)
    monkeypatch.setattr(drpg, "load_slots", lambda: SLOTS)
    out = drpg.named_frames(149, "back", [str(tmp_path)])
    assert [int(out[k][0][0, 0, 0]) for k in (0, 1, 2)] == [10, 20, 30]
    assert out[0][1] == (2, 3) and out[1][1] == (1, 4) and out[0][0].shape == (5, 4, 4)


def test_named_frames_falls_back_without_names_or_with_a_gap(monkeypatch, tmp_path):
    monkeypatch.setattr(drpg, "load_slots", lambda: SLOTS)
    monkeypatch.setattr(drpgscan, "sheet_sprites", lambda *a: None)
    assert drpg.named_frames(1, "back", [str(tmp_path)]) is None
    monkeypatch.setattr(drpgscan, "sheet_sprites", lambda *a: {"stand": (pic(1), (0, 0)), "attack_ax02": (pic(2), (0, 0))})
    assert drpg.named_frames(1, "back", [str(tmp_path)]) is None


@pytest.mark.parametrize("named,fits,want", [(False, False, "matched"), (True, False, "named"), (True, True, "slots")])
def test_regions_uses_names_only_when_asked_and_no_layout_fits(monkeypatch, tmp_path, named, fits, want):
    p = tmp_path / "s.png"
    Image.fromarray(pic(50)).save(p)
    sl = [dict(SLOTS["back"][0], x=0, y=0)]
    monkeypatch.setattr(drpg, "unit_sheets", lambda uid, roots=None: {"back": str(p)})
    monkeypatch.setattr(drpg, "atlas_pieces", lambda path: [dict(x=2, y=3, rgba=pic(50)[3:8, 2:6])])
    monkeypatch.setattr(drpg, "fit_layout", lambda pieces, sheet: ("A", sl, {}) if fits else (None, sl, None))
    monkeypatch.setattr(drpg, "named_frames", lambda *a: {0: (pic(60), (0, 0))})
    monkeypatch.setattr(drpg, "matched_frames", lambda *a: {0: (pic(70), (0, 0))})
    r = drpgmap.regions(149, named=named)[("back", "slot", 0)]
    assert int(r["img"][..., 0].max()) == {"slots": 50, "named": 60, "matched": 70}[want]


# ---------------------------------------------------------------- idle layers
def tl(path, *sw):
    return {"binding": {"path": path}, "switches": [{"time": t, "sprite_name": n} for t, n in sw]}


def img(colour, box):
    im = Image.new("RGBA", (10, 10))
    im.paste(colour, box)
    return im


IMAGES = {"hair1": img((255, 0, 0, 255), (0, 0, 6, 6)), "hair2": img((200, 0, 0, 255), (0, 0, 7, 7)),
          "body": img((0, 255, 0, 255), (3, 3, 9, 9)), "empty": Image.new("RGBA", (10, 10))}
NODES = [("back_parts", 1, ("r",)), ("chara_img", 2, ("r",)), ("front_hand", 3, ("r",)), ("moved", 4, ("other",))]


def test_layers_composited_in_draw_order_at_every_layer_switch():
    out = rpgclips.composite_layers(tl(2, (0.0, "body")), [tl(1, (0.0, "hair1"), (0.5, "hair2"))], NODES, IMAGES)
    assert [(x["time"], x["name"]) for x in out] == [(0.0, "hair1__body"), (0.5, "hair2__body")]
    assert out[0]["image"].getpixel((4, 4)) == (0, 255, 0, 255)         # back_parts lies behind the body
    assert out[0]["image"].getpixel((1, 1)) == (255, 0, 0, 255)
    front = rpgclips.composite_layers(tl(2, (0.0, "body")), [tl(3, (0.0, "hair1"))], NODES, IMAGES)
    assert front[0]["image"].getpixel((4, 4)) == (255, 0, 0, 255)       # front_hand lies over it


def test_body_only_clip_has_no_layers_and_a_moved_layer_is_refused():
    assert rpgclips.composite_layers(tl(2, (0.0, "body")), [tl(1, (0.0, "empty")), tl(3, (0.0, None))], NODES, IMAGES) is None
    with pytest.raises(ValueError, match="body's rect"):
        rpgclips.composite_layers(tl(2, (0.0, "body")), [tl(4, (0.0, "hair1"))], NODES, IMAGES)


# ---------------------------------------------------------------- colour split
def split(n=40):
    """label 1: n greys of which 16 are entries (row 1); label 2: two blues (row 2)"""
    pal = np.zeros((256, 4), np.uint8)
    pal[1:n + 1, :3] = (np.arange(n) * 6)[:, None]
    pal[200, :3], pal[201, :3] = (0, 0, 200), (0, 0, 210)
    pal[:, 3] = 255
    pairs = {256 + i: 10 + i for i in range(1, n + 1)}
    pairs.update({512 + 200: 50, 512 + 201: 5})
    kept = list(range(1, 17))
    idx = {256 + i: 16 + min(i, 16) - 1 for i in range(1, n + 1)}
    idx.update({512 + 200: 32, 512 + 201: 33})
    new = np.zeros((256, 4), np.uint8)
    for i in kept:
        new[16 + i - 1] = pal[i]
    new[32], new[33] = pal[200], pal[201]
    return pairs, pal, idx, new, [256 + i for i in kept] + [712, 713]


def loss(pairs, pal, idx, new):
    return sum(c * float(np.abs(pal[q % 256, :3].astype(int) - new[idx[q], :3]).max()) for q, c in pairs.items())


def test_refine_lowers_the_loss_keeps_parts_apart_and_core_shades_fixed():
    pairs, pal, idx, new, order = split()
    a = loss(pairs, pal, idx, new)
    cv._refine_rows(pairs, pal, idx, new, {16})
    b = loss(pairs, pal, idx, new)
    assert b < a
    assert tuple(new[16]) == tuple(pal[1])                              # the core shade did not move
    assert {idx[q] // 16 for q in pairs if q < 512} == {1} and {idx[q] // 16 for q in pairs if q >= 512} == {2}


def test_spare_row_goes_to_the_part_that_loses_most_and_none_when_full():
    pairs, pal, idx, new, order = split()
    a = loss(pairs, pal, idx, new)
    assert cv._spare_row(pairs, pal, idx, new, order) == 16
    cv._refine_rows(pairs, pal, idx, new, {16})
    assert loss(pairs, pal, idx, new) < a / 4
    assert {idx[q] // 16 for q in pairs if q < 512} == {1, 3} and {idx[q] // 16 for q in pairs if q >= 512} == {2}
    assert len(order) == len(set(order)) == 34 and all(q // 256 == 1 for q in order[18:])
    full = {**idx, **{9000 + r: r * 16 for r in range(1, 16)}}
    assert cv._spare_row(pairs, pal, full, new, order) == 0


@pytest.mark.parametrize("flag", [False, True])
def test_stage_refines_only_a_flagged_look(monkeypatch, tmp_path, flag):
    import drpg_outfits as O
    from d5lib import anm, outfit_timeline as ot, outfits, sprites
    bank = lambda: types.SimpleNamespace(to_bytes=lambda: b"x")  # noqa: E731
    seen = {}
    monkeypatch.setattr(ot, "source_true_bank", lambda *a: (Bank(), {}))
    monkeypatch.setattr(ot, "bank_shape", lambda a: {})
    monkeypatch.setattr(sprites, "sprite_vpath", lambda *a: "x")
    monkeypatch.setattr(anm, "parse", lambda d: bank())
    monkeypatch.setattr(outfits, "_resident_icon", lambda *a: None)
    monkeypatch.setattr(cv, "repartition", lambda s, b, **kw: seen.update(kw) or {})
    monkeypatch.setattr(drpgmap, "load_timeline", lambda uid: {"refine_split": True} if flag else {"clips": {}})
    O._source_true_files(types.SimpleNamespace(read=lambda p: b""), str(tmp_path), 1, 2, 3, 4, bank())
    assert ("refine" in seen) is flag


class Bank:
    def to_bytes(self):
        return b"x"


def test_only_the_flagged_look_carries_the_refined_split():
    d = KIT / "d5lib" / "data" / "humanoid_timeline_src"
    assert [p.stem for p in d.glob("*.json") if json.loads(p.read_text()).get("refine_split")] == ["212"]
