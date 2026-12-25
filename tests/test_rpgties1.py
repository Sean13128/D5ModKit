"""RPGTIES1: DRPG clip sprite ties keyed by atlas bundle/path_id (not by (role, name) across dependency atlases).

Offline, synthetic bundles stand in for UnityPy; the shipped monster timeline files are checked for the four looks that
pinned the collision class (Taro 20009, Lord Desdeath 20108, Haru 20117, ArtinaXENO 20102) and for residual nulls."""
import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from d5lib import rpgclipmap

KIT = Path(__file__).resolve().parents[1]
TL = KIT / "d5lib" / "data" / "monster_timeline_src"


def _roles():
    spec = importlib.util.spec_from_file_location("drpg_monster_roles", KIT / "tools/drpg_monster_roles.py")
    G = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(G)
    return G


class _Type:
    def __init__(self, name):
        self.name = name


class _Ext:
    def __init__(self, path):
        self.path = path


class _SF:
    def __init__(self, externals=None):
        self.externals = externals or []


class _Env:
    def __init__(self, objects):
        self.objects = objects


class _Sprite:
    def __init__(self, path_id, name, rect, image, assets_file):
        self.path_id = path_id
        self.name = name
        self.rect = rect
        self.image = image
        self.assets_file = assets_file
        self.type = _Type("Sprite")

    def parse_as_dict(self):
        x, y, w, h = self.rect
        return dict(m_Name=self.name, m_Rect=dict(x=x, y=y, width=w, height=h))

    def parse_as_object(self):
        return type("Obj", (), {"image": self.image})()


class _Tex:
    def __init__(self, height):
        self.height = height
        self.type = _Type("Texture2D")

    def parse_as_dict(self):
        return dict(m_Width=64, m_Height=self.height)


class _Bundle:
    def __init__(self, deps):
        self.deps = deps
        self.type = _Type("AssetBundle")

    def parse_as_dict(self):
        return dict(m_Dependencies=self.deps)


class _Clip:
    def __init__(self, name, timelines):
        self.name = name
        self.timelines = timelines
        self.type = _Type("AnimationClip")

    def parse_as_dict(self):
        return dict(m_Name=self.name, m_Timelines=self.timelines,
                    m_MuscleClip=dict(m_StopTime=1.0, m_StartTime=0.0, m_LoopTime=False))


def _img(color):
    a = np.zeros((2, 2, 4), np.uint8)
    a[..., :] = color
    return Image.fromarray(a)


def test_load_unit_keys_sprites_by_bundle_and_path_id(monkeypatch, tmp_path):
    root = tmp_path / "assetbundle"
    for rel in ("prefabs/characters/20009", "atlas/chara/battle/front/front20009",
                "atlas/chara/battle/front/front30001"):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"")
    own_sf, dep_sf, pref_sf = _SF(), _SF(), _SF([_Ext("archive:/x/CAB-OWN"), _Ext("archive:/x/CAB-DEP")])
    own = _Env([_Tex(1024),
                _Sprite(123, "stand", (0, 0, 20, 20), _img((255, 255, 255, 255)), own_sf),
                _Sprite(124, "magic", (20, 0, 20, 20), _img((200, 200, 200, 255)), own_sf)])
    dep = _Env([_Tex(512),
                _Sprite(-456, "stand", (100, 100, 10, 10), _img((255, 0, 0, 255)), dep_sf),
                _Sprite(-457, "magic", (120, 100, 10, 10), _img((0, 255, 0, 255)), dep_sf)])
    prefab = _Env([
        _Bundle(["atlas/chara/battle/front/front30001"]),
        _Clip("front_wait", [dict(switches=[dict(file_id=1, path_id="123", time=0.0),
                                             dict(file_id=2, path_id="-456", time=0.1)])]),
        _Clip("front_walk", [dict(switches=[dict(file_id=2, path_id="-457", time=0.0)])]),
    ])

    def fake_sprites(path):
        name = path.name
        if name == "20009":
            return prefab, {"CAB-PREF": pref_sf}
        if name == "front20009":
            return own, {"CAB-OWN": own_sf}
        return dep, {"CAB-DEP": dep_sf}

    monkeypatch.setattr(rpgclipmap, "_bundle_sprites", fake_sprites)
    monkeypatch.setattr(rpgclipmap.rpgclips, "sprite_timelines", lambda clip: clip["m_Timelines"])
    unit = rpgclipmap.load_unit(20009, root)

    own_stand = ("front", "stand", "atlas/chara/battle/front/front20009", 123)
    dep_stand = ("front", "stand", "atlas/chara/battle/front/front30001", -456)
    assert unit["rects"][own_stand] == (0, 0, 20, 20)
    assert unit["rects"][dep_stand] == (100, 100, 10, 10)          # the dependency rect did not overwrite the own one
    assert unit["sprite_info"][own_stand]["own"] is True
    assert unit["sprite_info"][own_stand]["sheet_height"] == 1024
    assert unit["sprite_info"][dep_stand]["own"] is False
    assert unit["sprite_info"][dep_stand]["sheet_height"] == 512
    assert unit["own_keys"][("front", "stand")] == own_stand
    assert rpgclipmap.clip_names(unit, "front_wait") == [own_stand, dep_stand]   # both sprites remain distinct
    dep_magic = ("front", "magic", "atlas/chara/battle/front/front30001", -457)
    own_magic = ("front", "magic", "atlas/chara/battle/front/front20009", 124)
    assert dep_magic in unit["sprites"] and own_magic not in unit["sprites"]
    assert own_magic in unit["extra_sprites"]                      # own namesake loaded for the dep sprite's tie


def test_tie_uses_own_rect_and_own_namesake_not_a_dependency_rect():
    G = _roles()
    white = np.full((10, 10, 4), 255, np.uint8)
    blue = np.zeros((10, 10, 4), np.uint8)
    blue[..., 2] = 255
    blue[..., 3] = 255
    red = np.zeros((10, 10, 4), np.uint8)
    red[..., 0] = 255
    red[..., 3] = 255
    own_key = ("front", "stand", "front/front20009", 1)
    dep_key = ("front", "stand", "front/front30001", 2)
    lone_key = ("front", "other", "front/front30001", 3)
    unit = dict(
        sprites={own_key: white, dep_key: red, lone_key: red},
        rects={own_key: (0, 90, 10, 10), dep_key: (0, 90, 10, 10), lone_key: (0, 0, 60, 100)},
        sprite_info={own_key: dict(own=True, sheet_height=100), dep_key: dict(own=False, sheet_height=100),
                     lone_key: dict(own=False, sheet_height=100)},
        own_keys={("front", "stand"): own_key},
        extra_sprites={})
    regs = {("front", "loose", 11): dict(org=(0, 0), size=(10, 10), img=white),
            ("front", "loose", 22): dict(org=(50, 0), size=(10, 10), img=blue)}
    tied = G.tie_to_regions(unit, regs, {"front": 100})
    assert tied[own_key] == (("front", "loose", 11), 1.0)
    assert tied[dep_key] == (("front", "loose", 11), 1.0)          # own namesake's rectangle, not the dep one
    # no namesake: the dependency rectangle (which overlaps region 22) is not used as a place rectangle
    assert tied[lone_key][0][2] != 22 or tied[lone_key][1] < 1.0


def _seq(look, clip):
    return json.loads((TL / f"{look}.json").read_text())["clips"][clip]["seq"]


def _regions(look, clip, name, sheet):
    return {e[2] for e in _seq(look, clip) if e[3] == name and e[1] == sheet}


def test_shipped_timelines_resolve_the_dependency_collision_looks():
    # Taro 20009 back stand: own rect (173,337,170,170) -> region 31076, not back30001's 53055
    assert 31076 in _regions(20009, "back_attack", "stand", "back")
    assert 31076 in _regions(20009, "back_magic_start", "stand", "back")
    assert 53055 not in _regions(20009, "back_magic_start", "stand", "back")
    # Lord Desdeath 20108 front magic03: own rect -> region 22048, not front20093's 93119
    assert 22048 in _regions(20108, "front_magic_start", "magic03", "front")
    assert 22048 in _regions(20108, "front_magic_end", "magic03", "front")
    assert 93119 not in _regions(20108, "front_magic_end", "magic03", "front")
    assert 22016 in _regions(20108, "front_magic_start", "stand", "front")
    # Haru 20117 back magic01: own rect -> region 36015, not back20118's 64014; squat no longer takes magic's region
    assert 36015 in _regions(20117, "back_magic_start", "magic01", "back")
    assert 36015 in _regions(20117, "back_magic_end", "magic01", "back")
    assert 64014 not in _regions(20117, "back_magic_start", "magic01", "back")
    assert 21015 in _regions(20117, "back_magic_start", "squat", "back")
    # ArtinaXENO 20102: no null entries; magic03/06 resolve instead of holding
    clips = json.loads((TL / "20102.json").read_text())["clips"]
    assert all(e[1] is not None for c in clips.values() for e in c["seq"])
    assert 146081 in _regions(20102, "front_magic_start", "magic03", "front")
    assert 89133 in _regions(20102, "front_magic_start", "magic06", "front")
    assert 143082 in _regions(20102, "back_magic_start", "magic03", "back")
    assert 85134 in _regions(20102, "back_magic_start", "magic06", "back")
    assert _seq(20102, "back_damage") == [[0, "back", 105017, "damage"]]


def test_shipped_timelines_leave_only_the_other_view_nulls():
    # residual null entries are clip sprites on the other view's sheet (pre-existing view rule), not collision holds
    expect = {"20011": 2, "20012": 2, "20031": 2, "20037": 2, "20048": 1, "20075": 2, "20078": 1, "20117": 2, "20118": 2}
    got = {}
    for p in sorted(TL.glob("*.json")):
        clips = json.loads(p.read_text())["clips"]
        n = sum(1 for c in clips.values() for e in c["seq"] if e[1] is None)
        if n:
            got[p.stem] = n
    assert got == expect
