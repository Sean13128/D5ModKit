#!/usr/bin/env python3
"""DRPGGRIP1 audit and gate: does a built Disgaea RPG humanoid bank hold the weapon of its weapon attacks where the source does?

For each weapon-attack motion (d5lib/drpggrips.MOTIONS) and every tick, the bank's weapon node (the one that shows the weapon then)
is evaluated (world matrix, param picture shift taken out) and compared with the source mount: the look's
d5lib/data/humanoid_grips_src/<look>.json, or with --rpgclipmap2 + --assetbundle the mount recomputed from the prefab
(tools/drpg_source_grips.build), so a wrong data file fails too.  Per motion: position error (px), angle error (degrees, of
the model's blade axis), mirror mismatches, and ticks where one side shows the weapon and the other does not.

The tick of the bank is the tick of the source clip only on a bank built with the source timeline (--drpg-humanoid-timeline),
so the gate is meant for those builds; on any other bank the numbers say how far the template's D5 hand is from the source.

Gate (exit 1 on failure): every motion with source rows has position p100 <= --pos px, angle p100 <= --ang degrees, no mirror
mismatch and no visibility mismatch, over the ticks both sides show the weapon.

  python tools/drpg_grip_audit.py --bank anmNNNNN.lzs --uid 232 [--grips FILE] [--rpgclipmap2 R --assetbundle AB] [--json OUT]
"""
import argparse
import importlib.util
import json
import math
import sys
from pathlib import Path

import numpy as np

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))
from d5lib import anm, drpggrips, grips  # noqa: E402

POS_GATE, ANG_GATE = 2.0, 1.5       # integer key fields: x / y round to 1 px, rotation to 1 degree


def _axis(M):
    v = M[:2, :2] @ np.array([0.0, -1.0])
    return math.degrees(math.atan2(v[1], v[0]))


def bank_mount(fs, b, an, nid, t):
    """(world 3x3 of the canonical picture, shown, param) of motion `an`'s weapon node `nid` at tick t: the node that shows
    the weapon (several nodes of one id: D5's parent swap), param shift taken out; None when no node is reached"""
    states = grips.node_states(b, an, t)
    best = None
    for ni, d, p in b.walk(an.root):
        n = b.nodes[ni]
        if n.id != nid or not n.num_keys or ni not in states:
            continue
        keys = sorted(b.node_keys(n), key=lambda k: k.time)
        shown, k = drpggrips._template_state(b, keys, t)
        if k is None:
            continue
        if best is None or (shown and not best[1]):
            best = (states[ni][2], shown, b.params[k.param] if 0 <= k.param < len(b.params) else None)
    return best


def audit(bank, data, fs, motions=None):
    b = bank.blocks[0]
    by_id = {a.id: a for a in b.animations}
    out = {}
    for sid, mo in sorted((data.get("motions") or {}).items(), key=lambda kv: int(kv[0])):
        aid = int(sid)
        if motions and aid not in motions:
            continue
        an = by_id.get(aid)
        if an is None:
            out[aid] = dict(missing=True)
            continue
        nid = drpggrips.MOTIONS[aid][0]
        info = anm.animation_info(b, an)
        end = min(int(mo["end"]), max(info["length"], 0))
        pos, ang, flips, vis_bad, n = [], [], 0, [], 0
        for t in range(0, end + 1):
            W, shown, gun = drpggrips.world_at(mo["keys"], t)
            m = bank_mount(fs, b, an, nid, t)
            if m is None:
                if shown:
                    vis_bad.append(t)
                continue
            E, bshown, prm = m
            if bshown != shown:
                vis_bad.append(t)
            if not (bshown and shown):
                continue
            off = drpggrips.param_offset(fs, nid, prm, gun)
            E = E @ np.array([[1, 0, off[0]], [0, 1, off[1]], [0, 0, 1.0]])
            n += 1
            pos.append(float(np.hypot(*(E[:2, 2] - W[:2, 2]))))
            ang.append(abs((_axis(E) - _axis(W) + 180) % 360 - 180))
            if np.sign(np.linalg.det(E[:2, :2])) != np.sign(np.linalg.det(W[:2, :2])):
                flips += 1
        r = dict(node=nid, clip=mo.get("clip"), ticks=n, vis_mismatch=len(vis_bad), vis_ticks=vis_bad[:12], flips=flips)
        if pos:
            r.update(pos_p50=round(float(np.median(pos)), 2), pos_p90=round(float(np.percentile(pos, 90)), 2),
                     pos_max=round(max(pos), 2), ang_p50=round(float(np.median(ang)), 2),
                     ang_p90=round(float(np.percentile(ang, 90)), 2), ang_max=round(max(ang), 2))
        out[aid] = r
    return out


def gate(res, pos=POS_GATE, ang=ANG_GATE):
    """[failure strings] of an audit result"""
    bad = []
    for aid, r in sorted(res.items()):
        if r.get("missing"):
            bad.append(f"{aid}: motion missing from the bank")
            continue
        if r["vis_mismatch"]:
            bad.append(f"{aid}: weapon shown / hidden unlike the source on {r['vis_mismatch']} ticks (first {r['vis_ticks'][:4]})")
        if r["flips"]:
            bad.append(f"{aid}: weapon mirrored unlike the source on {r['flips']} ticks")
        if r.get("pos_max", 0) > pos:
            bad.append(f"{aid}: position off by up to {r['pos_max']} px (gate {pos})")
        if r.get("ang_max", 0) > ang:
            bad.append(f"{aid}: angle off by up to {r['ang_max']} degrees (gate {ang})")
        if not r["ticks"]:
            bad.append(f"{aid}: no tick where both show the weapon")
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--bank", required=True, help="built bank (anmNNNNN.lzs or .anm)")
    ap.add_argument("--uid", type=int, required=True, help="the DRPG look")
    ap.add_argument("--grips", help="source grips file (default d5lib/data/humanoid_grips_src/<uid>.json)")
    ap.add_argument("--rpgclipmap2", help="with --assetbundle: recompute the source mount from the prefab instead of the file")
    ap.add_argument("--assetbundle")
    ap.add_argument("--game", required=True, help="Disgaea 5 folder for the weapon models (a clean copy)")
    ap.add_argument("--pos", type=float, default=POS_GATE)
    ap.add_argument("--ang", type=float, default=ANG_GATE)
    ap.add_argument("--report-only", action="store_true", help="print the numbers, exit 0")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args(argv)
    if a.rpgclipmap2 and a.assetbundle:
        spec = importlib.util.spec_from_file_location("rpgclipmap2", a.rpgclipmap2)
        R = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(R)
        sys.path.insert(0, str(KIT / "tools"))
        import drpg_source_grips as S
        data = S.build(R, R.load_unit(a.uid, a.assetbundle), a.uid)
    else:
        data = json.loads(Path(a.grips).read_text()) if a.grips else drpggrips.load(a.uid)
    if data is None:
        print(f"look {a.uid}: no source grips file")
        return 1
    from d5lib.gamefs import GameFS
    fs = GameFS(a.game)
    bank = anm.load(Path(a.bank).read_bytes())
    res = audit(bank, data, fs)
    for aid, r in sorted(res.items()):
        print(aid, json.dumps(r))
    bad = gate(res, a.pos, a.ang)
    if a.json:
        a.json.write_text(json.dumps(dict(uid=a.uid, bank=str(a.bank), motions={str(k): v for k, v in res.items()},
                                          failures=bad), indent=1) + "\n")
    print("GATE", "PASS" if not bad else "FAIL")
    for x in bad:
        print("  " + x)
    return 0 if (a.report_only or not bad) else 1


if __name__ == "__main__":
    sys.exit(main())
