"""Read local Unity RPG idle sprite clocks without importing game code or effects."""

import hashlib
import json
import math
import re
import struct
from pathlib import Path

from PIL import Image


def streamed_frames(words, curve_count):
    if len(words) > 1024 * 1024 or not 0 <= curve_count <= 65536:
        raise ValueError("Streamed clip exceeds bounds")
    raw = struct.pack("<" + str(len(words)) + "I", *words)
    offset, previous, frames = 0, -math.inf, []
    while offset < len(raw):
        if offset + 8 > len(raw):
            raise ValueError("Truncated stream header")
        time, count = struct.unpack_from("<fI", raw, offset)
        offset += 8
        if (
            math.isnan(time)
            or time < previous
            or count > 65536
            or offset + count * 20 > len(raw)
        ):
            raise ValueError("Invalid stream bounds")
        keys = {}
        for _ in range(count):
            index, *coefficients = struct.unpack_from("<I4f", raw, offset)
            offset += 20
            if index >= curve_count:
                # Some Unity versions have one zero pre-roll initializer outside the bank.
                if time < -1e30 and all(v == 0 for v in coefficients):
                    continue
                raise ValueError("Active streamed curve outside bank")
            if index in keys or not all(math.isfinite(v) for v in coefficients):
                raise ValueError("Invalid streamed curve")
            keys[index] = coefficients
        if math.isinf(time) and (time < 0 or keys or offset != len(raw)):
            raise ValueError("Invalid terminal stream sentinel")
        frames.append((time, keys))
        previous = time
    return frames


def sprite_timelines(clip):
    bindings = clip["m_ClipBindingConstant"]["genericBindings"]
    if any(
        b["typeID"] == 4 and not b["isPPtrCurve"] and b["attribute"] not in (1, 2, 3, 4)
        for b in bindings
    ):
        raise ValueError("Unknown transform binding width")
    widths = [
        4
        if b["typeID"] == 4 and not b["isPPtrCurve"] and b["attribute"] == 2
        else 3
        if b["typeID"] == 4 and not b["isPPtrCurve"]
        else 1
        for b in bindings
    ]
    muscle = clip["m_MuscleClip"]
    bank = muscle["m_Clip"]["data"]
    stream, dense, constants = (
        bank["m_StreamedClip"],
        bank["m_DenseClip"],
        bank["m_ConstantClip"]["data"],
    )
    expected = sum(widths) - dense["m_CurveCount"] - len(constants)
    declared = stream["curveCount"]
    pointer_count = sum(bool(b["isPPtrCurve"]) for b in bindings)
    if expected not in (declared, declared + pointer_count):
        raise ValueError("Unexplained Unity curve bank discrepancy")
    # Newer files omit PPtr bindings from the declared streamed count. The complete
    # binding/dense/constant banks establish the actual count; never use max-index guesses.
    frames = streamed_frames(stream["data"], expected)
    pointers = clip["m_ClipBindingConstant"]["pptrCurveMapping"]
    offset, timelines = 0, []
    for binding, width in zip(bindings, widths):
        if binding["isPPtrCurve"]:
            if offset < expected:
                values = [
                    (max(muscle["m_StartTime"], t), keys[offset][-1])
                    for t, keys in frames
                    if offset in keys and t <= muscle["m_StopTime"]
                ]
            elif offset >= expected + dense["m_CurveCount"]:
                index = offset - expected - dense["m_CurveCount"]
                if index >= len(constants):
                    raise ValueError("Constant pointer outside bank")
                values = [(muscle["m_StartTime"], constants[index])]
            else:
                raise ValueError("Dense sprite curves are unsupported")
            switches = []
            for time, value in values:
                if (
                    not math.isfinite(value)
                    or value != int(value)
                    or not 0 <= value < len(pointers)
                ):
                    raise ValueError("Invalid sprite pointer index")
                pointer = pointers[int(value)]
                item = {
                    "time": time,
                    "file_id": pointer["m_FileID"],
                    "path_id": str(pointer["m_PathID"]),
                }
                if switches and switches[-1]["time"] == time:
                    switches[-1] = item
                elif not switches or (
                    switches[-1]["file_id"],
                    switches[-1]["path_id"],
                ) != (item["file_id"], item["path_id"]):
                    switches.append(item)
            timelines.append(
                {"curve_index": offset, "binding": binding, "switches": switches}
            )
        offset += width
    return timelines


def _image_nodes(prefab_objects):
    """[(path, crc32 of it, plain rect)] of the prefab's nodes in draw order (Unity UI: parents before children, siblings in order);
    the rect is (anchor min, anchor max, pivot, position, size, scale, rotation) of the node and all its parents"""
    import zlib

    gos, trs = {}, {}
    for o in prefab_objects:
        if o.type.name == "GameObject":
            gos[o.path_id] = o.parse_as_dict()["m_Name"]
        elif o.type.name == "RectTransform":
            trs[o.path_id] = o.parse_as_dict()
    out = []

    def xy(v, *ks):
        return tuple(round(float(v[k]), 3) for k in ks or ("x", "y"))

    def walk(pid, path, chain):
        t = trs[pid]
        for child in t["m_Children"]:
            cp = child["m_PathID"]
            if cp not in trs:
                continue
            c = trs[cp]
            sub = (path + "/" if path else "") + gos[c["m_GameObject"]["m_PathID"]]
            rect = chain + (
                (
                    xy(c["m_AnchorMin"]), xy(c["m_AnchorMax"]), xy(c["m_Pivot"]),
                    xy(c["m_AnchoredPosition"]), xy(c["m_SizeDelta"]),
                    xy(c["m_LocalScale"]), xy(c["m_LocalRotation"], "x", "y", "z", "w"),
                ),
            )
            out.append((sub, zlib.crc32(sub.encode()) & 0xFFFFFFFF, rect))
            walk(cp, sub, rect)

    for pid, t in trs.items():
        if not t["m_Father"]["m_PathID"]:
            walk(pid, "", ())
    return out


def _held(switches, time):
    current = switches[0]
    for s in switches:
        if s["time"] <= time + 1e-6:
            current = s
    return current


def _hidden_layers(clip):
    """TECDRPG10: path hashes of the nodes the clip keeps switched off (m_IsActive 0 at every key).  Pleinair 257's wait clip switches
    the sprites of a back_parts node it never shows; 316 shows the same node.  A node switched on and off is returned apart and
    composite_layers refuses it.  -> (hidden, blinking)"""
    active = 2086281974                             # crc32("m_IsActive"), type 1 = GameObject
    binds = clip["m_ClipBindingConstant"]["genericBindings"]
    widths = [4 if b["typeID"] == 4 and not b["isPPtrCurve"] and b["attribute"] == 2
              else 3 if b["typeID"] == 4 and not b["isPPtrCurve"] else 1 for b in binds]
    bank = clip["m_MuscleClip"]["m_Clip"]["data"]
    const, dense = bank["m_ConstantClip"]["data"], bank["m_DenseClip"]
    streamed = sum(widths) - dense["m_CurveCount"] - len(const)     # order: streamed, dense, constant
    keys = {}
    for _, row in streamed_frames(bank["m_StreamedClip"]["data"], streamed):
        for curve, coef in row.items():
            keys.setdefault(curve, []).append(coef[3])
    hidden, blinking, off = set(), set(), 0
    for b, w in zip(binds, widths):
        if b["typeID"] == 1 and b["attribute"] == active and not b["isPPtrCurve"]:
            if off < streamed:
                on = {v >= 0.5 for v in keys.get(off, [])}
            elif off < streamed + dense["m_CurveCount"]:
                on = {v >= 0.5 for v in dense["m_SampleArray"][off - streamed::dense["m_CurveCount"]]}
            else:
                on = {const[off - streamed - dense["m_CurveCount"]] >= 0.5}
            if on == {False}:
                hidden.add(b["path"] & 0xFFFFFFFF)
            elif len(on) > 1:
                blinking.add(b["path"] & 0xFFFFFFFF)
        off += w
    return hidden, blinking


def _full_rect(image, sprite):
    """TECDRPG10: a tight-packed sprite's picture on its full rect (m_Rect; Unity UI draws it at its padding, textureRectOffset from
    the bottom left), so layers of different crops share one canvas; a full-rect sprite is returned as it is"""
    r, off = sprite["m_Rect"], sprite["m_RD"]["textureRectOffset"]
    size = (round(r["width"]), round(r["height"]))
    if image.size == size:
        return image
    x, y = int(off["x"]), size[1] - int(off["y"]) - image.size[1]
    if x < 0 or y < 0 or x + image.size[0] > size[0]:
        raise ValueError("Idle sprite does not fit its own rect")
    out = Image.new("RGBA", size)
    out.paste(image, (x, y))
    return out


def composite_layers(body, others, nodes, images, hidden=(), blinking=()):
    """TECDRPG6: the wait clip's picture as the client draws it: every own-atlas sprite layer (long hair, a cape) with the body,
    in the prefab's draw order -> [{"time", "name", "image"}] at every tick any layer switches, or None when the clip has only
    the body.  Only layers drawn into the body's own rect with its sprite size are supported (all the looks measured);
    anything else raises, so a look is never exported half drawn.

    body / others: sprite_timelines entries with resolved sprite names; nodes: _image_nodes; images: {name: RGBA image};
    hidden, blinking: _hidden_layers"""
    order = {h: i for i, (_, h, _) in enumerate(nodes)}
    rects = {h: r for _, h, r in nodes}
    key = lambda tl: tl["binding"]["path"] & 0xFFFFFFFF  # noqa: E731
    layers = []
    for tl in others:
        names = {s["sprite_name"] for s in tl["switches"]}
        if key(tl) in hidden:
            continue
        if not any(n in images and images[n].getbbox() for n in names):
            continue                                # only empty pictures / another atlas
        if key(tl) in blinking:
            raise ValueError("Idle layer is switched on and off")
        if not names <= set(images):
            raise ValueError("Idle layer mixes own and foreign sprites")
        if key(tl) not in rects or rects[key(tl)] != rects.get(key(body)):
            raise ValueError("Idle layer is not drawn in the body's rect")
        layers.append(tl)
    if not layers:
        return None
    stack = sorted([body] + layers, key=lambda tl: order[key(tl)])
    out = []
    for time in sorted({s["time"] for tl in stack for s in tl["switches"]}):
        names = [_held(tl["switches"], time)["sprite_name"] for tl in stack]
        if len({images[n].size for n in names}) != 1:
            raise ValueError("Idle layer has another size than the body")
        name = "__".join(names)
        if out and out[-1]["name"] == name:
            continue
        picture = images[names[0]].copy()
        for n in names[1:]:
            picture.alpha_composite(images[n])
        out.append({"time": time, "name": name, "image": picture})
    return out


def export_unit(uid, roots, destination, layers=False):
    """Export named own-atlas sprites and exact idle clocks for one local RPG unit.

    layers (TECDRPG6): draw the wait clip's other sprite layers with the body (composite_layers); off = the body only.

    Optional UnityPy is imported only here. The returned paths are relative to
    destination, making the result portable. Original clip dictionaries/hashes
    and unresolved optional effect references remain explicit evidence.
    """
    import UnityPy

    uid = int(uid)
    if uid <= 0:
        raise ValueError("Unit ID must be positive")
    roots = [Path(p) for p in roots]
    root = next(
        (
            p
            for p in roots
            if (p / f"prefabs/characters/{uid}").is_file()
            and all(
                (p / f"atlas/chara/battle/wait_{v}/{v}{uid}").is_file()
                for v in ("front", "back")
            )
        ),
        None,
    )
    if root is None:
        raise FileNotFoundError(f"No complete RPG idle source for unit {uid}")
    destination = Path(destination)
    folder = destination / str(uid)
    folder.mkdir(parents=True, exist_ok=False)
    sources, serialized = [], {}
    cache = {}

    def bundle(path):
        if path in cache:
            return cache[path]
        raw = path.read_bytes()
        env = UnityPy.load(raw)
        info = {
            "path": str(path),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
            "serialized_files": {},
            "dependencies": [],
        }
        for archive in env.files.values():
            for name, sf in getattr(archive, "files", {}).items():
                if hasattr(sf, "externals"):
                    info["serialized_files"][name] = {
                        "sprites": {
                            str(o.path_id): o.parse_as_dict()["m_Name"]
                            for o in sf.objects.values()
                            if o.type.name == "Sprite"
                        },
                        "externals": [x.path.rsplit("/", 1)[-1] for x in sf.externals],
                    }
        for obj in env.objects:
            if obj.type.name == "AssetBundle":
                info["dependencies"] = obj.parse_as_dict().get("m_Dependencies", [])
        if path.read_bytes() != raw:
            raise ValueError("RPG source changed while being read")
        sources.append(info)
        serialized.update(info["serialized_files"])
        cache[path] = (env, info)
        return env, info

    env, prefab = bundle(root / f"prefabs/characters/{uid}")
    owner = next(iter(prefab["serialized_files"]))
    dependencies = set(prefab["dependencies"]) | {
        f"atlas/chara/battle/wait_{v}/{v}{uid}" for v in ("front", "back")
    }
    for dependency in sorted(dependencies):
        path = (root / dependency).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("Unity dependency escapes the RPG source root")
        if path.is_file():
            bundle(path)
    result = {"uid": uid, "sources": sources, "facings": {}}
    body = {"name": f"RPG unit {uid}", "facings": {}}
    for view in ("front", "back"):
        atlas, _ = bundle(root / f"atlas/chara/battle/wait_{view}/{view}{uid}")
        sprites, images, canvases = {}, {}, {}
        for obj in atlas.objects:
            if obj.type.name != "Sprite":
                continue
            data = obj.parse_as_dict()
            name = data["m_Name"]
            if not re.fullmatch("[A-Za-z0-9_]+", name):
                raise ValueError("Unsafe Unity sprite name")
            image = obj.parse_as_object().image.convert("RGBA")
            png = folder / f"{view}_{name}.png"
            image.save(png)
            images[name] = image
            if layers:
                canvases[name] = _full_rect(image, data)
            sprites[name] = {
                "png": str(png.relative_to(destination)),
                "size": list(image.size),
                "sha256": hashlib.sha256(png.read_bytes()).hexdigest(),
            }
        clips = [
            o.parse_as_dict()
            for o in env.objects
            if o.type.name == "AnimationClip"
            and o.parse_as_dict()["m_Name"] == f"{view}_wait"
        ]
        if len(clips) != 1:
            raise ValueError(f"Expected one {view}_wait clip for {uid}")
        clip = clips[0]
        metadata = folder / f"{view}_wait_clip.json"
        metadata.write_text(json.dumps(clip, indent=2), encoding="utf-8")
        timelines = sprite_timelines(clip)
        externals = serialized[owner]["externals"]
        for timeline in timelines:
            for switch in timeline["switches"]:
                fid = switch["file_id"]
                target = (
                    owner
                    if fid == 0
                    else externals[fid - 1]
                    if 1 <= fid <= len(externals)
                    else None
                )
                switch["sprite_name"] = (
                    serialized.get(target, {}).get("sprites", {}).get(switch["path_id"])
                )
                switch["resolved"] = switch["sprite_name"] is not None
        candidates = []
        for timeline in timelines:
            available = [
                sprites[n]
                for n in {s["sprite_name"] for s in timeline["switches"]}
                if n in sprites
            ]
            area = (
                sum(s["size"][0] * s["size"][1] for s in available) / len(available)
                if available
                else 0
            )
            candidates.append((area, len(available), timeline))
        area, count, selected = max(candidates, key=lambda item: item[:2])
        if not count or any(
            s["sprite_name"] not in sprites for s in selected["switches"]
        ):
            raise ValueError(f"Incomplete main body timeline for {uid}/{view}")
        muscle = clip["m_MuscleClip"]
        start, stop = muscle["m_StartTime"], muscle["m_StopTime"]
        if not muscle["m_LoopTime"]:
            raise ValueError("RPG idle clip must loop")
        switches = selected["switches"]
        stacked = (
            composite_layers(
                selected, [t for t in timelines if t is not selected], _image_nodes(env.objects), canvases,
                *_hidden_layers(clip),
            )
            if layers
            else None
        )
        if stacked:
            switches = []
            for item in stacked:
                png = folder / f"{view}_{item['name']}.png"
                item["image"].save(png)
                sprites[item["name"]] = {
                    "png": str(png.relative_to(destination)),
                    "size": list(item["image"].size),
                    "sha256": hashlib.sha256(png.read_bytes()).hexdigest(),
                }
                switches.append({"time": item["time"], "sprite_name": item["name"]})
        body["facings"][view] = {
            "duration_ticks60": round((stop - start) * 60),
            "switches": [
                {
                    "ticks60": round((s["time"] - start) * 60),
                    "seconds": s["time"],
                    "sprite_name": s["sprite_name"],
                    "png": sprites[s["sprite_name"]]["png"],
                }
                for s in switches
            ],
        }
        result["facings"][view] = {
            "sprites": sprites,
            "timelines": timelines,
            "metadata": str(metadata.relative_to(destination)),
            "metadata_sha256": hashlib.sha256(metadata.read_bytes()).hexdigest(),
            "selected_body_curve": selected["curve_index"],
            "body_mean_area": area,
        }
    return body, result
