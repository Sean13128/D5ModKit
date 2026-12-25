#!/usr/bin/env python3
"""DRPGHUM1: a humanoid timeline file (d5lib/data/humanoid_timeline_src/<look>.json) read from the source's own AnimationClips.

The humanoid route (`drpgmap.build`) plays Disgaea 5's own motion timeline: every cell of the template's walk, jump, cast and
weapon attacks is replaced by the unit's drawing of the same pose.  The source plays its own sequence: which drawing at which
tick (front_sword_atk is stand, squat, dash, squat, stand, attack_sword02, 03, 04, squat, walk01, squat, stand over 106
ticks; D5's sword attack is 7 steps over 46).  This tool writes each clip's main body timeline as (second, sheet, slot name,
slot position), the slot being the drpg slot (d5lib/data/drpg_slots*.json) the sprite sits in, found by atlas place (a sprite's
rectangle centre inside a slot box; Unity rectangles count y from the bottom).  A sprite that sits in no slot of its name is
written with a null slot (hand overlays; the build holds the previous drawing).

  PYTHONPATH=<UnityPy folder> python tools/drpg_humanoid_timeline.py --assetbundle <.../files/assetbundle> --uid 339 [--out FILE]
  ... --all-from looks.json   (one file per look into d5lib/data/humanoid_timeline_src)
"""
import argparse
import json
import re
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))

CLIPS = ("walk", "jump", "magic_start", "magic_end", "fist_atk", "sword_atk", "spear_atk", "arrow_atk", "gun_atk", "ax_atk",
         "wand_atk")     # wand_atk: the staff attack 2061/2067 (TECDRPG2)
OUT_DIR = KIT / "d5lib" / "data" / "humanoid_timeline_src"
LAYOUTS = ("drpg_slots.json", "drpg_slots_b.json")


def _slots():
    return [json.loads((KIT / "d5lib" / "data" / f).read_text()) for f in LAYOUTS]


def atlas_sizes(root, uid):
    from d5lib import rpgclipmap
    out = {}
    for role in ("front", "back"):
        p = Path(root) / f"atlas/chara/battle/{role}/{role}{int(uid)}"
        if not p.is_file():
            continue
        env, _ = rpgclipmap._bundle_sprites(p)
        for o in env.objects:
            if o.type.name == "Texture2D":
                d = o.parse_as_dict()
                out[role] = (d["m_Width"], d["m_Height"])
                break
    return out


def slot_of(role, name, rect, size, layouts):
    """(slot name, position) of the sprite or None: the slot box holding the rectangle's centre whose name is the sprite's name
    without its number"""
    base = re.sub(r"\d+$", "", name)
    x, y, w, h = rect
    cx, cy = x + w / 2, size[1] - (y + h / 2)
    for lay in layouts:
        for s in lay.get(role, []):
            if s.get("x") is None or s["name"] != base:
                continue
            if s["x"] <= cx < s["x"] + s["w"] and s["y"] <= cy < s["y"] + s["h"]:
                return [s["name"], s["pos"]]
    return None


def timeline(root, uid):
    from d5lib import rpgclipmap
    unit = rpgclipmap.load_unit(int(uid), root)
    sizes = atlas_sizes(root, uid)
    layouts = _slots()
    info = unit.get("sprite_info") or {}
    own_keys = unit.get("own_keys") or {}
    clips = {}
    for view in ("front", "back"):
        for c in CLIPS:
            name = f"{view}_{c}"
            clip = unit["clips"].get(name)
            if not clip or clip["main"] is None:
                continue
            seq, prev = [], None
            for t, key in clip["timelines"][clip["main"]]:
                if key is None or key[0] != view:
                    slot = None
                else:
                    # a sprite drawn from a dependency atlas has no slot position on this look's sheet: use the
                    # look's own namesake when it has one (RPGTIES1)
                    target = key
                    meta = info.get(key)
                    if meta is not None and not meta.get("own", True):
                        target = own_keys.get((key[0], key[1]), key)
                    slot = slot_of(view, key[1], unit["rects"][target], sizes[view], layouts)
                entry = [round(float(t), 4), view, slot[0] if slot else None, slot[1] if slot else None, key[1] if key else None]
                if prev is not None and entry[2:4] == prev[2:4]:
                    continue
                seq.append(entry)
                prev = entry
            clips[name] = dict(stop=round(float(clip["stop"]), 4), loop=bool(clip["loop"]), seq=seq)
    return dict(_about=f"read from the source clips of DRPG look {int(uid)} (tools/drpg_humanoid_timeline.py, DRPGHUM1): "
                       "[second, sheet, slot name, slot position, sprite name]; a null slot = a sprite outside every slot of its name",
                clips=clips)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--assetbundle", required=True)
    ap.add_argument("--uid", type=int)
    ap.add_argument("--uids", type=Path, help="JSON list of look ids")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    uids = [a.uid] if a.uid else json.loads(a.uids.read_text())
    bad = []
    for uid in uids:
        try:
            doc = timeline(a.assetbundle, uid)
        except Exception as e:                      # a look with no prefab / atlas in the bundle
            bad.append((uid, repr(e)[:120]))
            continue
        out = a.out if (a.out and a.uid) else OUT_DIR / f"{uid}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists():        # TECDRPG2: a look's measured placement (drpg_humanoid_offsets.py --per-look) is kept
            old = json.loads(out.read_text())
            if "offsets" in old:
                doc["offsets"] = old["offsets"]
        out.write_text(json.dumps(doc, indent=1) + "\n")
    for b in bad:
        print("FAILED", *b, file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
