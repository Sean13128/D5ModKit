"""DRPGPIC1: monster-route pose pairing from the source's own clips (role files in d5lib/data/monster_roles_src).

Offline, no game data: the shipped role files are checked for shape, the generator's place rule on synthetic pieces, the
option plumbing and that the old path is unchanged when the option is off."""
import importlib.util
import json
import os
from pathlib import Path

import numpy as np

from d5lib import importcore, monstermap

KIT = Path(__file__).resolve().parents[1]
SRC_DIR = KIT / "d5lib" / "data" / "monster_roles_src"


def _gen():
    spec = importlib.util.spec_from_file_location("drpg_monster_roles", KIT / "tools/drpg_monster_roles.py")
    G = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(G)
    return G


def test_source_role_files_are_separate_from_the_default_ones():
    assert monstermap.source_role_path(20104) != monstermap.role_path(20104)
    assert monstermap.source_role_path(20104).endswith("monster_roles_src/20104.json")


def test_every_shipped_source_role_file_is_a_complete_table():
    files = sorted(SRC_DIR.glob("*.json"))
    assert len(files) >= 41
    for p in files:
        doc = json.loads(p.read_text())
        roles = monstermap.load_roles(str(p))
        for sheet in ("back", "wait_back"):          # grid, or a table read from the back_* clips with the grid fill
            assert roles[sheet] == "grid" or (isinstance(roles[sheet], dict) and roles.get(sheet + "_fill") == "grid"), p.name
        front = doc["front"]
        # every role the comparator judges (walk, hit, cast = jump, attack, idle, stand) is tied to a drawing
        assert doc["wait_front"].get("idle") and "stand" in doc["wait_front"], p.name
        for role in ("hit", "crouch", "jump", "attack", "walk"):
            assert front.get(role) or doc["wait_front"].get(role), (p.name, role)


def test_role_file_names_are_the_look_ids_of_monster_looks():
    for p in SRC_DIR.glob("*.json"):
        assert p.stem.isdigit() and 20000 <= int(p.stem) <= 99999


def test_tie_to_regions_uses_the_atlas_place_not_the_picture():
    G = _gen()
    img = np.zeros((10, 10, 4), np.uint8)
    unit = dict(sprites={("front", "walk01"): img, ("front", "damage"): img},
                rects={("front", "walk01"): (0, 90, 50, 10), ("front", "damage"): (50, 90, 50, 10)})
    regs = {("front", "loose", 11): dict(org=(5, 0), size=(10, 10), img=img),
            ("front", "loose", 22): dict(org=(60, 0), size=(10, 10), img=img)}
    tied = G.tie_to_regions(unit, regs, {"front": 100})
    assert tied[("front", "walk01")] == (("front", "loose", 11), 1.0)
    assert tied[("front", "damage")] == (("front", "loose", 22), 1.0)


def test_option_is_recorded_only_when_on(tmp_path):
    (tmp_path / "mod.json").write_text("{}")
    off = importcore.record_importer_options(tmp_path, "drpg", dict(source_voices=True, drpg_monster_roles=False))
    assert "drpg_monster_roles" not in off
    on = importcore.record_importer_options(tmp_path, "drpg", dict(drpg_monster_roles=True))
    assert on["drpg_monster_roles"] is True


def test_builder_reads_the_source_role_file_only_with_the_option():
    src = (KIT / "d5lib/importers/_drpg_build.py").read_text()
    i = src.index("source_role_path")
    window = src[i - 200:i + 100]
    # DRPGMONTL1 widened the guard to source_monster (the role option or the timeline option, which implies it); the
    # default path still keeps auto_roles / role_path.
    assert "source_monster" in window
    assert "source_monster = bool(options.get('drpg_monster_roles')" in src


def test_import_game_exposes_the_option():
    assert "--drpg-monster-roles" in (KIT / "tools/import_game.py").read_text()


def _regions(sheet, cols):
    return {(sheet, "loose", c * 1000 + 1 + (1 if sheet == "back" else 0)): {} for c in cols}


def test_back_roles_the_file_names_win_and_the_rest_keeps_the_grid_pairing_only_when_asked():
    new = {**_regions("front", (1, 2, 3)), **_regions("back", (1, 2, 3))}
    base = {"front": {"walk": [1001, 2001], "hit": 3001}, "back": {"hit": 3002}, "wait_front": "grid", "wait_back": "grid"}
    plain = monstermap._resolve_roles(dict(base), new)
    assert plain["back"] == {"hit": ("back", "loose", 3002)}                  # a dict without the fill names only itself
    filled = monstermap._resolve_roles(dict(base, back_fill="grid"), new)
    assert filled["back"]["hit"] == ("back", "loose", 3002)                    # named: from the file, not the grid
    assert filled["back"]["walk"] == [("back", "loose", 1002), ("back", "loose", 2002)]    # not named: same place as the front


def test_generator_reads_both_views_and_writes_the_fill_marker():
    src = (KIT / "tools/drpg_monster_roles.py").read_text()
    assert '"back_fill"' in src or "back_fill" in src
    assert "_view_roles(\"back\"" in src and "def build_roles(uid, assetbundle, sprites_root, back=False)" in src


def test_shipped_files_with_a_back_table_carry_the_fill_marker():
    for p in SRC_DIR.glob("*.json"):
        doc = json.loads(p.read_text())
        if isinstance(doc.get("back"), dict):
            assert doc.get("back_fill") == "grid" and doc.get("wait_back_fill") == "grid", p.name
