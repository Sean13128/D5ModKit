"""DRPGFIELDS1: which atlas drawing each Disgaea RPG AnimationClip shows (read-only; UnityPy only here).

`rpgclips` reads the wait clip of a unit.  This reads every clip of the unit's prefab and resolves each sprite switch to the
sprite's name and picture in the unit's four battle atlases (front, back, wait_front, wait_back), so a monster-route
body's poses can be tied to the source's own clip names (front_wait, front_walk, front_damage, front_attack,
front_magic_start ...).  Used by `tools/drpg_source_audit.py` (monster role pairing) and the role-table builder.
UnityPy is imported lazily; nothing is written.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from . import rpgclips

ATLAS_ROLES = ("front", "back", "wait_front", "wait_back")


def _bundle_sprites(path):
    import UnityPy
    env = UnityPy.load(Path(path).read_bytes())
    files = {}
    for archive in env.files.values():
        for name, sf in getattr(archive, "files", {}).items():
            if hasattr(sf, "externals"):
                files[name] = sf
    return env, files


def _atlas_objects(path):
    """(env, files, height, sprites): the bundle's sprite objects keyed by CAB and path_id, and its texture height."""
    env, files = _bundle_sprites(path)
    by_cab = {}
    for obj in env.objects:
        if obj.type.name != "Sprite":
            continue
        data = obj.parse_as_dict()
        cab = next((c for c, sf in files.items() if obj.assets_file is sf), None)
        if cab is None and len(files) == 1:
            cab = next(iter(files))
        if cab in files:
            by_cab.setdefault(cab, {})[str(obj.path_id)] = (data["m_Name"], obj)
    height = None
    for obj in env.objects:
        if obj.type.name == "Texture2D":
            height = int(obj.parse_as_dict()["m_Height"])
            break
    return env, files, height, by_cab


def load_unit(uid, root):
    """{'clips': {name: {'stop': s, 'loop': bool, 'timelines': [[(time, key)...]...], 'main': i}},
        'sprites': {key: RGBA ndarray}, 'rects': {key: (x, y, w, h) in the atlas, y from the bottom},
        'sprite_info': {key: {'role', 'name', 'bundle', 'path_id', 'sheet_height', 'own'}},
        'own_keys': {(role, name): key}} for look ``uid``; ``root`` = the client's ``assetbundle`` folder.

    A sprite key is ``(role, name, bundle, path_id)``: a dependency atlas's sprite that happens to share a name with one
    of the unit's own sprites is a different sprite, with its own rectangle and sheet height (RPGTIES1).  ``bundle`` is
    the atlas bundle path inside ``root`` (for example ``atlas/chara/battle/back/back20009``)."""
    root = Path(root)
    prefab, pfiles = _bundle_sprites(root / f"prefabs/characters/{int(uid)}")
    by_cab, bundle_meta = {}, {}
    loaded = set()

    def add_atlas(rel, role, own):
        env, files, height, sp = _atlas_objects(root / rel)
        for cab, sprites in sp.items():
            by_cab[cab] = (rel, role, own, sprites)
        for cab in files:
            by_cab.setdefault(cab, (rel, role, own, {}))
        bundle_meta[rel] = dict(role=role, own=own, height=height)
        loaded.add(rel)

    for role in ATLAS_ROLES:
        stem = "back" if role.endswith("back") else "front"
        rel = f"atlas/chara/battle/{role}/{stem}{int(uid)}"
        if (root / rel).is_file():
            add_atlas(rel, role, True)
    # a look can draw from another look's atlas (the prefab's AssetBundle lists its dependencies): load those as well
    deps = []
    for obj in prefab.objects:
        if obj.type.name == "AssetBundle":
            deps = obj.parse_as_dict().get("m_Dependencies", [])
    for dep in deps:
        parts = dep.split("/")
        if dep in loaded or len(parts) < 5 or parts[:3] != ["atlas", "chara", "battle"] or parts[3] not in ATLAS_ROLES:
            continue
        p = (root / dep).resolve()
        if not p.is_file() or not p.is_relative_to(root.resolve()):
            continue
        add_atlas(dep, parts[3], False)
    owner = next(iter(pfiles))
    externals = [x.path.rsplit("/", 1)[-1] for x in pfiles[owner].externals]
    sprites, clips, rects, sprite_info, own_keys, objs = {}, {}, {}, {}, {}, {}
    for _cab, (rel, role, own, sp) in by_cab.items():
        meta = bundle_meta[rel]
        for pid, (name, obj) in sp.items():
            r = obj.parse_as_dict()["m_Rect"]
            key = (role, name, rel, int(pid))
            rects[key] = (round(r["x"]), round(r["y"]), round(r["width"]), round(r["height"]))
            sprite_info[key] = dict(role=role, name=name, bundle=rel, path_id=int(pid),
                                    sheet_height=meta["height"], own=own)
            objs[key] = obj
            if own:
                own_keys.setdefault((role, name), key)
    extra_sprites = {}
    for obj in prefab.objects:
        if obj.type.name != "AnimationClip":
            continue
        clip = obj.parse_as_dict()
        try:
            tls = rpgclips.sprite_timelines(clip)
        except ValueError:
            tls = []
        mus = clip["m_MuscleClip"]
        lines = []
        for tl in tls:
            seq = []
            for sw in tl["switches"]:
                fid = sw["file_id"]
                cab = owner if fid == 0 else externals[fid - 1] if 1 <= fid <= len(externals) else None
                hit = by_cab.get(cab)
                ent = hit[3].get(str(sw["path_id"])) if hit else None
                if ent is None:
                    seq.append((sw["time"], None))
                    continue
                key = (hit[1], ent[0], hit[0], int(sw["path_id"]))
                if key not in sprites:
                    sprites[key] = np.asarray(ent[1].parse_as_object().image.convert("RGBA"))
                if not hit[2]:
                    twin = own_keys.get((hit[1], ent[0]))
                    if twin is not None and twin not in sprites and twin not in extra_sprites:
                        extra_sprites[twin] = np.asarray(objs[twin].parse_as_object().image.convert("RGBA"))
                seq.append((sw["time"], key))
            lines.append(seq)
        clips[clip["m_Name"]] = dict(stop=mus["m_StopTime"] - mus["m_StartTime"], loop=bool(mus["m_LoopTime"]),
                                     timelines=lines, main=None)
    for c in clips.values():
        areas = [(np.mean([sprites[k].shape[0] * sprites[k].shape[1] for _, k in tl if k]) if any(k for _, k in tl) else 0, len(tl), i)
                 for i, tl in enumerate(c["timelines"])]
        c["main"] = max(areas)[2] if areas else None
    return dict(clips=clips, sprites=sprites, rects=rects, sprite_info=sprite_info, own_keys=own_keys,
                extra_sprites=extra_sprites)


def clip_names(unit, name):
    """the sprite keys the main body timeline of clip ``name`` shows, in time order, without repeats of the same switch"""
    c = unit["clips"].get(name)
    if not c or c["main"] is None:
        return []
    return [k for _, k in c["timelines"][c["main"]] if k]


def signature(img, size=48):
    """(alpha mask, RGB) of an RGBA picture trimmed to its drawing, scaled into a size x size box, bottom-centred"""
    from PIL import Image
    a = img[..., 3] > 0
    mask = np.zeros((size, size), bool)
    rgb = np.zeros((size, size, 3), np.float32)
    if not a.any():
        return mask, rgb
    ys, xs = np.where(a)
    sl = (slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1))
    h, w = a[sl].shape
    f = size / max(h, w)
    nw, nh = max(1, round(w * f)), max(1, round(h * f))
    # colour is taken from straight RGB under the mask (fully transparent texels carry no colour)
    rgba = Image.fromarray(np.ascontiguousarray(img[sl]))
    small = np.asarray(rgba.resize((nw, nh), Image.BILINEAR), np.uint8)
    x0 = (size - nw) // 2
    mask[size - nh:, x0:x0 + nw] = small[..., 3] > 127
    rgb[size - nh:, x0:x0 + nw] = small[..., :3]
    return mask, rgb


def silhouette(img, size=48):
    return signature(img, size)[0]


def best_sprites(img, sprites, roles=("front", "wait_front"), tol=0.02, _cache={}):
    """(keys, score): the unit's sprites that match the picture best (every one within ``tol`` of the best score), among the
    given atlas roles.  score = outline IoU minus the mean colour error under the common outline (0..1): two sprites with
    the same outline and the same colours cannot be told apart by picture alone"""
    sm, sc = signature(img)
    scores = []
    for key, im in sprites.items():
        if key[0] not in roles:
            continue
        ck = (id(im), im.shape)
        if ck not in _cache:
            _cache[ck] = signature(im)
        tm, tc = _cache[ck]
        inter = sm & tm
        iou = float(inter.sum() / max(1, (sm | tm).sum()))
        err = float(np.abs(sc[inter] - tc[inter]).mean() / 255.0) if inter.any() else 1.0
        scores.append((iou - err, key))
    if not scores:
        return frozenset(), 0.0
    top = max(scores)[0]
    return frozenset(k for v, k in scores if v >= top - tol), top
