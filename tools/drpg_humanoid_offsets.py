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
    ns, npx = float(s.sum()), float(p.sum())
    r = np.arange(-MAXSHIFT, MAXSHIFT + 1)
    inter = cc[np.ix_(r % (2 * H), r % (2 * W))]                  # [dy, dx] (vectorised, TECDRPG2; same result as the loop)
    iou = inter / np.maximum(1.0, ns + npx - inter)
    k = int(np.argmax(iou))                                       # first maximum in (dy, dx) row order, as the loop kept it
    iy, ix = divmod(k, len(r))
    best = (float(iou[iy, ix]), int(r[ix]), int(r[iy]))
    return best[1], best[2], float(best[0])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--bank", required=True)
    ap.add_argument("--uid", type=int, required=True)
    ap.add_argument("--assetbundle", required=True)
    ap.add_argument("--rpgclipmap2", required=True)
    ap.add_argument("--out", type=Path, default=KIT / "d5lib" / "data" / "humanoid_timeline_offsets.json")
    ap.add_argument("--per-look", action="store_true",
                    help="TECDRPG2: write the look's own offsets into its timeline file (key 'offsets'); --bank must be built with "
                         "that file's 'offsets' set to {} (no shifts).  Back views are compared mirrored (D5 draws them flipped).")
    ap.add_argument("--refine", action="store_true",
                    help="per-look: --bank was built WITH the file's offsets; add the residual (moves over 1 px) to them")
    ap.add_argument("--source-true", action="store_true",
                    help="TECDRPG3 per-look: also measure the jump arc, stand / hurt, the idle and source resampling (drpgmap "
                         "ARC_CLIPS / STILL_SOURCES / IDLE_SOURCES); without --refine only motions the file has no offsets for")
    ap.add_argument("--per-tick", action="store_true",
                    help="TECDRPG4 per-look --source-true: --bank was built WITH the file's offsets; measure the timeline motions "
                         "and the hurt (drpgmap TICK_STILLS) at EVERY tick of the source clip and add, between the source keys, an "
                         "entry wherever the place changes (the source moves the body between its sprite switches); key-tick "
                         "entries are refined as --refine does.  Optional --only 2001,1061 limits the motions")
    ap.add_argument("--only", default="", help="per-look: measure only these motion ids (comma separated); the file's other entries stay")
    ap.add_argument("--base", choices=["stand", "none"], default="stand",
                    help="per-look: offsets relative to the motion's first (stand) key, the placement D5's own stand motion has "
                         "(default), or absolute to the source's ground point")
    a = ap.parse_args(argv)
    if a.per_look and a.per_tick:
        return per_tick(a)
    if a.per_look:
        return per_look(a)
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


def measure(bank, aid, unit, R, clips, view, t, end):
    """(dx, dy, iou) moving the bank's picture at tick t onto the source's (back views: the source mirrored, as D5 draws them)"""
    from d5lib import anm
    sec = min(t / 60.0 + EPS, R.total_time(unit, clips) - EPS)
    src = R.render_d5(unit, clips, sec, BOUNDS)[0][..., 3] > 0
    if view == "back":
        src = np.ascontiguousarray(src[:, ::-1])
    items = anm.evaluate(bank, ("id", aid), t, nested=True, game=True)
    if not items or not src.any():
        return None
    img, _ = anm.render_items(bank, items, 0, bounds=BOUNDS)
    pk = np.asarray(img.convert("RGBA"))[..., 3] > 0
    dx, dy, iou = best_shift(src, pk)
    return refine(src, pk, dx, dy) + (iou,)


def refine(s, p, dx, dy, r=3):
    """(dx, dy) within r px of the overlap maximum with the fewest differing pixels (the review judge's measure: the outline
    XOR; the overlap maximum alone can sit 1-3 px off it when a thin part such as hair or a ribbon decides the tie)"""
    best = None
    H, W = s.shape
    for ddy in range(dy - r, dy + r + 1):
        for ddx in range(dx - r, dx + r + 1):
            q = np.zeros_like(p)
            ys, yd = (slice(0, H - ddy), slice(ddy, H)) if ddy >= 0 else (slice(-ddy, H), slice(0, H + ddy))
            xs, xd = (slice(0, W - ddx), slice(ddx, W)) if ddx >= 0 else (slice(-ddx, W), slice(0, W + ddx))
            q[yd, xd] = p[ys, xs]
            n = int((q ^ s).sum())
            if best is None or n < best[0] or (n == best[0] and abs(ddx) + abs(ddy) < abs(best[1]) + abs(best[2])):
                best = (n, ddx, ddy)
    return best[1], best[2]


EPS = 0.004     # s after the key: the source shows the key's sprite (rounded key times otherwise show the previous one)


def source_scale(unit, R, clips, t):
    """TECDRPG3: [fx, fy] when the source rig draws the body sprite shown at tick t into a rect of another size than the
    sprite's own pixels (rpgclipmap2._draw resamples it), else None"""
    sec = min(t / 60.0 + EPS, R.total_time(unit, clips) - EPS)
    cn, ts = R.clip_at(unit, clips, sec)
    if cn is None:
        return None
    c = unit["clips"][cn]
    if c.get("main") is None or not unit.get("rig"):
        return None
    tl = c["timelines"][c["main"]]
    key = R._step(tl, ts)
    hsh = c["binds"][c["main"]]
    node = unit["rig"]["by_hash"].get(hsh)
    if key is None or node is None or key not in unit["sprites"]:
        return None
    spr = unit["sprites"][key]
    st = R._state(node, c.get("tracks"), None, ts, None)
    w, h = st["size"]
    hs, ws = spr.shape[:2]
    if abs(w - ws) < 0.5 and abs(h - hs) < 0.5:
        return None
    out = [round(w / ws, 4), round(h / hs, 4)]
    if getattr(R, "CAPTURE", False) is None and hasattr(R, "draw_phase"):
        # TECDRPG5: also the sampling phase (the drawn rect's fractional left / top edge): the client samples nearest from it
        R.CAPTURE = []
        try:
            R.render_frame(unit, clips, sec)
            d = next((x for x in R.CAPTURE if x["key"] == key and x["hash"] == hsh), None)
        finally:
            R.CAPTURE = None
        ph = R.draw_phase(d, spr.shape) if d else None
        if ph and abs(ph[0] - w / ws) < 1e-3 and abs(ph[1] - h / hs) < 1e-3:
            out += [round(ph[2], 4), round(ph[3], 4)]
    return out


def measured_motions(table, unit, source_true):
    """[(motion id, mode, view, source clips, ticks)]: 'keys' = the timeline motions (TIMELINE_CLIPS), measured at each source
    key; with source_true (TECDRPG3) also 'arc' (ARC_CLIPS, every tick), 'still' (STILL_SOURCES, the first tick) and 'idle'
    (IDLE_SOURCES, the wait clip's keys, one constant shift)"""
    from d5lib import drpgmap
    out = []
    for aid, (view, names) in drpgmap.TIMELINE_CLIPS.items():
        clips = [f"{view}_{n}" for n in names]
        if all(c in table["clips"] for c in clips):
            seq, end = drpgmap.timeline_sequence([table["clips"][c] for c in clips])
            out.append((aid, "keys", view, clips, [t for t, slot in seq if slot], end))
    if not source_true:
        return out
    for aid, (view, names) in drpgmap.ARC_CLIPS.items():
        clips = [f"{view}_{n}" for n in names]
        if all(c in table["clips"] for c in clips):
            _seq, end = drpgmap.timeline_sequence([table["clips"][c] for c in clips])
            out.append((aid, "arc", view, clips, list(range(end)), end))
    for aid, (view, clip) in drpgmap.STILL_SOURCES.items():
        c = f"{view}_{clip}"
        if c in unit["clips"]:
            out.append((aid, "still", view, [c], [0], 0))
    for aid, (view, clip) in drpgmap.IDLE_SOURCES.items():
        c = f"{view}_{clip}"
        if c in unit["clips"]:
            end = int(round(unit["clips"][c]["stop"] * 60))
            ks = sorted({int(round(t * 60)) for t in _key_times(unit, c) if int(round(t * 60)) < end})
            out.append((aid, "idle", view, [c], ks, end))
    return out


def _key_times(unit, c):
    ts = {0.0}
    for tl in unit["clips"][c]["timelines"]:
        ts.update(t for t, _ in tl)
    return sorted(ts)


def okey(table, source_true):
    """TECDRPG5: the timeline file key a measurement reads: with --source-true "offsets_source_true" when the file has it (the
    option's own placements; written there), else "offsets" (the plain route's, and a file measured before TECDRPG5)"""
    return "offsets_source_true" if source_true and table.get("offsets_source_true") is not None else "offsets"


def per_look(a):
    """TECDRPG2: the look's own placement of every timeline key, measured at the key tick, stored in its timeline file.
    TECDRPG3 --source-true: also the jump's arc (every tick, zeros kept), stand / hurt (one shift), the idle (one shift, the
    median over the wait keys) and, for keys whose sprite the source draws at another size, the resampling [fx, fy] as a third
    element of the offset"""
    from d5lib import anm, drpgmap
    spec = importlib.util.spec_from_file_location("rpgclipmap2", a.rpgclipmap2)
    R = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(R)
    unit = R.load_unit(a.uid, a.assetbundle)
    bank = anm.load(a.bank)
    path = Path(drpgmap.timeline_path(a.uid))
    table = json.loads(path.read_text())
    applied = {}
    st = getattr(a, "source_true", False)
    if a.refine:
        # the bank was built WITH the file's offsets: add what is still off.  Needed because a moved key gets a new transform
        # and ownanim.assemble gives a new transform the pivot of the cell it draws, while the template's own transform can carry
        # another cell's pivot (measured: Rozalin 149 back stand, pivot (48, 85) -> (51, 76), 3 px / 9 px)
        applied = {int(k): {int(t): v for t, v in d.items()} for k, d in (table.get(okey(table, st)) or {}).items() if not k.startswith("_")}
    elif table.get("offsets") != {} and not st:
        raise SystemExit(f"look {a.uid}: set the timeline file's \"offsets\" to {{}} and build --bank with it first "
                         "(the measurement is of the unshifted placement), or pass --refine with a bank built with its offsets")
    elif st:
        # --source-true without --refine: measure only the motions the file has no offsets for yet (the bank is built with the
        # file's offsets, so those motions are unshifted in it); the others are kept
        applied = {int(k): {int(t): v for t, v in d.items()} for k, d in (table.get(okey(table, st)) or {}).items() if not k.startswith("_")}
    has_anim = {x.id for _, _, x in bank.all_animations()}
    only = {int(x) for x in getattr(a, "only", "").split(",") if x}
    if only and not applied:
        applied = {int(k): {int(t): v for t, v in d.items()} for k, d in (table.get(okey(table, st)) or {}).items() if not k.startswith("_")}
    out, report = {str(k): {str(t): v for t, v in d.items()} for k, d in applied.items()} if (only or (st and not a.refine)) else {}, {}
    for aid, mode, view, clips, ticks, end in measured_motions(table, unit, st):
        if aid not in has_anim or (only and aid not in only):
            continue
        if st and not a.refine and aid in applied:
            continue                # kept as measured before
        res, scl = {}, {}
        for t in ticks:
            m = measure(bank, aid, unit, R, clips, view, t, end)
            if m is None:
                continue
            res[t] = [int(m[0]), int(m[1])]
            report[f"{aid}@{t}"] = round(m[2], 3)
            if st and mode in ("keys", "arc"):
                sc = source_scale(unit, R, clips, t)
                if sc:
                    scl[t] = sc
        if mode == "idle" and res:
            res = {0: [int(np.median([v[0] for v in res.values()])), int(np.median([v[1] for v in res.values()]))]}
        if a.refine:
            old = applied.get(aid, {})
            res = {t: [old.get(t, [0, 0])[0] + (v[0] if abs(v[0]) > 1 else 0), old.get(t, [0, 0])[1] + (v[1] if abs(v[1]) > 1 else 0)]
                   + ([old[t][2]] if len(old.get(t, [])) > 2 else []) for t, v in res.items()}
            for t in old:
                if t not in res and len(old[t]) > 2:
                    res[t] = list(old[t])
        else:
            base = res.get(0, [0, 0]) if (a.base == "stand" and mode == "keys") else [0, 0]
            res = {t: [v[0] - base[0], v[1] - base[1]] for t, v in res.items()}
        for t, sc in scl.items():
            if t in res:
                res[t] = list(res[t][:2]) + [sc]
            else:
                res[t] = [0, 0, sc]
        keep = (lambda v: True) if mode == "arc" else (lambda v: v[:2] != [0, 0] or len(v) > 2)
        out[str(aid)] = {str(t): v for t, v in sorted(res.items()) if keep(v)}
        print(aid, mode, "refined" if a.refine else "measured", out[str(aid)] if mode != "arc" else
              f"{len(out[str(aid)])} ticks, dy {min(v[1] for v in out[str(aid)].values()) if out[str(aid)] else 0}.."
              f"{max(v[1] for v in out[str(aid)].values()) if out[str(aid)] else 0}", flush=True)
    table["offsets_source_true" if st else "offsets"] = dict(out, _about=f"TECDRPG2 per-look placement measured on look {a.uid} by tools/drpg_humanoid_offsets.py "
                                         f"--per-look --base {a.base}{' --refine' if a.refine else ''}{' --source-true' if st else ''}: "
                                         "shift of the unshifted timeline picture onto the source clip "
                                         "at each key tick (back views mirrored); {motion id: {tick: [dx, dy]}}"
                                         + ("; TECDRPG3 --source-true: arc motions 1051/1057 every tick (zeros kept), stills 1/7/1061/1067 "
                                            "and idles 6001/6007 one shift at tick 0, [dx, dy, [fx, fy]] = the source draws that "
                                            "sprite resampled by fx, fy" if st else ""))
    path.write_text(json.dumps(table, indent=1) + "\n")
    lo = min(report.values()) if report else None
    print(f"look {a.uid}: {sum(len(v) for k, v in out.items() if not k.startswith('_'))} offset entries over {len(out)} motions; "
          f"lowest overlap {lo}")
    return 0


def _held(d, t, keyticks):
    """the place in force at tick t: an entry at t, else 0 at a source key tick, else the place of the tick before"""
    for tt in range(t, -1, -1):
        if tt in d:
            return list(d[tt][:2])
        if tt in keyticks:
            return [0, 0]
    return [0, 0]


def per_tick(a):
    """TECDRPG4: every tick of the timeline motions and the hurt, measured on a bank built with the file's offsets (see --per-tick).
    Timeline motions: key ticks keep 'missing = no shift' and their scale; between keys an entry wherever the place changes from
    the tick before (hold).  Hurt (TICK_STILLS): hold semantics from tick 0, plus an entry at the source clip's stop tick."""
    from d5lib import anm, drpgmap
    spec = importlib.util.spec_from_file_location("rpgclipmap2", a.rpgclipmap2)
    R = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(R)
    unit = R.load_unit(a.uid, a.assetbundle)
    bank = anm.load(a.bank)
    path = Path(drpgmap.timeline_path(a.uid))
    table = json.loads(path.read_text())
    offs = table.get(okey(table, True)) or {}
    only = {int(x) for x in a.only.split(",") if x}
    has_anim = {x.id for _, _, x in bank.all_animations()}
    todo = []
    for aid, (view, names) in drpgmap.TIMELINE_CLIPS.items():
        clips = [f"{view}_{n}" for n in names]
        if all(c in table["clips"] for c in clips):
            seq, end = drpgmap.timeline_sequence([table["clips"][c] for c in clips])
            todo.append((aid, "keys", view, clips, {t for t, _s in seq}, end))
    for aid, (view, clip) in drpgmap.TICK_STILLS.items():
        c = f"{view}_{clip}"
        if c in unit["clips"]:
            todo.append((aid, "still", view, [c], {0}, int(round(unit["clips"][c]["stop"] * 60))))
    for aid, (view, clip) in drpgmap.IDLE_SOURCES.items():
        c = f"{view}_{clip}"
        if c in unit["clips"]:
            end = int(round(unit["clips"][c]["stop"] * 60))
            ks = {int(round(t * 60)) for t in _key_times(unit, c) if int(round(t * 60)) < end}
            todo.append((aid, "idle", view, [c], ks, end))
    for aid, mode, view, clips, keyticks, end in todo:
        if aid not in has_anim or (only and aid not in only):
            continue
        old = {int(t): v for t, v in (offs.get(str(aid)) or {}).items()}
        if mode == "idle":
            # TECDRPG5: rpgidle plants every wait drawing by its lowest rows; the source places it by its rig.  Measured at each
            # source switch (hold: the entry in force); an entry wherever the place changes from the switch before
            eff, prev, new = {}, None, {}
            for t in sorted(keyticks):
                m = measure(bank, aid, unit, R, clips, view, t, end)
                h = _held(old, t, {0})
                eff[t] = h if m is None else [h[0] + (m[0] if abs(m[0]) > 1 else 0), h[1] + (m[1] if abs(m[1]) > 1 else 0)]
                if t == 0 or eff[t] != prev:
                    new[t] = eff[t]
                prev = eff[t]
            offs[str(aid)] = {str(t): v for t, v in sorted(new.items())}
            print(aid, mode, f"{len(new) - 1} per-switch entries;", "places", sorted({tuple(v) for v in eff.values()}), flush=True)
            continue
        eff = {}
        for t in range(end):
            m = measure(bank, aid, unit, R, clips, view, t, end)
            h = _held(old, t, keyticks if mode == "keys" else {0})
            if m is None:
                eff[t] = h
                continue
            eff[t] = [h[0] + (m[0] if abs(m[0]) > 1 else 0), h[1] + (m[1] if abs(m[1]) > 1 else 0)]
        new = {}
        for t in range(end):
            if mode == "keys" and t in keyticks:
                v = eff[t] + ([old[t][2]] if len(old.get(t, [])) > 2 else [])
                if v[:2] != [0, 0] or len(v) > 2:
                    new[t] = v
            elif t == 0 or eff[t] != eff[t - 1]:
                new[t] = eff[t]
        if mode == "still":
            new[0] = eff[0]
            new[end] = eff[end - 1]          # the source clip's stop: the hurt's end key goes here
        between = sum(1 for t in new if t not in keyticks and t < end)
        offs[str(aid)] = {str(t): v for t, v in sorted(new.items())}
        print(aid, mode, f"{between} between-key entries;", "max move", max((abs(v[0]) + abs(v[1]) for v in eff.values()), default=0),
              flush=True)
    offs["_about"] = (offs.get("_about", "") + ("" if "TECDRPG4" in offs.get("_about", "") else
                      "; TECDRPG4 --per-tick: timeline motions also carry entries between the source keys (hold: the place from that "
                      "tick on), hurt 1061/1067 every change from tick 0 (hold) and an entry at the source clip's stop")
                      + ("" if "TECDRPG5" in offs.get("_about", "") else
                         "; TECDRPG5 --per-tick: idle 6001/6007 an entry at each source switch where the place changes (hold)"))
    table["offsets_source_true"] = offs
    path.write_text(json.dumps(table, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
