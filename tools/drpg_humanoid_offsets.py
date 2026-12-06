#!/usr/bin/env python3
"""DRPGHUM1: d5lib/data/humanoid_timeline_offsets.json -- where the source puts each drawing of the walk, cast and weapon attacks
relative to the template cell's in-place xform.

The template's xform of a pose is D5's own placement (a dash or attack pose carries D5's lunge offset); the source places the same
drawing with its rig's position tracks.  For one reference look this tool builds the timeline bank WITHOUT offsets, then for every
source key of every motion measures, at the key's first, middle and last tick, the shift (dx, dy) that best overlays the pack's
picture on the source clip's picture (outline overlap by FFT cross-correlation, the comparator's own source renderer
Tools/review_evidence/rpgclipmap2.py `render_d5`: true pixel size, ground point on D5's origin) and writes the median.
All looks share one slot atlas and identical clip timings (checked over 188 looks), so the table is the same for every look.

  PYTHONPATH=<UnityPy folder> python tools/drpg_humanoid_offsets.py --bank <anmNNNNN.lzs built with the option, offsets off> \\
      --uid 339 --assetbundle <.../assetbundle> --rpgclipmap2 Tools/review_evidence/rpgclipmap2.py [--out FILE]
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

import numpy as np

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))
BOUNDS = (-190, -300, 190, 60)
MAXSHIFT = 64
NOISE = 4       # a stand / walk drawing measures within this of the stand: silhouette noise, not placement


def best_shift(s, p):
    """(dx, dy) moving mask p onto mask s with the largest overlap (|dx|, |dy| <= MAXSHIFT), and the IoU there"""
    H, W = s.shape
    fs = np.fft.rfft2(s.astype(np.float32), (2 * H, 2 * W))
    fp = np.fft.rfft2(p.astype(np.float32), (2 * H, 2 * W))
    cc = np.fft.irfft2(fs * np.conj(fp), (2 * H, 2 * W))        # cc[dy, dx] = sum s[y+dy, x+dx] p[y, x]
    best = (-1.0, 0, 0)
    ns, npx = float(s.sum()), float(p.sum())
    for dy in range(-MAXSHIFT, MAXSHIFT + 1):
        row = cc[dy % (2 * H)]
        for dx in range(-MAXSHIFT, MAXSHIFT + 1):
            inter = row[dx % (2 * W)]
            iou = inter / max(1.0, ns + npx - inter)
            if iou > best[0]:
                best = (iou, dx, dy)
    return best[1], best[2], float(best[0])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--bank", required=True)
    ap.add_argument("--uid", type=int, required=True)
    ap.add_argument("--assetbundle", required=True)
    ap.add_argument("--rpgclipmap2", required=True)
    ap.add_argument("--out", type=Path, default=KIT / "d5lib" / "data" / "humanoid_timeline_offsets.json")
    a = ap.parse_args(argv)
    from d5lib import anm, drpgmap
    spec = importlib.util.spec_from_file_location("rpgclipmap2", a.rpgclipmap2)
    R = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(R)
    unit = R.load_unit(a.uid, a.assetbundle)
    bank = anm.load(a.bank)
    table = drpgmap.load_timeline(a.uid)
    out, report = {}, {}
    for aid, (view, names) in drpgmap.TIMELINE_CLIPS.items():
        clips = [f"{view}_{n}" for n in names]
        seq, end = drpgmap.timeline_sequence([table["clips"][c] for c in clips])
        ticks = [t for t, slot in seq if slot]
        res = {}
        for i, t in enumerate(ticks):
            nxt = ticks[i + 1] if i + 1 < len(ticks) else end
            samples = sorted({t, (t + nxt - 1) // 2, max(t, nxt - 1)})
            sh = []
            for tt in samples:
                src = R.render_d5(unit, clips, min(tt / 60.0, R.total_time(unit, clips) * 0.999), BOUNDS)[0][..., 3] > 0
                items = anm.evaluate(bank, ("id", aid), tt, nested=True, game=True)
                if not items or not src.any():
                    continue
                img, _ = anm.render_items(bank, items, 0, bounds=BOUNDS)
                pk = np.asarray(img.convert("RGBA"))[..., 3] > 0
                dx, dy, iou = best_shift(src, pk)
                sh.append((dx, dy, iou))
            if sh:
                res[str(t)] = [int(np.median([x[0] for x in sh])), int(np.median([x[1] for x in sh]))]
                report[f"{aid}@{t}"] = [round(min(x[2] for x in sh), 2), sh]
        # the stand drawing (first key) is the accepted placement: the shift it needs is the renderer's own constant for the view
        # (back: the source's mirrored ground point), not the pose's; offsets are relative to it, and noise (<= NOISE px) is zero
        base = res.get("0", [0, 0])
        res = {t: [v[0] - base[0], v[1] - base[1]] for t, v in res.items()}
        res = {t: ([0, 0] if abs(v[0]) <= NOISE and abs(v[1]) <= NOISE else v) for t, v in res.items()}
        out[str(aid)] = {t: v for t, v in res.items() if v != [0, 0]}
        print(aid, "base", base, out[str(aid)], flush=True)
    out["_about"] = (f"measured on look {a.uid} by tools/drpg_humanoid_offsets.py (DRPGHUM1): shift of the template-xform picture onto the "
                     "source clip's picture per key tick; {motion id: {tick: [dx, dy]}}")
    a.out.write_text(json.dumps(out, indent=1) + "\n")
    Path(str(a.out) + ".report.json").write_text(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
