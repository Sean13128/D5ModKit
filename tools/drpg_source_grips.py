#!/usr/bin/env python3
"""DRPGGRIP1: d5lib/data/humanoid_grips_src/<look>.json -- the weapon mount of every D5 weapon-attack motion, read from the Disgaea
RPG look's own prefab and clips (docs/DRPG_SOURCE_FIELDS.md "Weapon holders", d5lib/drpggrips.py).

Per motion (drpggrips.MOTIONS: 2011 sword ... 2067 staff back) and source tick 0..end of the clip `<view>_<stem>`: the world
matrix of the equipped type's picture node under the holder the clip shows (`weapon_front` / `weapon_back`, picked by the
holder's `base` container, or the gun picture `gun_base/gun front` / `gun_back`, being active), in D5 bank coordinates (the
comparator's convention, rpgclipmap2.render_d5: ground point = the shadow's anchored y, back views mirrored), turned into the D5
mount of the canonical model animation (drpggrips.mount_from_picture) with the look's own hand point: the holder pivot in the
picture's frame, read from the prefab's static values.  Rows a linear interpolation reproduces (0.35 px / degrees) are dropped.

  python tools/drpg_source_grips.py --uid 232 [--uid ...] --assetbundle <.../assetbundle> \\
      --rpgclipmap2 Tools/review_evidence/rpgclipmap2.py [--out-dir DIR]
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
from d5lib import drpggrips  # noqa: E402

EPS = 0.004             # s after the tick: the comparator's sampling (drpg_keytimes.EPS)
HOLDERS = ("weapon_front", "weapon_back")
PICTURE = {11: "base/sword", 12: "base/spear", 13: "base/arrow", 15: "base/ax", 16: "base/wand"}
GUN = {"f": "gun_base/gun front", "b": "gun_base/gun_back"}


def walk(R, unit, clip, sec):
    """{path: (world 3x3 Unity y up, active)} of the holders and everything under them at `sec` of `clip` (None: prefab static)"""
    rig = unit["rig"]
    tr = unit["clips"][clip].get("tracks") if clip else None
    out = {}

    def rec(n, M, psize, ppivot, pact):
        s = R._state(n, tr, None, sec, None)
        act = pact and s["active"]
        if n.get("root"):
            px = py = 0.0
        else:
            x0, y0 = -ppivot[0] * psize[0], -ppivot[1] * psize[1]
            px = x0 + (n["amin"][0] + n["amax"][0]) / 2 * psize[0] + s["pos"][0]
            py = y0 + (n["amin"][1] + n["amax"][1]) / 2 * psize[1] + s["pos"][1]
        a = math.radians(s["rot"])
        L = np.array([[math.cos(a) * s["scale"][0], -math.sin(a) * s["scale"][1], px],
                      [math.sin(a) * s["scale"][0], math.cos(a) * s["scale"][1], py], [0, 0, 1.0]])
        W = M @ L
        if n["path"].split("/")[0] in HOLDERS:
            out[n["path"]] = (W, bool(act))
        for ch in n["children"]:
            rec(ch, W, s["size"], n["pivot"], act)
    rec(rig["root"], np.eye(3), (0, 0), (0.5, 0.5), True)
    return out


def hand_points(R, unit):
    """{type key: (x, y)} the holder pivot in each type picture's own frame (prefab static values): 11..16, '14f', '14b'"""
    st = walk(R, unit, None, 0.0)
    out = {}
    for h in HOLDERS:
        if h not in st:
            continue
        pivot = st[h][0][:, 2]
        gun_base = st.get(f"{h}/gun_base")
        for key, rel in list(PICTURE.items()) + [("14" + k, v) for k, v in GUN.items()]:
            p = st.get(f"{h}/{rel}")
            if p is not None and str(key) not in out:
                # the gun: the gun_base origin (some prefabs rest gun_base turned away from the holder; the gun clips
                # bring it back to the hand), the other types: the holder pivot
                at = gun_base[0][:, 2] if str(key).startswith("14") and gun_base is not None else pivot
                q = np.linalg.inv(p[0]) @ at
                out[str(key)] = (round(float(q[0]), 2), round(float(q[1]), 2))
    return out


def motion_rows(R, unit, aid, grip):
    nid, view, stem = drpggrips.MOTIONS[aid]
    clip = f"{view}_{stem}"
    c = unit["clips"].get(clip)
    if c is None or not c.get("tracks"):
        return None
    back = view == "back"
    foot = R.foot_y(unit)
    C = np.array([[-1.0 if back else 1.0, 0, 0], [0, -1.0, -foot], [0, 0, 1.0]])
    end = int(round(c["stop"] * 60))
    seq, last = [], None
    for t in range(0, end + 1):
        sec = min(t / 60.0 + EPS, max(0.0, c["stop"] - 1e-4))
        H = walk(R, unit, clip, sec)
        pick, gun = None, "f"
        for h in HOLDERS:
            if h not in H:
                continue
            if nid == 14:
                gf, gb = H.get(f"{h}/{GUN['f']}"), H.get(f"{h}/{GUN['b']}")
                if gb and gb[1] and not (gf and gf[1]):
                    cand, g = gb, "b"
                else:
                    cand, g = gf, "f"
                vis = bool(cand and cand[1])
            else:
                cand, g = H.get(f"{h}/{PICTURE[nid]}"), "f"
                base = H.get(f"{h}/base")
                vis = bool(H[h][1] and base and base[1])
            if cand is None:
                continue
            if vis or pick is None:
                pick = (cand[0], vis, g)
            if vis:
                break
        if pick is None:
            return None
        W, vis, gun = pick
        key = str(nid) if nid != 14 else "14" + gun
        M = drpggrips.mount_from_picture(C @ W, grip[key], nid)
        seq.append((t, M, vis, gun))
    keys = drpggrips._simplify([(t, M, v, g) for t, M, v, g in seq])
    rows = []
    for t, M, vis, gun, lerp in keys:
        rows.append([int(t), *(round(float(v), 4) for v in (M[0, 0], M[1, 0], M[0, 1], M[1, 1])),
                     round(float(M[0, 2]), 2), round(float(M[1, 2]), 2), 1 if vis else 0, 1 if lerp else 0, gun])
    return dict(node=nid, clip=clip, end=end, keys=rows)


def build(R, unit, uid):
    grip = hand_points(R, unit)
    missing = [k for k in [str(n) for n in PICTURE] + ["14f", "14b"] if k not in grip]
    if missing:
        raise ValueError(f"look {uid}: the prefab has no weapon picture node for {missing}")
    motions = {}
    for aid in drpggrips.MOTIONS:
        r = motion_rows(R, unit, aid, grip)
        if r:
            motions[str(aid)] = r
    return {"_about": f"weapon mounts of DRPG look {uid} read from its prefab's weapon holders (tools/drpg_source_grips.py, "
                      "DRPGGRIP1): per D5 weapon-attack motion [tick, a, b, c, d, x, y, shown, lerp, gun picture] = the D5 mount of "
                      "the canonical model animation (drpggrips.CANON), D5 bank coordinates, linear to the next row when lerp",
            "foot": R.foot_y(unit), "grip": grip, "motions": motions}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--uid", type=int, action="append", required=True)
    ap.add_argument("--assetbundle", required=True)
    ap.add_argument("--rpgclipmap2", required=True)
    ap.add_argument("--out-dir", type=Path, default=Path(drpggrips.DATA_DIR))
    a = ap.parse_args(argv)
    spec = importlib.util.spec_from_file_location("rpgclipmap2", a.rpgclipmap2)
    R = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(R)
    a.out_dir.mkdir(parents=True, exist_ok=True)
    bad = 0
    for uid in a.uid:
        try:
            unit = R.load_unit(uid, a.assetbundle)
            doc = build(R, unit, uid)
        except Exception as e:          # noqa: BLE001  one look's failure is reported, the others go on
            print(f"look {uid}: FAILED {e!r}", flush=True)
            bad += 1
            continue
        (a.out_dir / f"{uid}.json").write_text(json.dumps(doc, separators=(",", ":")) + "\n", encoding="utf-8")
        print(f"look {uid}: {len(doc['motions'])} motions, "
              f"{sum(len(m['keys']) for m in doc['motions'].values())} rows, grip {doc['grip']}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
