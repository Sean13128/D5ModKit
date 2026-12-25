#!/usr/bin/env python3
"""RPGPIECES1: Disgaea RPG monster timeline drawings against ALL detached pieces of their source sprite (built banks only).

A source CharaImage sprite can be drawn as several detached atlas pieces (Suisen's pod, Rainier's two sparks, Lord Desdeath's
satellites).  The timeline file lists them per key (`[tick, sheet, region, sprite, [other piece numbers]]`) and
apply_monster_timeline joins them into one drawing.  This renders every built timeline motion at each key that has such pieces
and measures the body's bounding box against two references from the prepared atlas: the main piece alone and all the
sprite's pieces joined (RPGPIECES1).  A key is JOINED when the box matches the joined box, MAIN-ONLY when it matches the main
piece only (the piece set is bigger than the main piece by more than TOL px in a side), OTHER otherwise (an effect widens
the box, or a different drawing).

  python tools/drpg_pieces_audit.py --mods <mods folder> [--roots <sprite roots>] [--only Suisen] [--json out.json] [--gate]

Gate: exit 1 when a motion is only partly joined (an inconsistency: some keys joined, some main-only) or when keys were checked
and none is joined (the change is not in the build); exit 2 when nothing could be checked.  A motion the page budget held to
the main piece (every key MAIN-ONLY) is reported as `held` and does not fail the gate (the budget is the hire-wheel rule).
Reads built banks and the prepared sheets; never the game.  Offline."""
import argparse
import json
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))

import numpy as np  # noqa: E402

from d5lib import anm, drpgmap, monstermap  # noqa: E402

WINDOW = (-280, -340, 280, 140)          # the comparator's render window (x0, y0, x1, y1), y down, origin at the feet
TOL = 3                                  # px
MIN_SKEW = 8                             # px: |w - h| of the drawing below which a quarter turn is not visible in a box


def _box(a):
    ys, xs = np.where(np.asarray(a)[..., 3] > 16)
    if not len(xs):
        return None
    return int(xs.max() + 1 - xs.min()), int(ys.max() + 1 - ys.min())


def classify(frame_box, main_box, joined_box):
    """'joined' | 'main' | 'other'"""
    if frame_box is None:
        return "other"
    near = lambda x, y: abs(x[0] - y[0]) <= TOL and abs(x[1] - y[1]) <= TOL      # noqa: E731
    if near(frame_box, joined_box):
        return "joined"
    if near(frame_box, main_box):
        return "main"
    return "other"


def pack_banks(mod):
    """[(look id, bank path)] of a built DRPG pack"""
    lid = json.loads((Path(mod) / "mod.json").read_text())["source_import"]["leased_ids"]
    base = Path(mod) / "files" / "Anime" / "ANM_HI_JP.dat"
    out = [(int(lid["looks"][0]["id"]), base / f"anm{lid['sprite']}.lzs")]
    for c in lid.get("costumes") or []:
        out.append((int(c["look"]), base / f"anm{c['sprite']}.lzs"))
    return out


def audit_look(uid, bank_path, roots=None):
    """{motion id: {keys, joined, main, other, ticks}} for the keys with detached pieces; None when no timeline / bank / pieces"""
    tl = monstermap.load_monster_timeline(uid)
    if tl is None or not Path(bank_path).is_file() or not monstermap._has_parts(tl):
        return None
    bank = anm.load(str(bank_path))
    ids = {a.id: i for i, (_bi, _ai, a) in enumerate(bank.all_animations())}
    pool = monstermap.regions_with_specks(uid, roots)
    res = {}
    for aid, (view, names) in monstermap.MONSTER_TIMELINE_CLIPS.items():
        got = [tl["clips"].get(f"{view}_{n}") for n in names]
        if aid not in ids or not all(got):
            continue
        seq, end = monstermap.timeline_sequence(got, parts=True)
        bi, ai, _a = bank.all_animations()[ids[aid]]
        info = anm.animation_info(bank.blocks[bi], bank.blocks[bi].animations[ai])
        length = int((info["loop"][1] if info["loop"] else info["length"]) or 0)
        if length != end:                 # the motion kept D5's own clip: not timeline
            continue
        row = dict(keys=0, joined=0, main=0, other=0, main_ticks=[])
        for t, sheet, num, extra in seq:
            if not extra or sheet is None or num is None:
                continue
            keys = [(sheet, drpgmap.LOOSE, num)] + [(sheet, drpgmap.LOOSE, x) for x in extra]
            if not all(k in pool for k in keys):
                continue
            x0 = min(pool[k]["org"][0] for k in keys)
            y0 = min(pool[k]["org"][1] for k in keys)
            x1 = max(pool[k]["org"][0] + pool[k]["img"].shape[1] for k in keys)
            y1 = max(pool[k]["org"][1] + pool[k]["img"].shape[0] for k in keys)
            mb = (pool[keys[0]]["img"].shape[1], pool[keys[0]]["img"].shape[0])
            jb = (x1 - x0, y1 - y0)
            if abs(mb[0] - jb[0]) <= TOL and abs(mb[1] - jb[1]) <= TOL:
                continue                  # the pieces lie inside the main piece's box: the two cannot be told apart
            it = anm.evaluate(bank, ("id", aid), t % max(1, length), nested=True, game=True)
            if not it:
                continue
            img, _ = anm.render_items(bank, it, 0, bounds=WINDOW)
            kind = classify(_box(np.asarray(img.convert("RGBA"))), mb, jb)
            row["keys"] += 1
            row[kind] += 1
            if kind == "main":
                row["main_ticks"].append(int(t))
        if row["keys"]:
            res[aid] = row
    return res or None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--mods", required=True)
    ap.add_argument("--roots", nargs="*", default=[],
                    help="sprite roots (Sprites/Standard/BattleFront/front<uid>.png layout), e.g. Disgaea Source "
                         "'.../extracted/sprites' or the prepared '<prepared>/drpg/sprites'; default: the kit's own")
    ap.add_argument("--only", default="")
    ap.add_argument("--json")
    ap.add_argument("--gate", action="store_true")
    a = ap.parse_args(argv)
    only = [x for x in a.only.split(",") if x]
    report, checked, joined, bad = {}, 0, 0, []
    for mod in sorted(Path(a.mods).glob("DRPG_*")):
        if only and not any(o in mod.name for o in only):
            continue
        try:
            banks = pack_banks(mod)
        except Exception:
            continue
        for uid, path in banks:
            try:
                r = audit_look(uid, path, a.roots or None)
            except Exception as exc:                    # noqa: BLE001
                report[f"{mod.name}:{uid}"] = dict(error=repr(exc)[:160])
                continue
            if r is None:
                continue
            report[f"{mod.name}:{uid}"] = r
            for aid, v in r.items():
                checked += v["keys"]
                joined += v["joined"]
                state = ("mixed" if v["joined"] and v["main"] else "joined" if v["joined"] else "held" if v["main"] else "other")
                if v["joined"] and v["main"]:
                    bad.append(f"{mod.name}:{uid} motion {aid}")
                v["state"] = state
    for k, r in report.items():
        if "error" in r:
            print(f"ERROR {k}: {r['error']}")
            continue
        print(f"{k}: " + "; ".join(f"{aid} {v['state']} ({v['joined']}j/{v['main']}m/{v['other']}o of {v['keys']})" for aid, v in r.items()))
    print(f"{len(report)} looks, {checked} keys with detached pieces checked, {joined} joined, {len(bad)} mixed motions")
    if a.json:
        Path(a.json).write_text(json.dumps(dict(looks=report, checked=checked, joined=joined, mixed=bad), indent=1))
    if a.gate:
        if not checked:
            return 2
        return 1 if (bad or not joined) else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
