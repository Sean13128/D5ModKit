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
that ties to no region is written with a null region (the build holds the previous drawing).

  PYTHONPATH=<UnityPy folder> python tools/drpg_monster_timeline.py --assetbundle <.../files/assetbundle> \\
      --sprites <prepared folder>/drpg/sprites --uid 20077 [--out FILE]
"""
import argparse
import json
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
    return unit, regs, tied, rt.MATCH_MIN


def timeline(uid, assetbundle, sprites_root):
    import importlib.util
    from d5lib import rpgclipmap
    unit, regs, tied, match_min = _tied(uid, assetbundle, sprites_root)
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
                if prev is not None and ent[1:3] == prev[1:3]:
                    continue
                seq.append(ent)
                prev = ent
            clips[name] = dict(stop=round(float(clip["stop"]), 4), loop=bool(clip["loop"]), seq=seq)
    return dict(_about=f"read from the source clips of DRPG look {int(uid)} (tools/drpg_monster_timeline.py, DRPGMONTL1): "
                       "[tick, sheet, region number, sprite name]; a null region = a sprite that ties to no atlas piece "
                       "(the build holds the previous drawing)", clips=clips)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--assetbundle", required=True)
    ap.add_argument("--sprites", required=True)
    ap.add_argument("--uid", type=int)
    ap.add_argument("--uids", type=Path, help="JSON list of look ids")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    uids = [a.uid] if a.uid else json.loads(a.uids.read_text())
    bad = []
    for uid in uids:
        try:
            doc = timeline(uid, a.assetbundle, a.sprites)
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
