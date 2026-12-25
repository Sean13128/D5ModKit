"""TECDRPG5: option source_true wired into the outfit stage route (tools/drpg_outfits.py timeline --source-true,
d5lib.outfit_timeline.source_true_bank).  The look is built on its own DRPG art with drpgmap's option source_true (new cells
allowed); the pack's files are written as `build` writes a look; the plain timeline route is untouched.

Offline, no game data: drpgmap.build, the colour repartition and the icon are stubbed."""
import json
import os
import sys
import types
from pathlib import Path

import pytest

from d5lib import drpgmap, outfit_timeline as ot

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT / "tools"))


class FakeBank(types.SimpleNamespace):
    def to_bytes(self):
        b = self.blocks[0]
        return json.dumps(dict(id=b.id, cells=len(b.cells), tag=getattr(self, "tag", ""))).encode()


def fake(cells=5, id_=13250, tag="full"):
    blk = types.SimpleNamespace(id=id_, cells=list(range(cells)), texture_infos=[types.SimpleNamespace(width=1024, height=1024)] * 2,
                                palette_infos=[1] * 5, transforms=[0] * 9, pivots=[0] * 4, keys=[0] * 20, nodes=[0] * 3,
                                animations=[0] * 2)
    return FakeBank(blocks=[blk], tag=tag)


def test_source_true_bank_builds_with_the_option_and_the_look_timeline(monkeypatch):
    seen = {}
    tl = {"clips": {}, "offsets": {"1061": {"0": [1, 2]}}}
    monkeypatch.setattr(drpgmap, "load_timeline", lambda uid: tl)
    monkeypatch.setattr(drpgmap, "load_hands", lambda: {})

    def build(fs, uid, ref, N, **kw):
        seen.update(kw, uid=uid, ref=ref, N=N)
        return fake(), {"source_timeline": {1051: {"mode": "source arc"}}}
    monkeypatch.setattr(drpgmap, "build", build)
    out, rep = ot.source_true_bank(None, 92, 590, 13250)
    assert seen["source_true"] is True and seen["timeline"] is tl and seen["specials"] is True and seen["auto_hands"] is True
    assert (seen["uid"], seen["ref"], seen["N"]) == (92, 590, 13250)
    assert rep["tier"] == "source_true" and rep["grafted_from_installed"] is None
    assert out.blocks[0].id == 13250


def test_source_true_bank_refuses_a_look_without_timeline_or_offsets(monkeypatch):
    monkeypatch.setattr(drpgmap, "load_timeline", lambda uid: None)
    with pytest.raises(ValueError, match="no timeline file"):
        ot.source_true_bank(None, 1, 2, 3)
    monkeypatch.setattr(drpgmap, "load_timeline", lambda uid: {"clips": {}, "offsets": {}})
    with pytest.raises(ValueError, match="no per-look offsets"):
        ot.source_true_bank(None, 1, 2, 3)


def test_bank_shape_counts():
    s = ot.bank_shape(fake(cells=7))
    assert s["cells"] == 7 and s["textures"] == [(1024, 1024), (1024, 1024)] and s["palettes"] == 5 and s["keys"] == 20


def test_pack_files_written_like_build(monkeypatch, tmp_path):
    """source_<N>.anm = the full-colour build, anm N = its repartition, anm N+1 = that with id N+1, parts and icons only where the
    installed pack has them"""
    import drpg_outfits as O
    from d5lib import anm, colorvariants, outfits, sprites
    src = tmp_path / "pack"
    (src / "patches" / "outfits").mkdir(parents=True)
    (src / "files" / "Anime" / "ANM_HI_JP.dat").mkdir(parents=True)
    (src / "patches" / "outfits" / "parts_13250.json").write_text("{}")
    for n in (13251, 13252):
        (src / "files" / "Anime" / "ANM_HI_JP.dat" / f"anm{n:05d}.lzs").write_bytes(b"x")
    monkeypatch.setattr(ot, "source_true_bank", lambda fs, uid, ref, N: (fake(cells=7), {"source_timeline": {}}))
    monkeypatch.setattr(sprites, "sprite_vpath", lambda fs, ref, lang: "x")
    monkeypatch.setattr(anm, "parse", lambda data: fake(cells=3, id_=590, tag="base"))

    def repart(sprite, base, fs=None):
        sprite.tag = "split"
        return {"entries": {"1": {"part": 2}}}
    monkeypatch.setattr(colorvariants, "repartition", repart)
    monkeypatch.setattr(outfits, "_resident_icon", lambda fs, bid: fake(cells=1, id_=bid, tag="icon"))
    monkeypatch.setattr(outfits, "repaint_stand_icon", lambda icon, base, motion, new: icon)
    monkeypatch.setattr(sprites, "motion_block", lambda fs, n: None)
    fs = types.SimpleNamespace(read=lambda p: b"")
    written, rep = O._source_true_files(fs, str(src), 92, 590, 13250, 476, fake(cells=5))
    assert json.loads(written["patches/outfits/source_13250.anm"])["tag"] == "full"
    assert json.loads(written["Anime/ANM_HI_JP.dat/anm13250.lzs"]) == dict(id=13250, cells=7, tag="split")
    assert json.loads(written["Anime/ANM_HI_JP.dat/anm13251.lzs"]) == dict(id=13251, cells=7, tag="split")
    assert json.loads(written["Anime/ANM_HI_JP.dat/anm13252.lzs"])["id"] == 13252
    assert "Anime/ANM_HI_JP.dat/anm00478.lzs" not in written          # slot + 2 is not in this pack: not written
    assert json.loads(written["patches/outfits/parts_13250.json"]) == {"entries": {"1": {"part": 2}}}
    assert rep["shape"]["before"]["cells"] == 5 and rep["shape"]["after"]["cells"] == 7


def test_plain_timeline_route_does_not_call_the_option(monkeypatch):
    """cmd_timeline without source_true still goes through timeline_bank (installed art kept)"""
    import drpg_outfits as O
    called = []
    monkeypatch.setattr(ot, "source_true_bank", lambda *a, **k: called.append(1))
    monkeypatch.setattr(O, "_source_true_files", lambda *a, **k: called.append(2))
    import inspect
    src = inspect.getsource(O.cmd_timeline)
    assert "if source_true:" in src and "outfit_timeline.timeline_bank(fs, uid, ref, N, cur)" in src
    assert inspect.signature(O.cmd_timeline).parameters["source_true"].default is False
    assert not called


def test_idle_shift_one_value_stays_a_tuple_per_switch_entries_become_a_dict():
    """TECDRPG3 looks (offsets only at tick 0) hand rpgidle the same (dx, dy) as before; TECDRPG5 per-switch entries a dict"""
    assert drpgmap._idle_shift({0: [3, -2]}) == (3, -2)
    assert drpgmap._idle_shift({}) == (0, 0)
    assert drpgmap._idle_shift({0: [3, -2], 20: [7, -2], 30: [3, -2]}) == {0: (3, -2), 20: (7, -2), 30: (3, -2)}


def test_rpgidle_per_switch_shift_hold_semantics():
    from d5lib import rpgidle
    assert rpgidle._per_switch((1, 2)) == {} and rpgidle._per_switch(None) == {}
    per = rpgidle._per_switch({"0": [1, 2], "20": [5, 2, [1.0, 1.0]]})
    assert per == {0: (1, 2), 20: (5, 2)}
    assert [rpgidle._held_shift(per, t) for t in (0, 19, 20, 50)] == [(1, 2), (1, 2), (5, 2), (5, 2)]
    assert rpgidle._held_shift({10: (1, 1)}, 5) == (0, 0)


def test_phase_resample_samples_like_the_client():
    """the resampled drawing reads sprite column floor((j + 0.5 - px) / fx) (PIL affine, nearest), the client's rule; the old
    PIL resize to a rounded size reads other columns (Seraphina 60 back jump landing: 4.4 % of the outline)"""
    import numpy as np
    img = np.zeros((4, 13, 4), np.uint8)
    img[..., 3] = 255
    img[..., 0] = np.arange(13)[None, :] * 10
    out, dx, dy = drpgmap._phase_resample(img, 0, 0, 1.0769, 1.0, 0.0, 0.0)
    cols = [int(v) // 10 for v in out[0, :, 0][out[0, :, 3] > 0]]
    assert cols == [int(np.floor((j + 0.5) / 1.0769)) for j in range(len(cols))]
    assert (dx, dy) == (0, 0) and len(cols) == 14
    out2, _, _ = drpgmap._phase_resample(img[:, 2:], 2, 0, 1.0769, 1.0, 0.0, 0.0)      # a trimmed drawing: same columns
    c2 = [int(v) // 10 for v in out2[0, :, 0][out2[0, :, 3] > 0]]
    assert c2 == [c for c in cols if c >= 2]


def test_slot_cell_for_a_drawing_the_template_lacks(monkeypatch):
    """a source slot with no template cell gets a new cell (record and xform of the drawing shown before it, placement = the whole
    slot); it is registered so the other view / motion reuses it"""
    import dataclasses
    from d5lib import anm, drpg
    slots = {"back": [{"name": "attack_ax", "pos": 1, "w": 136, "h": 168}, {"name": "attack_ax", "pos": 2, "w": 140, "h": 170}]}
    monkeypatch.setattr(drpg, "load_slots", lambda: slots)
    b = types.SimpleNamespace(cells=[anm.Cell(0, 0, 0, 0, 0, 0, 1, 1, 0), anm.Cell(0, 0, 0, 0, 0, 0, 5, 6, 0)])
    cmap = {1: {"region": ["back", "slot", 0], "mirror": 1, "k": 0, "ox": 3, "oy": 4, "rect": [136, 168], "part": 0.9}}
    cells = {("back", "attack_ax", 1): (1, 7)}
    hit = drpgmap._slot_cell(b, cmap, cells, ("back", "attack_ax", 2), (1, 7))
    assert hit == (2, 7) and cells[("back", "attack_ax", 2)] == (2, 7) and len(b.cells) == 3
    assert dataclasses.astuple(b.cells[2]) == dataclasses.astuple(b.cells[1]) and b.cells[2] is not b.cells[1]
    assert cmap[2]["region"] == ["back", "slot", 1] and cmap[2]["rect"] == [140, 170] and (cmap[2]["ox"], cmap[2]["oy"]) == (0, 0)
    assert cmap[2]["mirror"] == 1 and cmap[2]["part"] == 1.0
    assert drpgmap._slot_cell(b, cmap, cells, ("back", "attack_ax", 9), (1, 7)) is None
