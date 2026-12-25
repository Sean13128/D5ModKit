"""DRPGHOVER1: flying looks (Tink, Tink XENO, Surtr) keep their source hover on the D5 monster template.

Offline, no game data: the shipped hover table is checked for shape and source, the offset math and the cell-raise pass
are exercised on synthetic cells, and the D5 flyer flag (move_type 1) is shown to be reachable from the table."""
import json
from pathlib import Path

from d5lib import monstermap

KIT = Path(__file__).resolve().parents[1]
HOVER = KIT / "d5lib" / "data" / "drpg_hover.json"
ROLES = {"stand", "idle", "hit", "walk", "attack", "crouch", "jump"}
LOOKS = {"20011", "20012", "20037", "20087"}


def _doc():
    return json.loads(HOVER.read_text())


def test_hover_table_is_shipped_and_names_the_flyers():
    doc = _doc()
    assert LOOKS <= set(doc["looks"])
    assert doc["_template"] == 2010          # the only monster template the DRPG importer builds on
    for look, views in doc["looks"].items():
        assert {"front", "back"} <= set(views), look
        for view in ("front", "back"):
            feet = views[view]
            assert set(feet) <= ROLES, (look, view)
            assert {"stand", "idle", "hit", "walk", "attack"} <= set(feet), (look, view)
            assert all(isinstance(v, int) for v in feet.values()), (look, view)
        assert set(views.get("cast") or {}) == {"front", "back"}, look   # measured, not applied


def test_template_feet_cover_every_shipped_role():
    doc = _doc()
    feet = doc["_template_feet"]
    for view in ("front", "back"):
        for look, views in doc["looks"].items():
            for role in views[view]:
                assert role in feet[view], (look, view, role)


def test_flyers_are_the_three_looks_and_others_are_not():
    for look in LOOKS:
        assert monstermap.is_flyer(look)
    assert not monstermap.is_flyer(20104)     # a grounded monster look (Amagi)
    assert monstermap.hover_for(20104) is None


def test_hover_is_source_height_minus_template_feet():
    doc = _doc()
    for look, views in doc["looks"].items():
        got = monstermap.hover_for(look)
        for view in ("front", "back"):
            for role, value in views[view].items():
                assert got[view][role] == value - doc["_template_feet"][view][role], (look, view, role)


def test_hover_carries_the_measured_values():
    # stand: the 8 stage rows of DRPGGROUND1 (Tink -59/-31, Tink XENO -30/-22, Surtr -7/-6), minus template 4/1
    assert monstermap.hover_for(20011)["front"]["stand"] == -63
    assert monstermap.hover_for(20011)["back"]["stand"] == -32
    assert monstermap.hover_for(20037)["front"]["stand"] == -34
    assert monstermap.hover_for(20037)["back"]["stand"] == -23
    assert monstermap.hover_for(20087)["front"]["stand"] == -11
    assert monstermap.hover_for(20087)["back"]["stand"] == -7
    # hurt: the pack's 0/7 goes to the source body (-74/-68 Tink, -5/-12 Surtr)
    assert monstermap.hover_for(20011)["front"]["hit"] == -74
    assert monstermap.hover_for(20011)["back"]["hit"] == -75
    assert monstermap.hover_for(20087)["back"]["hit"] == -19
    # Surtr walks on the ground in the source (+7/+9): its walk goes DOWN, not up
    assert monstermap.hover_for(20087)["front"]["walk"] == 3
    assert monstermap.hover_for(20087)["back"]["walk"] == 6
    # the cast is measured, not applied (a moving pose one cell placement cannot carry)
    assert "jump" not in monstermap.hover_for(20011)["front"]
    assert "cast" in _doc()["looks"]["20011"]


def test_raise_cells_moves_template_cells_by_role_and_skips_synth_and_roleless():
    hover = monstermap.hover_for(20011)
    # template cells: (sheet, LOOSE, n) region keys exactly as twin_data / _key produce them
    pl = {1: {"region": ("front", "x", 11)}, 2: {"region": ("front", "x", 12)},
          3: {"region": ("back", "x", 13)}}      # 1 stand front, 2 stand back, 3 stand front again
    troles = {monstermap._key(pl[1]["region"]): [("f", "stand", 0)],
              monstermap._key(pl[2]["region"]): [("b", "stand", 0)],
              monstermap._key(pl[3]["region"]): []}
    matches = {1: {"dx": 0, "dy": 5}, 2: {"dx": 0, "dy": 2}, 3: {"dx": 0, "dy": 5},
               100000: {"dx": 0, "dy": 9}}     # 100000 is a timeline synth cell, not in pl
    raised = monstermap.raise_cells(matches, pl, troles, hover)
    assert matches[1]["dy"] == 5 + (-63)        # stand front raised 63 px (dy is image y down: add a negative delta)
    assert matches[2]["dy"] == 2 + (-32)        # stand back raised 32 px
    assert matches[3]["dy"] == 5                # roleless cell untouched
    assert matches[100000]["dy"] == 9           # synth cell untouched (the timeline raised it itself)
    assert raised == {"stand": 2}


def test_timeline_role_map_covers_every_monster_timeline_motion():
    for aid in monstermap.MONSTER_TIMELINE_CLIPS:
        assert aid in monstermap.TIMELINE_ROLE
        assert monstermap.TIMELINE_ROLE[aid] in ROLES
