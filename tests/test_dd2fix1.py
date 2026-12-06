"""DD2FIX1: a DD2 group node that starts late still shows its children from tick 0 (Plume's sword).

DD2 draws the children of a node before the node's first key; D5's evaluator hides them (anm.evaluate).  The pack
fix gives such a node an identity key at time 0.  The synthetic tests need no game data; the Plume test reads the
installed pack (skipped without it) and fails on the old bank, where tick 0 shows the body only.
"""
import copy
import json
import os
from pathlib import Path

import pytest

from d5lib import anm, dd2source

INSTALLED = Path(os.environ.get("D5_INSTALLED_MODS", "/Volumes/Data/Projects/D5/Local/Installed D5ModKit/mods"))


def late_group(first_time):
    """root control node + a group node (keys from first_time) with one drawing child (cell 1 from tick 0)."""
    b = anm.AnmBlock(1)
    b.cells = [anm.Cell(0, 0, 0, 0, 0, 0, 0, 0, 0), anm.Cell(0, 0, 0, 0, 0, 0, 16, 16, 0)]
    b.transforms = [anm.Transform(0, 0, 0, 0, 100, 100, 0), anm.Transform(5, 5, 0, 0, 98, 102, 0)]
    b.pivots = [anm.Pivot(0, 0)]
    b.keys = [anm.Key(0, 5, 0, 0, 0, 0),                          # root control
              anm.Key(first_time, 0, 0, 1, 0, 0), anm.Key(first_time + 4, 0, 0, 0, 0, 0),   # group
              anm.Key(0, 0, 1, 0, 0, 0)]                          # child picture
    b.nodes = [anm.Node(0, 0, 0, 0, 0, 0, 0, 1, -1, 1),           # 0 root
               anm.Node(0, 0, 0, 0, 0, 0, -1, 0, 2, -1),          # 1 top node
               anm.Node(0, 0, 0, 0, 0, 0, 1, 2, 3, -1),           # 2 group
               anm.Node(0, 0, 0, 0, 0, 0, 3, 1, -1, -1)]          # 3 child
    b.animations.append(anm.Animation(7001, 0))
    return anm.AnmFile([b], [], [])


def drawn(f, t):
    return [i for i in anm.evaluate(f, ("id", 7001), t, game=True) if i.cell.w]


def test_children_of_a_late_group_are_hidden_before_the_fix_and_drawn_after():
    f = late_group(10)
    assert drawn(f, 0) == [] and len(drawn(f, 10)) == 1           # the old output
    assert dd2source.hold_late_group_keys(f) == 1
    assert len(drawn(f, 0)) == 1 and len(drawn(f, 9)) == 1 and len(drawn(f, 10)) == 1
    keys = f.blocks[0].node_keys(f.blocks[0].nodes[2])
    assert [k.time for k in keys] == [0, 10, 14] and keys[0].cell == 0 and keys[0].flags == 0
    assert f.blocks[0].transforms[keys[0].xform].sx == 100         # neutral: the children are not moved
    assert drawn(f, 0)[0].quad.tolist() == [[0, 0], [16, 0], [16, 16], [0, 16]]


def test_nothing_else_changes_and_it_is_idempotent():
    f = late_group(0)                                              # first key at 0: nothing to do
    before = copy.deepcopy(f.blocks[0].keys), [vars(n).copy() for n in f.blocks[0].nodes]
    assert dd2source.hold_late_group_keys(f) == 0
    assert (f.blocks[0].keys, [vars(n) for n in f.blocks[0].nodes]) == before
    g = late_group(10)
    dd2source.hold_late_group_keys(g)
    assert dd2source.hold_late_group_keys(g) == 0


def test_a_late_group_with_nothing_drawn_below_is_left_alone():
    f = late_group(10)
    f.blocks[0].keys[3].cell = 0
    assert dd2source.hold_late_group_keys(f) == 0


def test_the_animation_root_is_never_touched():
    f = late_group(10)
    f.blocks[0].keys[0].time = 3                                   # a late control key
    dd2source.hold_late_group_keys(f)
    assert [k.time for k in f.blocks[0].node_keys(f.blocks[0].nodes[0])] == [3]


@pytest.mark.skipif(not (INSTALLED / "DD2_Unique_570").is_dir(), reason="installed DD2 packs not present")
def test_plume_7001_shows_its_sword_from_tick_0():
    path = INSTALLED / "DD2_Unique_570/files/Anime/ANM_HI_JP.dat"
    sprite = int(json.loads((INSTALLED / "DD2_Unique_570/patches/db/char.dat.json").read_text())["added"][0]["sprite_id"])
    f = anm.load(str(path / f"anm{sprite:05d}.lzs"))
    page10 = lambda t: [i for i in anm.evaluate(f, ("id", 7001), t, nested=True, game=True) if i.cell.w and i.cell.tex == 10]
    if page10(0):
        pytest.skip("installed bank already carries the fix")
    assert page10(0) == [] and page10(6) == []                     # the old bank: body only
    assert dd2source.hold_late_group_keys(f) == 1
    assert len(page10(0)) == 1 and len(page10(6)) == 1             # the sword (cell 388, 56x192)
    assert [(i.cell.w, i.cell.h) for i in page10(0)] == [(56, 192)]


# ---- stand ground under a scale node (640) ----------------------------------------------------------------
from unittest import mock                                                              # noqa: E402
from d5lib import standground                                                         # noqa: E402


def scaled_stand():
    """root control > 40 % scale node > drawing node (the shape of DD2_Unique_640's stand 1/7)."""
    b = anm.AnmBlock(683)
    b.animations = [anm.Animation(1, 0)]
    b.nodes = [anm.Node(0, 0, 0, 0, 0, 0, 0, 1, 1, -1), anm.Node(0, 0, 0, 0, 0, 0, 1, 1, 2, -1),
               anm.Node(0, 0, 0, 0, 0, 0, 2, 1, -1, -1)]
    b.cells = [anm.Cell(0, 0, 0, 0, 0, 0, 0, 0, 0), anm.Cell(0, 0, 0, 0, 0, 0, 40, 60, 0)]
    b.keys = [anm.Key(0, 5, 0, 0, 0, 0), anm.Key(0, 0, 0, 1, 0, 0), anm.Key(0, 0, 1, 2, 0, 0)]
    b.transforms = [anm.Transform(0, 0, 0, 0, 100, 100, 0), anm.Transform(0, 0, 0, 0, 40, 40, 0),
                    anm.Transform(22, -150, 0, 0, 100, 100, 0)]
    return anm.AnmFile([b], [], [])


def _shift(parent_scale):
    sprite, template = scaled_stand(), anm.AnmFile([scaled_stand().blocks[0]], [], [])
    grounds = {id(sprite.blocks[0]): 15, id(template.blocks[0]): 8}
    with mock.patch.object(standground, "_ground", lambda f, a: grounds[id(f.blocks[0])] if f is sprite else 8):
        done = standground.normalize_stand_ground(sprite, template, animations=(1,), parent_scale=parent_scale)
    b = sprite.blocks[0]
    return done, b.transforms[b.keys[2].xform].y


def test_stand_shift_is_in_pixels_under_a_scale_node():
    done, y = _shift(True)
    assert done[1]["dy"] == -7 and y == -150 + round(-7 / 0.4)       # -168 units * 0.4 = -7.2 px
    assert abs((y + 150) * 0.4 - (-7)) <= 0.21


def test_default_shift_is_unchanged_for_every_other_importer():
    done, y = _shift(False)
    assert y == -157                                                   # the old rule: 7 units = 2.8 px


GAME = Path(os.environ.get("D5_CLEAN_GAME", "/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)"))


@pytest.mark.skipif(not (INSTALLED / "DD2_Unique_640").is_dir() or not GAME.is_dir(), reason="installed pack or clean D5 not present")
def test_640_stand_lands_on_the_donor_ground_after_the_fix():
    from d5lib import gamefs, sprites
    path = INSTALLED / "DD2_Unique_640/files/Anime/ANM_HI_JP.dat"
    sprite_id = int(json.loads((INSTALLED / "DD2_Unique_640/patches/db/char.dat.json").read_text())["added"][0]["sprite_id"])
    f = anm.load(str(path / f"anm{sprite_id:05d}.lzs"))
    fs = gamefs.GameFS(str(GAME))
    donor = anm.parse(fs.read(sprites.sprite_vpath(fs, 2020, "EN")))
    ref = {a: standground._ground(donor, a) for a in (1, 7)}
    before = {a: standground._ground(f, a) - ref[a] for a in (1, 7)}
    if all(abs(v) <= 1 for v in before.values()):
        pytest.skip("installed bank already on the donor ground")
    assert max(abs(v) for v in before.values()) >= 3                   # the old output: 3..6 px low
    standground.normalize_stand_ground(f, donor, parent_scale=True)
    after = {a: standground._ground(f, a) - ref[a] for a in (1, 7)}
    assert all(abs(v) <= 1 for v in after.values()), (before, after)
