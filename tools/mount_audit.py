#!/usr/bin/env python3
"""Weapon mount audit: where a built pack holds each weapon compared with the source game (MOUNTAUDIT1, 2026-12-19).

    python tools/mount_audit.py GAME MODS_DIR [--only PACK,...] [--gate] [--json OUT] [--pictures]
                                [--source-root DIR] [--d5-root DIR] [--selftest]

GAME is d4, dd2 or d1c.  Report and gate; docs/MOUNT_AUDIT.md.  Read-only; needs no game process.

A humanoid's weapon is not part of its picture.  Each motion carries attachment ("mount") nodes: 11 sword, 12 spear,
13 bow, 14 gun, 15 axe, 16 staff (slot A, the hand), 111-116 the same in slot B, 10 a special mount, 17 a seventh.
The engine draws the equipped weapon's own model on the node, grip point on the node's origin, turned and mirrored
with the node; the key's ``param`` names the model motion (1, 11, 21, 31 ...).  What the source game holds there is
data the importer must carry; a pack that keeps the Disgaea 5 mount instead draws the weapon somewhere else.

Measure 1 (mount): for every motion of the pack that has a source twin (D4 / DD2: the same id; D1C:
``d1crig.D5_TO_D1C``) and every mount node, at every key time of either side and the midpoint between neighbouring
times: world position, rotation, mirror, shown / hidden and the model motion ``param``, with both sides evaluated
through the stubs the game plays (1001 -> the body's own 6001).  A state is *equal* when both sides hide the node, or
position <= 0.5 px, rotation <= 1 degree, the same mirror, shown state and param.

Measure 2 (picture, ``--pictures``): per weapon type, where the weapon's PICTURE lands.  The source's own model of that
type, played on the model motion the source key names, on the source mount, against the model Disgaea 5 draws (the
base model of the type) on the pack's mount and the model motion the pack key names.  Reported in body space: the grip
(the node origin), the two ends of the picture's long axis (hilt = the end nearer the grip, tip) and the share of the
picture's length behind the grip.  A mount that equals the source's can still put a different picture where the hand
is when the two games' models are cut with different grips; this measure is for that.

Gate (``--gate``): exit 1 when a pack has any non-equal (motion, node, time) in measure 1 (``--allow-param`` accepts
param-only differences), a pack the audit cannot read, or a game with no pack at all.  ``--max-tip PX`` also fails a
pack whose worst picture tip error (measure 2) is above PX.  ``--selftest`` runs the negative control: the first
audited pack with one mount track nudged by 3 px must fail; the tool exits 1 when it does not.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))

from d5lib import anm, grips  # noqa: E402

TOL_POS = 0.5
TOL_ROT = 1.0
TYPES = {11: 'sword', 12: 'spear', 13: 'bow', 14: 'gun', 15: 'axe', 16: 'staff'}
MOUNT_IDS = frozenset([10, 17] + list(range(11, 17)) + list(range(110, 118)))
BANK_DIR = Path('files/Anime/ANM_HI_JP.dat')
D5_SOURCE = Path('/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)')


def node_type(nid):
    """'sword' ... 'staff' for 11-16 and 111-116, 'special' for 10 / 110, 'mount17' for 17 / 117"""
    n = nid % 100
    return TYPES.get(n, 'special' if n == 10 else 'mount17')


# ------------------------------------------------------------------------------------------------ evaluation
def _relevant(b):
    """node indices on a path from a root to a mount node or to a 0x100 key (cached on the block)"""
    cache = getattr(b, '_mount_relevant', None)
    if cache is not None:
        return cache
    parent, head = {}, {}
    for i, n in enumerate(b.nodes):
        if n.child >= 0:
            parent.setdefault(n.child, i)
        if n.next >= 0:
            head.setdefault(n.next, i)
    keep = set()
    for i, n in enumerate(b.nodes):
        if n.id in MOUNT_IDS or any(anm.is_nested(k) for k in b.node_keys(n)):
            j = i
            while j >= 0 and j not in keep:
                keep.add(j)
                j = head.get(j, parent.get(j, -1))
    b._mount_relevant = keep
    return keep


def mount_states(f, aid, t, _depth=0):
    """[(node id, world 3x3 matrix, shown, model motion id or None)] of every mount node of animation ``aid`` at frame
    ``t``, in walk order, as the game draws it: node root+1 and its children; a stub (1001 -> 6001) shows the animation
    its 0x100 key names with a clock that starts at the key.  ``shown`` is the key-flag state (grips._visible: flag
    high byte 1 shows, 2 hides, from that key on)."""
    bi, ai = anm._resolve_anim(f, ('id', aid))
    b = f.blocks[bi]
    a = b.animations[ai]
    nest = _depth < 3 and anm.is_stub(f, bi, ai)
    keep = _relevant(b)
    out = []

    def rec(ni, pm, seen, siblings):
        while 0 <= ni < len(b.nodes) and ni not in seen:
            seen.add(ni)
            n = b.nodes[ni]
            if ni in keep:
                ks = b.node_keys(n)
                m = pm
                act = anm._active_key(ks, t) if ks else None
                if act is not None:
                    k, nx, fr = act
                    vals, _pts, _col = anm._key_state(b, n, k, nx, fr)
                    m = pm @ anm._mat(*vals)
                    if n.id in MOUNT_IDS:
                        prm = b.params[k.param] if 0 <= k.param < len(b.params) else None
                        out.append((n.id, m, bool(grips._visible(ks, t)), prm))
                    elif nest and anm.is_nested(k):
                        sub = b.params[k.param] if 0 <= k.param < len(b.params) else None
                        if sub is not None and sub != a.id and anm.has_animation(f, sub):
                            for nid, sm, shown, prm in mount_states(f, sub, max(0.0, t - k.time), _depth + 1):
                                out.append((nid, m @ sm, shown, prm))
                if (not ks or act is not None) and n.child >= 0:
                    rec(n.child, m, seen, True)
            if not siblings:
                break
            ni = n.next

    rec(a.root + 1, np.eye(3), set(), False)
    return out


def has_mounts(f, aid, _depth=0):
    """True when animation ``aid`` (or the animation a stub shows) has a mount node with keys"""
    bi, ai = anm._resolve_anim(f, ('id', aid))
    b = f.blocks[bi]
    a = b.animations[ai]
    stub = _depth < 3 and anm.is_stub(f, bi, ai)
    for ni, _d, _p in b.walk(a.root):
        n = b.nodes[ni]
        if n.id in MOUNT_IDS and n.num_keys:
            return True
        if stub:
            for k in b.node_keys(n):
                if anm.is_nested(k) and 0 <= k.param < len(b.params):
                    sub = b.params[k.param]
                    if sub != a.id and anm.has_animation(f, sub) and has_mounts(f, sub, _depth + 1):
                        return True
    return False


def key_times(f, aid, _depth=0):
    """sorted key times of ``aid`` inside its loop; a stub adds its target's key times shifted to the spawn key"""
    bi, ai = anm._resolve_anim(f, ('id', aid))
    b = f.blocks[bi]
    a = b.animations[ai]
    ts = set(anm.frame_times(f, ('id', aid)))
    if _depth < 3 and anm.is_stub(f, bi, ai):
        for ni, _d, _p in b.walk(a.root):
            for k in b.node_keys(b.nodes[ni]):
                if anm.is_nested(k) and 0 <= k.param < len(b.params):
                    sub = b.params[k.param]
                    if sub != a.id and anm.has_animation(f, sub):
                        ts |= {k.time + s for s in key_times(f, sub, _depth + 1)}
    return sorted(ts)


def sample_times(*lists):
    """key times of every side, plus the midpoint of each neighbouring pair (an interpolated key moves between them)"""
    base = sorted({int(t) for lst in lists for t in lst})
    out = set(base)
    for a, b in zip(base, base[1:]):
        if b - a >= 2:
            out.add((a + b) / 2.0)
    return sorted(out)


# ------------------------------------------------------------------------------------------------ comparison
def decompose(m):
    """(x, y, rotation deg of the x axis, mirrored)"""
    return float(m[0, 2]), float(m[1, 2]), math.degrees(math.atan2(m[1, 0], m[0, 0])), bool(np.linalg.det(m[:2, :2]) < 0)


def _wrap(d):
    return abs((d + 180.0) % 360.0 - 180.0)


def compare_state(s, p):
    """one mount of each side (None = the node has no active key on that side) -> dict(dpos, drot, flip, shown, param,
    absent, equal).  Two hidden mounts are equal whatever their matrices."""
    if s is None or p is None:
        one = s or p
        shown = bool(one[2])
        return dict(dpos=0.0, drot=0.0, flip=False, shown=False, param=False, absent=shown, equal=not shown)
    if not s[2] and not p[2]:
        return dict(dpos=0.0, drot=0.0, flip=False, shown=False, param=False, absent=False, equal=True)
    sx, sy, sr, sf = decompose(s[1])
    px, py, pr, pf = decompose(p[1])
    dpos = math.hypot(sx - px, sy - py)
    drot = _wrap(sr - pr)
    flip = sf != pf
    shown = bool(s[2]) != bool(p[2])
    param = s[3] is not None and s[3] != p[3]      # a source key whose param index is past the table has no param to compare
    equal = dpos <= TOL_POS and drot <= TOL_ROT and not flip and not shown and not param
    return dict(dpos=dpos, drot=drot, flip=flip, shown=shown, param=param, absent=False, equal=equal)


def _group(states):
    g = defaultdict(list)
    for nid, m, shown, prm in states:
        g[nid].append((nid, m, shown, prm))
    return g


def compare_motion(src_view, src_aid, pack_view, pack_aid, times=None):
    """{node id: row} comparing the mounts of one source motion and one pack motion at every sample time.

    row: n (states compared), bad (states not equal), pos / rot (worst), flip / shown / param / absent (state counts),
    first_bad and worst_t (times), shown_n (states where either side shows the node), params ({'source>pack': count}
    of the differing model motions)"""
    if times is None:
        times = sample_times(key_times(src_view, src_aid), key_times(pack_view, pack_aid))
    rows = {}
    for t in times:
        a = _group(mount_states(src_view, src_aid, t))
        b = _group(mount_states(pack_view, pack_aid, t))
        for nid in sorted(set(a) | set(b)):
            sl, pl = a.get(nid, []), b.get(nid, [])
            for i in range(max(len(sl), len(pl))):
                s = sl[i] if i < len(sl) else None
                p = pl[i] if i < len(pl) else None
                c = compare_state(s, p)
                r = rows.setdefault(nid, dict(n=0, bad=0, pos=0.0, rot=0.0, flip=0, shown=0, param=0, absent=0,
                                              first_bad=None, worst_t=None, shown_n=0, params={}))
                r['n'] += 1
                r['shown_n'] += bool((s and s[2]) or (p and p[2]))
                if c['dpos'] >= r['pos']:
                    r['pos'], r['worst_t'] = c['dpos'], t
                r['rot'] = max(r['rot'], c['drot'])
                r['flip'] += c['flip']
                r['shown'] += c['shown']
                r['param'] += c['param']
                if c['param'] and s and p:
                    key = f'{s[3]}>{p[3]}'
                    r['params'][key] = r['params'].get(key, 0) + 1
                r['absent'] += c['absent']
                if not c['equal']:
                    r['bad'] += 1
                    if r['first_bad'] is None:
                        r['first_bad'] = t
    return rows


def audit_views(src_view, pack_view, twin, only=None, report_missing=True):
    """{pack motion id: dict(source=id, nodes={node id: row})} for every motion id of ``pack_view`` that has a twin
    (``twin(pack id)`` -> source id or None) and a mount on either side.  Source motions with mounts that no pack motion
    plays are listed under the key 'missing:<source id>' (``report_missing``; a game whose twin map is partial, D1C,
    leaves its source-only motions out: the pack is not meant to play them)."""
    out = {}
    pack_ids = sorted({an.id for _bi, _ai, an in pack_view.all_animations()})
    twins = {}
    for aid in pack_ids:
        sid = twin(aid)
        if sid is None or not anm.has_animation(src_view, sid):
            continue
        twins.setdefault(sid, aid)
        if only is not None and aid not in only:
            continue
        if not has_mounts(src_view, sid) and not has_mounts(pack_view, aid):
            continue
        out[aid] = dict(source=sid, nodes=compare_motion(src_view, sid, pack_view, aid))
    if only is None and report_missing:
        for sid in sorted({an.id for _bi, _ai, an in src_view.all_animations()} - set(twins)):
            if sid in set(twin(a) for a in pack_ids):
                continue
            if has_mounts(src_view, sid):
                out[f'missing:{sid}'] = dict(source=sid, nodes={}, missing=True)
    return out


def summarize(rows):
    """per node, per type and total counts of an ``audit_views`` result"""
    z = lambda: dict(motions=0, equal=0, bad_states=0, states=0, pos=0.0, rot=0.0, param=0, shown=0, flip=0, absent=0)  # noqa: E731
    per_node = defaultdict(z)
    for aid, row in rows.items():
        if row.get('missing'):
            continue
        for nid, r in row['nodes'].items():
            s = per_node[nid]
            s['motions'] += 1
            s['equal'] += r['bad'] == 0
            s['bad_states'] += r['bad']
            s['states'] += r['n']
            s['pos'] = max(s['pos'], r['pos'])
            s['rot'] = max(s['rot'], r['rot'])
            for k in ('param', 'shown', 'flip', 'absent'):
                s[k] += r[k]
    per_type = defaultdict(lambda: dict(motions=0, equal=0, pos=0.0, rot=0.0, param=0))
    for nid, s in per_node.items():
        t = per_type[node_type(nid)]
        t['motions'] += s['motions']
        t['equal'] += s['equal']
        t['param'] += s['param']
        t['pos'] = max(t['pos'], s['pos'])
        t['rot'] = max(t['rot'], s['rot'])
    return dict(per_node={k: v for k, v in sorted(per_node.items())}, per_type=dict(per_type),
                motions=sum(1 for r in rows.values() if not r.get('missing')),
                motions_bad=[aid for aid, r in rows.items() if not r.get('missing') and any(
                    x['bad'] for x in r['nodes'].values())],
                missing=[r['source'] for r in rows.values() if r.get('missing')])


def gate(rows, allow_param=False):
    """(ok, reason) for one pack's rows"""
    if not any(not r.get('missing') for r in rows.values()):
        return False, 'no motion with mounts to compare'
    bad = []
    for aid, row in rows.items():
        if row.get('missing'):
            bad.append(f"{row['source']}:missing")
            continue
        for nid, r in row['nodes'].items():
            if not r['bad']:
                continue
            if allow_param and not (r['pos'] > TOL_POS or r['rot'] > TOL_ROT or r['flip'] or r['shown'] or r['absent']):
                continue
            bad.append(f'{aid}/{nid}')
    if bad:
        return False, f'{len(bad)} motion/node pair(s) differ: ' + ', '.join(bad[:8]) + (' ...' if len(bad) > 8 else '')
    return True, 'every compared mount equals the source'


# ------------------------------------------------------------------------------------------------ picture measure
def model_box(model, wid):
    """The picture of a weapon model (AnmFile, block 0) on its motion ``wid`` at time 0, in model space: dict(hilt, tip,
    length, behind).  The long axis is the first principal axis of the drawn cells' corners; hilt is its end nearer
    the grip (the model's origin), tip the other; ``behind`` is the share of the length from the hilt to the grip
    (0 = the grip is at the hilt end); ``fallback`` when the model has no motion ``wid`` and the game's first motion is
    drawn instead (grips.evaluate).  None when the motion draws nothing."""
    wb = model.blocks[0]
    asked = wid
    if not any(x.id == wid for x in wb.animations):
        wid = wb.animations[0].id
    items = anm.evaluate(model, ('id', wid), 0)
    pts = [it.quad for it in items if it.cell is not None and it.cell.w and it.cell.h]
    if not pts:
        return None
    p = np.concatenate(pts)
    c = p.mean(0)
    axis = np.linalg.svd(p - c, full_matrices=False)[2][0]
    proj = (p - c) @ axis
    lo, hi = float(proj.min()), float(proj.max())
    ends = sorted([c + axis * lo, c + axis * hi], key=lambda e: float(np.hypot(*e)))
    hilt, tip = ends[0], ends[1]
    d = tip - hilt
    n = float(np.hypot(*d)) or 1.0
    return dict(hilt=hilt, tip=tip, length=hi - lo, behind=float((-hilt) @ d / n) / n, wid=wid,
                fallback=asked != wid)


def _pt(m, p):
    return (m @ np.array([p[0], p[1], 1.0]))[:2]


def picture_rows(src_view, pack_view, twin, src_models, d5_models, only=None):
    """{type name: [row]}: for every shown source mount of a weapon type, the source picture against the pack's.
    Row keys: aid, t, node, src_param, pack_param, grip / hilt / tip (px between the two pictures' points in body
    space), axis (degrees between the two long axes), behind_src / behind_pack, len_src / len_pack; ``missing`` when the
    pack does not show that node."""
    rows = defaultdict(list)
    pack_ids = sorted({an.id for _bi, _ai, an in pack_view.all_animations()})
    boxes = {}

    def box(key, model, wid):
        k = key + (wid,)
        if k not in boxes:
            boxes[k] = model_box(model, wid)
        return boxes[k]

    for aid in pack_ids:
        sid = twin(aid)
        if sid is None or not anm.has_animation(src_view, sid) or (only is not None and aid not in only):
            continue
        if not has_mounts(src_view, sid):
            continue
        for t in sample_times(key_times(src_view, sid), key_times(pack_view, aid)):
            a = _group(mount_states(src_view, sid, t))
            b = _group(mount_states(pack_view, aid, t))
            for nid in sorted(a):
                typ = nid % 100
                if typ not in TYPES or typ not in src_models or typ not in d5_models:
                    continue
                for i, (_n, sm, sshown, sprm) in enumerate(a[nid]):
                    if not sshown:
                        continue
                    sb = box(('s', typ), src_models[typ], sprm)
                    if sb is None:
                        continue
                    row = dict(aid=aid, t=t, node=nid, src_param=sprm)
                    pl = b.get(nid, [])
                    if i >= len(pl) or not pl[i][2]:
                        row['missing'] = True
                        rows[TYPES[typ]].append(row)
                        continue
                    _n, pm, _s, pprm = pl[i]
                    pb = box(('p', typ), d5_models[typ], pprm)
                    if pb is None:
                        continue
                    sp = [_pt(sm, sb['hilt']), _pt(sm, sb['tip'])]
                    pp = [_pt(pm, pb['hilt']), _pt(pm, pb['tip'])]
                    if abs(sb['behind'] - 0.5) < 0.05 and abs(pb['behind'] - 0.5) < 0.05:
                        # a weapon cut symmetrically about its grip (a bow): its two ends are interchangeable
                        if sum(np.hypot(*(a - c)) for a, c in zip(sp, pp[::-1])) < sum(
                                np.hypot(*(a - c)) for a, c in zip(sp, pp)):
                            pp = pp[::-1]
                    (sh, st), (ph, pt) = sp, pp
                    ang = math.degrees(math.atan2((st - sh)[1], (st - sh)[0]) - math.atan2((pt - ph)[1], (pt - ph)[0]))
                    row.update(pack_param=pprm, grip=float(np.hypot(*(_pt(sm, (0, 0)) - _pt(pm, (0, 0))))),
                               tip=float(np.hypot(*(st - pt))), hilt=float(np.hypot(*(sh - ph))), axis=_wrap(ang),
                               behind_src=sb['behind'], behind_pack=pb['behind'], len_src=sb['length'],
                               len_pack=pb['length'], fallback=bool(sb['fallback'] or pb['fallback']))
                    rows[TYPES[typ]].append(row)
    return rows


def picture_summary(rows):
    """per type: worst / median grip, hilt, tip (px) and axis (deg) errors over the states whose two models both have the
    motion the key names (``fallback`` states, where a model lacks it, are counted apart)"""
    out = {}
    for typ, lst in rows.items():
        ok = [r for r in lst if 'tip' in r and not r['fallback']]
        d = dict(states=len(lst), missing=sum(1 for r in lst if r.get('missing')),
                 fallback=sum(1 for r in lst if r.get('fallback')))
        if ok:
            for k in ('grip', 'hilt', 'tip', 'axis'):
                v = np.array([r[k] for r in ok])
                d[k + '_max'] = float(v.max())
                d[k + '_med'] = float(np.median(v))
            d['motions_tip_over_5'] = sorted({r['aid'] for r in ok if r['tip'] > 5})
            d['behind_src'] = float(np.median([r['behind_src'] for r in ok]))
            d['behind_pack'] = float(np.median([r['behind_pack'] for r in ok]))
            d['by_param'] = {}
            for prm in sorted({r['src_param'] for r in ok}, key=lambda x: (x is None, x)):
                sub = [r for r in ok if r['src_param'] == prm]
                d['by_param'][str(prm)] = dict(n=len(sub), tip=max(r['tip'] for r in sub),
                                               hilt=max(r['hilt'] for r in sub), axis=max(r['axis'] for r in sub))
            d['worst'] = max(ok, key=lambda r: r['tip'])
        out[typ] = d
    return out


FAMILY_PARAMS = (1, 11, 21, 31)


def family_table(models, params=FAMILY_PARAMS):
    """{(type name, param): dict(n, cx, cy, cx_range, cy_range, length)} for a family of weapon models
    (``models``: {sprite number: AnmFile}, the number's hundreds giving the type: 31xx sword ... 36xx staff): the picture
    centre relative to the grip, median over the family and its range.  The base model of a type is one item among many;
    a per-type grip difference between two games shows in the families, not in one pair of base models."""
    out = {}
    for typ, name in TYPES.items():
        members = [m for n, m in sorted(models.items()) if (n // 100) % 10 == typ - 10]
        for prm in params:
            pts = []
            for m in members:
                b = model_box(m, prm)
                if b is not None and not b['fallback']:
                    c = (b['hilt'] + b['tip']) / 2
                    pts.append((float(c[0]), float(c[1]), b['length']))
            if pts:
                a = np.array(pts)
                out[(name, prm)] = dict(n=len(pts), cx=float(np.median(a[:, 0])), cy=float(np.median(a[:, 1])),
                                        cx_range=[float(a[:, 0].min()), float(a[:, 0].max())],
                                        cy_range=[float(a[:, 1].min()), float(a[:, 1].max())],
                                        length=float(np.median(a[:, 2])))
    return out


def family_report(src, d5):
    """lines comparing two family tables (source game, Disgaea 5)"""
    lines = ['type/param  models(src,D5)  picture centre vs grip: source (x,y) D5 (x,y)  delta   ranges source x / D5 x']
    for key in sorted(set(src) & set(d5), key=lambda k: (list(TYPES.values()).index(k[0]), k[1])):
        a, b = src[key], d5[key]
        lines.append(f"{key[0]:<6}/{key[1]:<3} {a['n']:>4},{b['n']:<4}  ({a['cx']:6.1f},{a['cy']:6.1f})  ({b['cx']:6.1f},{b['cy']:6.1f})"
                     f"  ({a['cx'] - b['cx']:5.1f},{a['cy'] - b['cy']:5.1f})   [{a['cx_range'][0]:.0f},{a['cx_range'][1]:.0f}] / "
                     f"[{b['cx_range'][0]:.0f},{b['cx_range'][1]:.0f}]")
    return lines


# ------------------------------------------------------------------------------------------------ negative control
def nudge(bank, aid, node_id, dx=3.0, dy=0.0):
    """a deep copy of ``bank`` in which the mount node ``node_id`` of motion ``aid`` sits (dx, dy) px away in its parent's
    space at every key (the first such node in the animation's own tree; stubs are not followed)"""
    out = copy.deepcopy(bank)
    for b in out.blocks:
        for an in b.animations:
            if an.id != aid:
                continue
            for ni, _d, _p in b.walk(an.root):
                n = b.nodes[ni]
                if n.id != node_id or not n.num_keys:
                    continue
                moved = {}
                for ki in range(n.first_key, n.first_key + n.num_keys):
                    xi = b.keys[ki].xform
                    if xi not in moved:
                        new = copy.copy(b.transforms[xi])
                        new.x += int(dx)
                        new.y += int(dy)
                        b.transforms.append(new)
                        moved[xi] = len(b.transforms) - 1
                    b.keys[ki].xform = moved[xi]
                return out
    raise KeyError(f'motion {aid} has no mount node {node_id} of its own')


# ------------------------------------------------------------------------------------------------ games
class D4Game:
    name = 'd4'
    report_missing = True

    def __init__(self, source_root=None):
        from tools import d4_motion_audit as A
        self.A = A
        self.src = A.Source(source_root or A.SOURCE_ROOT)
        self._views = {}

    def packs(self, mods):
        out = []
        for p in self.A.d4_packs(mods):
            if 'error' in p:
                out.append(dict(folder=p['folder'], error=p['error']))
                continue
            info = self.A.pack_info(self.src, p)
            if info['humanoid']:
                out.append(dict(folder=p['folder'], bank=p['bank'], info=info, kind=p['kind']))
        return out

    def source_view(self, pack):
        body = pack['info']['body']
        if body not in self._views:
            self._views[body] = self.A.source_view(self.src, pack['info'])
        return self._views[body]

    def twin(self, pack):
        return lambda aid: aid

    def source_models(self):
        return {t: self.src.anm(3100 + 100 * (t - 11)) for t in TYPES}

    def source_families(self):
        self.src.anm(3100)                                      # opens the archive
        pack = self.src.data._anm_pack
        names = pack.members() if callable(pack.members) else pack.members
        nums = sorted(int(str(n)[3:8]) for n in names if str(n).startswith('anm') and str(n)[3:8].isdigit()
                      and 3100 <= int(str(n)[3:8]) < 3700)
        return {n: self.src.anm(n) for n in nums}


class DD2Game:
    name = 'dd2'
    report_missing = True

    def __init__(self, source_root=None, data=None):
        from d5lib import dd2source
        from d5lib.importers import _dd2_baseline as base, _dd2_prepare as prep, _dd2_source as sources
        sys.path.insert(0, str(sources.forge_root()))
        from forge import nisfiles
        self.base, self.prep, self.nis = base, prep, nisfiles
        self.data = data or sources.data_dir(source_root)
        self.tables = dd2source.Tables(dd2source.Nispack(self.data.path('START_4.dat').read_bytes()))
        self.leases = base.leases()
        self._bodies = {}
        self._common = None

    def member(self, number):
        """a DD2 anm member as a kit AnmFile with the pivot index where the kit reads it (what hybrid() feeds on)"""
        from d5lib import d2anm
        raw = self.nis.expand(self.prep.archive_member(self.data, 'ANM_HI', f'anm{int(number):05d}.lzs')[0])
        f = self.base.to_d5_images(self.base.decode_dd2(raw))
        d2anm.swap_pivots(f)
        return f

    def packs(self, mods):
        out = []
        for d in sorted(Path(mods).iterdir()):
            lease = self.leases.get(d.name)
            if not d.is_dir() or lease is None or lease.get('parked') or lease['body_kind'] != 'humanoid':
                continue
            bank = d / BANK_DIR / f"anm{lease['physical']:05d}.lzs"
            if bank.is_file():
                out.append(dict(folder=d.name, bank=bank, kind=lease['kind'],
                                body=self.tables.chars[lease['source_id']]['body']))
            else:
                out.append(dict(folder=d.name, error=f'bank {bank.name} missing'))
        return out

    def source_view(self, pack):
        body = pack['body']
        if body not in self._bodies:
            if self._common is None:
                self._common = self.member(1)
            b = self.member(body)
            mb = copy.copy(self._common.blocks[0])
            bb = copy.copy(b.blocks[0])
            mb.tex_base = mb.pal_base = bb.tex_base = bb.pal_base = 0
            # the body's own 6001 / 6007 first, then the shared block anm00001 (as D4 and D1C)
            self._bodies[body] = anm.AnmFile([bb, mb], b.textures, b.palettes)
        return self._bodies[body]

    def twin(self, pack):
        return lambda aid: aid

    def source_models(self):
        return {t: self.member(3100 + 100 * (t - 11)) for t in TYPES}

    def source_families(self):
        out = {}
        for n in range(3100, 3700):
            try:
                out[n] = self.member(n)
            except Exception:                                   # noqa: BLE001 - a number the archive does not hold
                pass
        return out


class D1CGame:
    name = 'd1c'
    report_missing = False     # D1C-only motions have no D5 id (d1crig.D5_TO_D1C): the rig does not ship them

    def __init__(self, source_root=None, cache=None):
        from tools import d1c_motion_audit as A
        from d5lib import d1crig
        self.A, self.rig = A, d1crig
        self.src = A.Source(cache)
        self._views = {}

    def packs(self, mods):
        out = []
        for p in self.A.d1c_packs(mods):
            if self.rig.humanoid_on_block1(p['character_id']):
                out.append(dict(folder=p['folder'], bank=p['bank'], body=p['body'], character_id=p['character_id'],
                                kind='d1c', rig=p['rig']))
        return out

    def source_view(self, pack):
        body = pack['body']
        if body not in self._views:
            self._views[body] = self.A.combined(self.src.body(1), self.src.body(body))
        return self._views[body]

    def twin(self, pack):
        m = self.rig.D5_TO_D1C
        return lambda aid: m.get(aid)

    def source_models(self):
        # D1C weapon blocks: 9201 sword, 9301 spear, 9401 bow, 9501 gun, 9601 axe, 9701 staff
        return {t: self.src.body(9201 + 100 * (t - 11)) for t in TYPES}

    def source_families(self):
        out = {}
        for t in TYPES:
            for k in range(1, 100):
                try:
                    out[3000 + 100 * (t - 10) + k] = self.src.body(9200 + 100 * (t - 11) + k)
                except Exception:                               # noqa: BLE001 - a block the pack does not hold
                    pass
        return out


GAMES = {'d4': D4Game, 'dd2': DD2Game, 'd1c': D1CGame}


def d5_models(root=None):
    """{node id 11-16: the Disgaea 5 base weapon model} read from a clean Disgaea 5 copy"""
    from d5lib import gamefs
    fs = gamefs.GameFS(str(root or D5_SOURCE))
    return {t: grips.weapon_sprite(fs, t) for t in TYPES}


def d5_families(root=None):
    """{sprite number 3100-3699: AnmFile} of every Disgaea 5 weapon model"""
    from d5lib import gamefs, sprites
    fs = gamefs.GameFS(str(root or D5_SOURCE))
    return {n: anm.load(fs.read(sprites.sprite_vpath(fs, n, 'EN'))) for n in sprites.all_sprite_numbers(fs)
            if 3100 <= n < 3700}


# ------------------------------------------------------------------------------------------------ driver
def audit_pack(game, pack, models=None, only=None):
    """dict(rows, summary[, pictures]) for one pack of ``game``; ``models`` = (source models, D5 models) adds measure 2"""
    pack_view = anm.load(pack['bank'])
    src_view = game.source_view(pack)
    twin = game.twin(pack)
    rows = audit_views(src_view, pack_view, twin, only, game.report_missing)
    res = dict(rows=rows, summary=summarize(rows))
    if models:
        res['pictures'] = picture_summary(picture_rows(src_view, pack_view, twin, models[0], models[1], only))
    return res


def report_lines(name, res):
    s = res['summary']
    out = [f"{name}: {s['motions']} motions with mounts, {len(s['motions_bad'])} differ"
           + (f"; source motions with mounts the pack lacks: {s['missing']}" if s['missing'] else '')]
    for typ in ('sword', 'spear', 'bow', 'gun', 'axe', 'staff', 'special', 'mount17'):
        t = s['per_type'].get(typ)
        if t:
            out.append(f"    {typ:<8} equal {t['equal']:>3} of {t['motions']:<3} worst {t['pos']:6.1f} px {t['rot']:6.1f} deg"
                       f"  param diffs {t['param']}")
    return out


def selftest(game, pack):
    """the negative control: one mount track of one pack moved 3 px must fail the gate"""
    pv = anm.load(pack['bank'])
    sv = game.source_view(pack)
    twin = game.twin(pack)
    rows = audit_views(sv, pv, twin, report_missing=game.report_missing)
    pick = next(((aid, nid) for aid, r in rows.items() if not r.get('missing')
                 for nid, x in r['nodes'].items() if x['shown_n'] and x['bad'] == 0
                 and any(n.id == nid and n.num_keys for b in pv.blocks for an in b.animations if an.id == aid
                         for ni, _d, _p in b.walk(an.root) for n in [b.nodes[ni]])), None)
    if pick is None:
        return None, 'no equal shown mount of its own to nudge in this pack'
    ok0, _ = gate({pick[0]: rows[pick[0]]})
    rows2 = audit_views(sv, nudge(pv, *pick), twin, only={pick[0]})
    ok, why = gate(rows2)
    return (not ok and ok0), f'motion {pick[0]} node {pick[1]}: before the nudge gate {"PASS" if ok0 else "FAIL"}; ' \
                              f'nudged 3 px -> gate {"PASS" if ok else "FAIL"}: {why}'


def gate_dd2_pack(pack_dir, folder, data=None):
    """(ok, reason): the importer's gate ``source_mounts`` for one built DD2 humanoid pack folder -- every mount of
    every motion the pack shares with the DD2 source equals the source's (measure 1).  ``data``: the build's
    ``_dd2_source.Dd2Data`` (default: the prepared source)."""
    game = DD2Game(data=data)
    lease = game.leases[folder]
    bank = Path(pack_dir) / BANK_DIR / f"anm{lease['physical']:05d}.lzs"
    if not bank.is_file():
        return False, f'bank {bank.name} missing'
    pack = dict(folder=folder, bank=bank, body=game.tables.chars[lease['source_id']]['body'])
    res = audit_pack(game, pack)
    ok, why = gate(res['rows'])
    s = res['summary']
    return ok, f"{s['motions']} motions with mounts, {len(s['motions_bad'])} differ from the source" + ('' if ok else f': {why}')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('game', choices=sorted(GAMES))
    ap.add_argument('mods', type=Path)
    ap.add_argument('--only', help='comma list of pack folders')
    ap.add_argument('--gate', action='store_true')
    ap.add_argument('--allow-param', action='store_true', help='the gate accepts param-only differences')
    ap.add_argument('--pictures', action='store_true', help='measure 2: where the weapon picture lands')
    ap.add_argument('--max-tip', type=float, help='gate: worst picture tip error (px) a pack may have (needs --pictures)')
    ap.add_argument('--families', action='store_true', help='also print the weapon-model family comparison (source vs D5)')
    ap.add_argument('--json', type=Path)
    ap.add_argument('--source-root', type=Path)
    ap.add_argument('--d5-root', type=Path)
    ap.add_argument('--selftest', action='store_true', help='negative control: nudge one mount track, must fail')
    args = ap.parse_args(argv)
    game = GAMES[args.game](source_root=args.source_root) if args.game != 'd1c' else D1CGame()
    only = set(args.only.split(',')) if args.only else None
    packs = [p for p in game.packs(args.mods) if only is None or p['folder'] in only]
    models = (game.source_models(), d5_models(args.d5_root)) if args.pictures else None
    if args.families:
        for line in family_report(family_table(game.source_families()), family_table(d5_families(args.d5_root))):
            print(line)
    results, failed = {}, []
    for pack in packs:
        if 'error' in pack:
            failed.append(pack['folder'])
            print(f"{pack['folder']}: FAIL cannot read: {pack['error']}")
            continue
        res = audit_pack(game, pack, models)
        ok, why = gate(res['rows'], args.allow_param)
        if args.max_tip is not None and models:
            tips = [d.get('tip_max', 0.0) for d in res['pictures'].values()]
            if tips and max(tips) > args.max_tip:
                ok, why = False, f'{why}; picture tip error {max(tips):.1f} px > {args.max_tip}'
        res['gate'] = dict(ok=ok, why=why)
        results[pack['folder']] = res
        for line in report_lines(pack['folder'], res):
            print(line)
        print(f"    gate: {'PASS' if ok else 'FAIL'}: {why}")
        if not ok:
            failed.append(pack['folder'])
        for typ, d in (res.get('pictures') or {}).items():
            if 'tip_max' in d:
                print(f"    picture {typ:<6} grip {d['grip_max']:5.1f} hilt {d['hilt_max']:5.1f} tip {d['tip_max']:5.1f} "
                      f"(median {d['tip_med']:.1f}) axis {d['axis_max']:5.1f} deg; share of the picture behind the grip "
                      f"{d['behind_src']:.2f} source vs {d['behind_pack']:.2f} pack")
    if not packs:
        print(f'no {args.game} humanoid pack in {args.mods}')
        failed.append('(no pack)')
    code = 1 if (args.gate and failed) else 0
    if args.selftest:
        target = next((p for p in packs if 'error' not in p), None)
        passed, text = selftest(game, target) if target else (None, 'no pack to nudge')
        print(f"selftest: {text}")
        if not passed:
            print('selftest FAILED: the gate did not catch the nudge')
            code = 1
    if args.json:
        args.json.write_text(json.dumps(results, indent=1,
                                        default=lambda o: o.tolist() if hasattr(o, 'tolist') else str(o)) + '\n')
    print(f'{len(packs)} pack(s), {len(failed)} failed' + (': ' + ', '.join(failed) if failed else ''))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
