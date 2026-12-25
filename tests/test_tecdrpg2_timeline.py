"""TECDRPG2: per-look timeline placement, hand pieces that move with their body drawing, the staff attack on wand_atk.

Offline, no game data: synthetic template block (tests/test_drpghum1.py) and the shipped look-339 timeline file."""
import copy
import json
from pathlib import Path

from d5lib import anm, drpgmap
from test_drpghum1 import _template

KIT = Path(__file__).resolve().parents[1]
SRC = KIT / "d5lib" / "data" / "humanoid_timeline_src"


def _table(offsets=None):
    tl = json.loads((SRC / "339.json").read_text())
    if offsets is not None:
        tl["offsets"] = offsets
    return tl


def _body(b):
    return b.node_keys(b.nodes[2])


def test_look_offsets_replace_the_shared_table():
    b, cmap = _template()
    n0 = len(b.transforms)
    drpgmap.apply_timeline(b, _table({"2011": {"40": [7, 1]}, "_about": "x"}), cmap)
    k40 = next(k for k in _body(b) if k.time == 40)
    assert (b.transforms[k40.xform].x, b.transforms[k40.xform].y) == (b.transforms[1].x + 7, b.transforms[1].y + 1)
    assert len(b.transforms) == n0 + 1           # the shared table's other 2011 shifts are not applied


def test_empty_look_offsets_mean_no_shift():
    b, cmap = _template()
    n0 = len(b.transforms)
    drpgmap.apply_timeline(b, _table({}), cmap)
    assert len(b.transforms) == n0


def test_without_look_offsets_the_shared_table_applies():
    b, cmap = _template()
    n0 = len(b.transforms)
    drpgmap.apply_timeline(b, _table(), cmap)
    assert len(b.transforms) > n0


def _with_hand_piece():
    """the template plus a hand piece (node id 2, cell 5, a loose piece) drawn over the sword0 body drawing (template t2..20)"""
    b, cmap = _template()
    b.cells.append(anm.Cell(0, 0, 0, 0, 0, 0, 4, 4, 0))
    b.transforms.append(anm.Transform(4, -70, 0, 0, 100, 100, 0))
    hx = len(b.transforms) - 1
    K = lambda t, f, c, x: anm.Key(t, f, c, x, 0, 0)    # noqa: E731
    first = len(b.keys)
    b.keys += [K(0, 0, 0, hx), K(2, 0, 5, hx), K(20, 0, 0, hx)]
    b.nodes.append(anm.Node(2, 0x100, 0, 0, 0, 0, first, 3, -1, -1))
    b.nodes[3].next = len(b.nodes) - 1            # sibling of the weapon node
    cmap[5] = dict(region=["front", "loose", 0], mirror=0, k=0, ox=0, oy=0, rect=[4, 4], part=1.0)
    return b, cmap, hx


def test_hand_piece_moves_with_its_shifted_body_drawing():
    b, cmap, hx = _with_hand_piece()
    drpgmap.apply_timeline(b, _table({"2011": {"40": [3, -4]}}), cmap)
    hand = b.node_keys(b.nodes[4])
    k40 = next(k for k in hand if k.time == 40)
    assert k40.cell == 5
    assert (b.transforms[k40.xform].x, b.transforms[k40.xform].y) == (b.transforms[hx].x + 3, b.transforms[hx].y - 4)
    k55 = next(k for k in hand if k.time == 55)
    assert k55.cell == 0                           # sword2 has no hand piece in the template


def test_unshifted_hand_piece_keeps_its_transform():
    b, cmap, hx = _with_hand_piece()
    drpgmap.apply_timeline(b, _table({}), cmap)
    k40 = next(k for k in b.node_keys(b.nodes[4]) if k.time == 40)
    assert k40.xform == hx


def test_staff_attack_plays_wand_atk():
    assert drpgmap.TIMELINE_CLIPS[2061] == ("front", ("wand_atk",))
    assert drpgmap.TIMELINE_CLIPS[2067] == ("back", ("wand_atk",))
    b, cmap = _template()
    b.animations[0] = anm.Animation(2061, 0)
    tl = _table({})
    tl["clips"]["front_wand_atk"] = copy.deepcopy(tl["clips"]["front_sword_atk"])
    rep = drpgmap.apply_timeline(b, tl, cmap)
    assert rep[2061]["ticks"] == 106 and rep[2061]["clip"] == "front_wand_atk"


def test_refine_picks_the_fewest_differing_pixels():
    import importlib.util
    import numpy as np
    spec = importlib.util.spec_from_file_location("drpg_humanoid_offsets", KIT / "tools" / "drpg_humanoid_offsets.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    src = np.zeros((40, 40), bool)
    src[10:30, 12:20] = True
    pk = np.zeros_like(src)
    pk[12:32, 10:18] = True                     # the same block 2 px left, 2 px low of the source
    assert mod.refine(src, pk, 0, 0) == (2, -2)
