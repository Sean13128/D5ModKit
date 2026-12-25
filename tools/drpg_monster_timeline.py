#!/usr/bin/env python3
"""DRPGMONTL1: a monster timeline file (d5lib/data/monster_timeline_src/<look>.json) read from the source's own clips.

The monster route (`monstermap.build`) pairs the source's role drawings onto the *cells* of D5 monster template 2010 and
plays them on D5's motion lengths: the attack and cast clips are longer than the template has steps, so drawings are
dropped (Tink 10 into 6), the cast is built from magic_start only (magic_end never drawn), and the source's ticks are
thrown away (186 vs 97).  This tool writes each role clip's main body timeline as (tick, sheet, region number, sprite
name), the region number being the atlas piece `tools/drpg_monster_roles.py` ties the sprite to (by atlas place, else
picture).  `monstermap.apply_monster_timeline` then plays one key per source drawing at the source's tick, retimed to
the clip length (cast = magic_start + magic_end back to back), for walk, attack, cast and hurt.

Clips: <view>_walk, <view>_attack, <view>_magic_start, <view>_magic_end, <view>_damage, view in front/back.  A sprite
that ties to no region (or to the other view's sheet: a clip whose switch names a `front` drawing in a `back_*` clip) is
written with a null region (the build holds the previous drawing).  Sprite identity is keyed by atlas bundle and path_id
(RPGTIES1): a dependency atlas's same-named sprite does not overwrite the unit's own sprite rectangle.

  PYTHONPATH=<UnityPy folder> python tools/drpg_monster_timeline.py --assetbundle <.../files/assetbundle> \\
      --sprites <prepared folder>/drpg/sprites --uid 20077 [--out FILE]
"""
import argparse
import glob
import gzip
import json
import os
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "tools"))

CLIPS = ("walk", "attack", "magic_start", "magic_end", "damage")
OUT_DIR = KIT / "d5lib" / "data" / "monster_timeline_src"


def _tied(uid, assetbundle, sprites_root):
    """{(sheet, sprite name): region number or None} of the look, by the role tool's tie (atlas place, else picture)"""
    import importlib.util
    from PIL import Image
    from d5lib import drpg, monstermap, rpgclipmap
    spec = importlib.util.spec_from_file_location("drpg_monster_roles", KIT / "tools" / "drpg_monster_roles.py")
    rt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rt)
    unit = rpgclipmap.load_unit(int(uid), assetbundle)
    regs = monstermap.regions(int(uid), [str(sprites_root)])
    heights = {sh: Image.open(p).size[1] for sh, p in drpg.unit_sheets(int(uid), [str(sprites_root)]).items()}
    tied = rt.tie_to_regions(unit, regs, heights)
    # RPGPIECES1: the other atlas pieces inside a sprite's rectangle (a sprite drawn as several detached pieces)
    raw = monstermap.regions_with_specks(int(uid), [str(sprites_root)])
    parts = {}
    for key, (rk, score) in tied.items():
        if rk is not None and score >= 1.0:
            rest = sorted(int(r[2]) for _a, r in rt.pieces_in_rect(unit, raw, heights, key) if r != rk)
            if rest:
                parts[key] = rest
    return unit, regs, tied, rt.MATCH_MIN, parts


READER_ROOT = os.environ.get("D5_READER_ROOT", "/Volumes/Data/Projects/D5/Research/import-checklist/source-readers/drpg")
BODY_PATH, SKIP_PATHS = "chara_img", ("chara_img", "shadow")


def _reader_clip(uid, name, reader_root):
    hits = glob.glob(os.path.join(reader_root, f"DRPG_*_{int(uid)}", str(int(uid)), "clips", name + ".json.gz"))
    if not hits:
        return None
    with gzip.open(hits[0], "rt") as f:
        return json.load(f)


def _region_in_sprite(unit, key, reg, heights):
    """(dx, dy) of the atlas piece's top-left from the sprite rectangle's centre, in sprite pixels (y down), or None"""
    import importlib.util
    spec = importlib.util.spec_from_file_location("drpg_monster_roles", KIT / "tools" / "drpg_monster_roles.py")
    rt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rt)
    target, meta = rt._atlas_target(unit, key)
    rect = unit["rects"].get(target)
    if rect is None or not (meta is None or meta.get("own", True)):
        return None
    x, y, w, h = rect
    height = meta.get("sheet_height") if meta is not None else heights.get(reg[0][0])
    if height is None:
        return None
    return reg[1]["org"][0] - x - w / 2.0, reg[1]["org"][1] - (height - y - h) - h / 2.0


def extra_layers(uid, unit, regs, tied, match_min, heights, seqs, reader_root=READER_ROOT):
    """RPGBOARD1: {clip name: [layer dict]} for the own-atlas layers other than the body (a name sign: f_board / b_board).

    A layer dict is dict(path, above, seq): seq = [[tick, sheet, region number, dx, dy, rot, (ocx, ocy)]] -- the layer
    sprite's atlas piece, where the piece's top-left lies from the body drawing's atlas piece top-left (source canvas px,
    y down, rounded), the layer's rotation in degrees (counter-clockwise), and for a rotated layer the rotation centre
    (the sprite's centre) from the piece's top-left.  [tick, None, None] = the layer is not shown from there on.  The
    clip's own source sprite role picks the sheet (a back_* clip draws b_board with the FRONT atlas board).  A layer whose
    sprite has no unit atlas piece, scale other than 1 or a flip is left out (printed)."""
    out = {}
    for name in seqs:
        rc = _reader_clip(uid, name, reader_root)
        if rc is None:
            continue
        lay = {l["layer"]: l for l in rc["layers"]}
        body_draw = next((l["draw_index"] for l in rc["layers"] if l["path"] == BODY_PATH), None)
        if body_draw is None:
            continue
        per = {}
        for fi, fr in enumerate(rc["frames"]):
            rows = {lay[r[0]]["path"]: r for r in fr}
            body = rows.get(BODY_PATH)
            for r in fr:
                path = lay[r[0]]["path"]
                if path in SKIP_PATHS:
                    continue
                sp = rc["sprites"][r[1]]
                if sp.get("chara_image") or not (r[10][3] > 0.01) or not (r[9][0] * r[9][1] > 0):
                    continue
                key = unit["own_keys"].get((sp["render_role"], sp["render_sprite"]))
                tk = tied.get(key) if key is not None else None
                if tk is None or tk[0] is None or tk[1] < match_min:
                    per.setdefault(path, {})[fi] = None
                    continue
                if tuple(r[6]) != (1.0, 1.0) or list(r[8]) != [0, 0]:
                    print(f"  {uid} {name}: layer {path} scaled/flipped, left out", file=sys.stderr)
                    continue
                if body is None:
                    continue
                bsp = rc["sprites"][body[1]]
                bkey = unit["own_keys"].get((bsp["render_role"], bsp["render_sprite"]))
                btk = tied.get(bkey) if bkey is not None else None
                if btk is None or btk[0] is None or btk[1] < match_min:
                    continue
                pc = _region_in_sprite(unit, key, (tk[0], regs[tk[0]]), heights)
                bc = _region_in_sprite(unit, bkey, (btk[0], regs[btk[0]]), heights)
                if pc is None or bc is None:
                    continue
                # canvas px, y down: sprite centre = world position
                dx = (r[5][0] - body[5][0]) + pc[0] - bc[0]
                dy = -(r[5][1] - body[5][1]) + pc[1] - bc[1]
                ent = [int(round(dx)), int(round(dy)), round(float(r[7]), 1)]
                per.setdefault(path, {})[fi] = (tk[0][0], int(tk[0][2]), ent, (round(-pc[0], 1), round(-pc[1], 1)),
                                                lay_above(rc, path, body_draw))
        layers = []
        for path, frames in per.items():
            seq, prev, above = [], "start", False
            for fi in range(len(rc["frames"])):
                v = frames.get(fi)
                if v is None:
                    cur = None
                    row = [fi, None, None]
                else:
                    sheet, n, ent, oc, above = v
                    cur = (sheet, n, *ent)
                    row = [fi, sheet, n, ent[0], ent[1], ent[2]] + (list(oc) if ent[2] else [])
                if cur != prev and not (cur is None and prev in (None, "start")):
                    seq.append(row)
                prev = cur
            if any(e[1] for e in seq):
                layers.append(dict(path=path, above=bool(above), seq=seq))
        if layers:
            out[name] = layers
    return out


def lay_above(rc, path, body_draw):
    return next(l["draw_index"] for l in rc["layers"] if l["path"] == path) > body_draw


def timeline(uid, assetbundle, sprites_root, reader_root=READER_ROOT):
    import importlib.util
    from d5lib import rpgclipmap
    unit, regs, tied, match_min, parts = _tied(uid, assetbundle, sprites_root)
    clips = {}
    for view in ("front", "back"):
        for c in CLIPS:
            name = f"{view}_{c}"
            clip = unit["clips"].get(name)
            if not clip or clip["main"] is None:
                continue
            seq, prev = [], None
            for t, key in clip["timelines"][clip["main"]]:
                if key is None:
                    continue
                rk, score = tied.get(key, (None, -1))
                if rk is not None and (score < match_min or rk[0] not in (view, "wait_" + view)):
                    rk = None
                ent = [int(round(float(t) * 60)), rk[0] if rk else None, int(rk[2]) if rk else None, key[1]]
                if rk and parts.get(key):
                    ent.append(parts[key])      # RPGPIECES1: region numbers of the sprite's other pieces (same sheet)
                if prev is not None and ent[1:3] == prev[1:3] and ent[4:] == prev[4:]:
                    continue
                seq.append(ent)
                prev = ent
            clips[name] = dict(stop=round(float(clip["stop"]), 4), loop=bool(clip["loop"]), seq=seq)
    try:
        from PIL import Image
        from d5lib import drpg
        heights = {sh: Image.open(p).size[1] for sh, p in drpg.unit_sheets(int(uid), [str(sprites_root)]).items()}
        for name, layers in extra_layers(uid, unit, regs, tied, match_min, heights,
                                         {n: c["seq"] for n, c in clips.items()}, reader_root).items():
            clips[name]["layers"] = layers
    except FileNotFoundError:
        pass
    return dict(_about=f"read from the source clips of DRPG look {int(uid)} (tools/drpg_monster_timeline.py, DRPGMONTL1): "
                       "[tick, sheet, region number, sprite name, (other piece region numbers of the sprite)]; a null region = a sprite that ties to no atlas piece "
                       "(the build holds the previous drawing)", clips=clips)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--assetbundle", required=True)
    ap.add_argument("--sprites", required=True)
    ap.add_argument("--uid", type=int)
    ap.add_argument("--uids", type=Path, help="JSON list of look ids")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--readers", default=READER_ROOT, help="source-readers/drpg folder (RPGBOARD1: own-atlas extra layers)")
    a = ap.parse_args(argv)
    uids = [a.uid] if a.uid else json.loads(a.uids.read_text())
    bad = []
    for uid in uids:
        try:
            doc = timeline(uid, a.assetbundle, a.sprites, a.readers)
        except Exception as e:
            bad.append((uid, repr(e)[:120]))
            continue
        out = a.out if (a.out and a.uid) else OUT_DIR / f"{uid}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    for b in bad:
        print("FAILED", *b, file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
