#!/usr/bin/env python3
"""TECDRPG1: do the Disgaea RPG unit's separate `*_hand` drawings show up in the built attack motions?

A humanoid unit's battle atlas holds detached hand drawings next to its body drawings (attack_sword_hand01/02, attack_ax_hand01/02,
launch_hand01/02, damage_hand, dash_hand, rolling_hand, kabutowari_hand).  This audit reads those drawings from the client's bundles,
draws every key of the built bank's matching D5 motions with the kit's own renderer and looks for each hand drawing among the drawn
cells (same silhouette and colours).  It is a source-versus-built audit and a gate:

    PYTHONPATH=<UnityPy> python tools/drpg_hand_gate.py --assetbundle <.../assetbundle> --unit 216 --bank <anm<N>.lzs> [--bank <anm<M>.lzs> ...]
                                                        [--strict] [--json OUT]

Exit 0 = pass.  Per hand drawing three facts are printed:
  source clips   does any AnimationClip of the unit's prefab draw it (it is read from the prefab, same reader as the timeline tool)?
  built bank     does the built bank draw it in the D5 motions it belongs to (table HAND_MOTIONS)?
  verdict        FAIL when the source clips draw it and the bank does not (an importer drop).  With --strict also FAIL when the bank
                 does not draw it whatever the source clips do (the owner's "hand pieces must appear in the attack motions" reading).

For unit 216 (Dark Eclair) and every other unit read (126, 148, 4) no AnimationClip draws a `*_hand` sprite, so the default gate has
nothing to hold and --strict is what fails: see Subprojects/Engine-Extensions/TECDRPG1-REPORT.md for what that means.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))

# hand drawing (name without its number and role) -> the D5 motions (front id, back id) it belongs to
HAND_MOTIONS = {
    "attack_sword_hand": {"sword": (2011, 2017)},
    "attack_ax_hand": {"axe": (2051, 2057)},
    "damage_hand": {"hurt": (1061, 1067)},
    "dash_hand": {"sword": (2011, 2017), "axe": (2051, 2057), "fist": (2001, 2007), "lance": (2021, 2027)},
    # launch / rolling / kabutowari are Disgaea RPG skill poses: D5 has no motion that stands for them (verdict "n/a")
}


def base_name(n: str) -> str:
    import re
    return re.sub(r"\d+$", "", n)


def hand_sprites(assetbundle: Path, unit: int):
    """{(role, sprite name): RGBA array} of the unit's `*_hand` atlas drawings"""
    from d5lib import rpgclipmap
    out = {}
    for role in ("front", "back"):
        p = assetbundle / "atlas" / "chara" / "battle" / role / f"{role}{unit}"
        env, files, h, by = rpgclipmap._atlas_objects(str(p))
        for d in by.values():
            for name, obj in d.values():
                if "_hand" in name:
                    out[(role, name)] = np.asarray(obj.parse_as_object().image.convert("RGBA"))
    return out


def source_clip_hands(assetbundle: Path, unit: int):
    from d5lib import rpgclipmap
    u = rpgclipmap.load_unit(unit, str(assetbundle))
    hits = set()
    for name, c in u["clips"].items():
        for tl in c["timelines"]:
            for _t, k in tl:
                if k and "_hand" in k[1]:
                    hits.add((k[0], k[1]))
    return hits


def _crop(a):
    ys, xs = np.where(a[..., 3] > 16)
    if not len(xs):
        return None
    return a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def same_drawing(p, q, tol=26.0, iou=0.9):
    """two RGBA crops are the same drawing: same size (either may be a mirror), silhouettes overlap, colours close"""
    if p is None or q is None:
        return False
    for qq in (q, q[:, ::-1]):
        if p.shape != qq.shape:
            continue
        mp, mq = p[..., 3] > 16, qq[..., 3] > 16
        u = (mp | mq).sum()
        if u and (mp & mq).sum() / u >= iou:
            m = mp & mq
            if float(np.abs(p[..., :3].astype(int)[m] - qq[..., :3].astype(int)[m]).mean()) <= tol:
                return True
    return False


def bank_cells(bank, aid, bounds=(-300, -400, 300, 200)):
    """RGBA crops of every cell the kit's renderer draws for animation `aid`, at every key time of the motion"""
    from d5lib import anm
    for bl in bank.blocks:
        for ai, a in enumerate(bl.animations):
            if a.id == aid:
                info = anm.animation_info(bl, a)
                break
        else:
            continue
        break
    else:
        return None
    times = sorted({k.time for n in bl.nodes if n.first_key >= 0 for k in bl.keys[n.first_key:n.first_key + n.num_keys]}
                   | set(range(0, int(info["length"]) + 1, 4)))
    cache = {}
    out = []
    for t in times:
        if t > info["length"]:
            continue
        items = anm.evaluate(bank, ("id", aid), t, nested=True, game=True)
        for it in items:
            if it.cell.w == 0 or it.cell.h == 0:
                continue
            im = anm._cell_image(bank, it, 0, cache)
            if im is not None:
                c = _crop(np.asarray(im.convert("RGBA")))
                if c is not None:
                    out.append(c)
    return out


def audit(assetbundle: Path, unit: int, banks, strict=False):
    from d5lib import anm
    hands = hand_sprites(assetbundle, unit)
    clips = source_clip_hands(assetbundle, unit)
    files = [anm.parse(Path(b).read_bytes()) for b in banks]
    cells = {}
    rows = []
    for (role, name), img in sorted(hands.items()):
        crop = _crop(img)
        spec = HAND_MOTIONS.get(base_name(name))
        drawn_in, looked = [], []
        for mname, ids in (spec or {}).items():
            aid = ids[0 if role == "front" else 1]
            if (aid) not in cells:
                got = None
                for f in files:
                    got = bank_cells(f, aid)
                    if got is not None:
                        break
                cells[aid] = got
            looked.append(mname)
            if cells[aid] and any(same_drawing(crop, c) for c in cells[aid]):
                drawn_in.append(mname)
        src = (role, name) in clips
        bank = bool(drawn_in)
        verdict = "PASS"
        if spec is None:
            verdict = "n/a (no D5 motion stands for this drawing)"
            if src:
                verdict = "FAIL (the source clips draw it and the importer has no motion for it)"
            rows.append(dict(role=role, piece=name, size=list(img.shape[1::-1]), source_clips_draw=src, motions_checked=[],
                             bank_draws_in=[], verdict=verdict))
            continue
        if src and not bank:
            verdict = "FAIL (the source clips draw it, the bank does not)"
        elif strict and not bank:
            verdict = "FAIL (--strict: not drawn in " + ", ".join(looked or ["any known motion"]) + ")"
        rows.append(dict(role=role, piece=name, size=list(img.shape[1::-1]), source_clips_draw=src, motions_checked=looked,
                         bank_draws_in=drawn_in, verdict=verdict))
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--assetbundle", required=True, type=Path)
    ap.add_argument("--unit", required=True, type=int)
    ap.add_argument("--bank", required=True, action="append", help="the built bank file(s) (anm<N>.lzs) holding the motions")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args(argv)
    rows = audit(a.assetbundle, a.unit, a.bank, a.strict)
    for r in rows:
        print(f"{r['role']:5s} {r['piece']:20s} source clips draw: {str(r['source_clips_draw']):5s} bank draws in {r['bank_draws_in'] or '-'}  {r['verdict']}")
    bad = [r for r in rows if r["verdict"].startswith("FAIL")]
    print(f"{len(rows)} hand drawing(s), {len(bad)} failing" + (" (strict)" if a.strict else ""))
    if a.json:
        a.json.write_text(json.dumps(rows, indent=1) + "\n")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
