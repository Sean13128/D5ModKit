#!/usr/bin/env python3
"""RPGORIENT1: Disgaea RPG monster timeline frames against their source drawing's orientation (built banks only).

apply_monster_timeline puts each source drawing of a walk / attack / cast / hurt clip on a key.  Before RPGORIENT1 a
drawing could reuse the frame the build had cut for a LYING template pose (turned 90 degrees), so the pack drew the
right picture on its side (BlackPiichan 1091 `one_hand_up`: 133x100 for a 100x133 drawing).

For every monster look with a timeline file this renders the built motion at each timeline key tick and compares the
body's bounding box with the key's atlas drawing: a frame is TURNED when its width/height match the drawing's
height/width and not its width/height (the drawing is not square, so the swap is visible).  Other nodes (effects, a shadow)
can widen the box, so only a clean swap counts.

  python tools/drpg_orient_audit.py --mods <mods folder> [--only Amagi,Taro] [--json out.json] [--gate]

Gate: exit 1 when the number of turned keys is over --max-turned (default 0); exit 2 when nothing could be checked
(a gate that cannot look must not pass).  Reads built banks and the prepared source sheets (D5_SOURCE_DIR / kit setting);
never the game.  Offline."""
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


def turned(frame_box, region_box):
    """True when the rendered box is the drawing's box turned a quarter (and not the drawing's own box)"""
    if frame_box is None:
        return False
    w, h = region_box
    fw, fh = frame_box
    if abs(w - h) < MIN_SKEW:
        return False
    same = abs(fw - w) <= TOL and abs(fh - h) <= TOL
    swap = abs(fw - h) <= TOL and abs(fh - w) <= TOL
    return swap and not same


def pack_banks(mod):
    """[(look id, bank path)] of a built DRPG pack"""
    lid = json.loads((Path(mod) / "mod.json").read_text())["source_import"]["leased_ids"]
    base = Path(mod) / "files" / "Anime" / "ANM_HI_JP.dat"
    out = [(int(lid["looks"][0]["id"]), base / f"anm{lid['sprite']}.lzs")]
    for c in lid.get("costumes") or []:
        out.append((int(c["look"]), base / f"anm{c['sprite']}.lzs"))
    return out


def audit_look(uid, bank_path, roots=None):
    """{motion id: {keys, turned: [(tick, region)]}} for one look, or None when it has no timeline / bank"""
    tl = monstermap.load_monster_timeline(uid)
    if tl is None or not Path(bank_path).is_file():
        return None
    bank = anm.load(str(bank_path))
    ids = {a.id: i for i, (_bi, _ai, a) in enumerate(bank.all_animations())}
    new = monstermap.regions(uid, roots)
    res = {}
    for aid, (view, names) in monstermap.MONSTER_TIMELINE_CLIPS.items():
        got = [tl["clips"].get(f"{view}_{n}") for n in names]
        if aid not in ids or not all(got):
            continue
        seq, end = monstermap.timeline_sequence(got)
        bi, ai, _a = bank.all_animations()[ids[aid]]
        info = anm.animation_info(bank.blocks[bi], bank.blocks[bi].animations[ai])
        length = int((info["loop"][1] if info["loop"] else info["length"]) or 0)
        if length != end:                 # the motion kept D5's own clip (a single-drawing clip, held drawings): not timeline
            continue
        bad, n = [], 0
        for t, sheet, num in seq:
            key = (sheet, drpgmap.LOOSE, num) if sheet and num is not None else None
            if key is None or key not in new:
                continue
            region = new[key]["img"]
            rb = _box(region)
            if rb is None:
                continue
            it = anm.evaluate(bank, ("id", aid), t % max(1, length), nested=True, game=True)
            if not it:
                continue
            img, _ = anm.render_items(bank, it, 0, bounds=WINDOW)
            n += 1
            if turned(_box(np.asarray(img.convert("RGBA"))), rb):
                bad.append((int(t), f"{sheet}:{num}"))
        res[aid] = dict(keys=n, turned=bad)
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--mods", required=True)
    ap.add_argument("--roots", nargs="*", default=[],
                    help="sprite roots (Sprites/Standard/BattleFront/front<uid>.png layout), e.g. Disgaea Source "
                         "'.../extracted/sprites' or the prepared '<prepared>/drpg/sprites'; default: the kit's own")
    ap.add_argument("--only", default="")
    ap.add_argument("--json")
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--max-turned", type=int, default=0)
    a = ap.parse_args(argv)
    only = [x for x in a.only.split(",") if x]
    report, checked, total = {}, 0, 0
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
            checked += sum(v["keys"] for v in r.values())
            total += sum(len(v["turned"]) for v in r.values())
    for k, r in report.items():
        for aid, v in (r.items() if "error" not in r else []):
            if v["turned"]:
                print(f"TURNED {k} motion {aid}: {len(v['turned'])}/{v['keys']} keys, first {v['turned'][:3]}")
        if "error" in r:
            print(f"ERROR {k}: {r['error']}")
    print(f"{len(report)} looks, {checked} timeline keys checked, {total} turned")
    if a.json:
        Path(a.json).write_text(json.dumps(dict(looks=report, checked=checked, turned=total), indent=1))
    if a.gate:
        if not checked:
            return 2
        return 1 if total > a.max_turned else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
