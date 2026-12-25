"""DRPGGRIP1: the weapon of a Disgaea RPG humanoid look mounted where the SOURCE holds it.

What the source does (Disgaea RPG JP prefab, read by tools/drpg_source_grips.py; docs/DRPG_SOURCE_FIELDS.md "Weapon holders"):
every unit prefab has two holder nodes, `weapon_front` and `weapon_back` (RectTransform 80 x 160, pivot (0.5, 0)), keyed by every
clip (position, rotation, scale incl. a (1, -1) flip).  Under each holder sit the pictures of all weapon types; the game shows the
equipped type's (CharacterAnimationController.DispWeapon / AnimationWeapon.SetObj) and swaps its sprite by name from
atlas/weapon/<type>/<visual id> (AnimationWeapon.SetImage); it never moves them.  The clip toggles which holder draws through the
holder's `base` child (`gun_base/gun front` / `gun_back` for the gun, which the gun clips also move and turn under the holder).
The holder pivot is the hand: each type's picture sits at a fixed offset from it (sword (0, +80) ... gun (-6, +18) from the
pivot, Unity y up), so the hand point in the picture's own frame is minus that offset (GRIP below, read per look from the prefab).

What D5 needs: a weapon node (11 sword .. 16 staff) whose origin is the grip of the D5 weapon model and whose local -y axis is the
model's blade-up axis (the base models 3100-3600 are drawn upright, grip on the node origin, docs/WEAPON_GRIPS.md); the key's
param picks the model's animation, and some animations draw the picture moved along the axis (sword 1 vs 11: 40 px), so a key
with another param gets that shift taken out (param_offset).

The data file (d5lib/data/humanoid_grips_src/<look>.json, tools/drpg_source_grips.py) holds, per D5 weapon-attack motion, the
source picture frame mapped to the D5 mount of the canonical model animation (CANON) in D5 bank coordinates (the comparator's
render_d5 convention: ground point = the shadow's anchored y, back views mirrored) at every tick the source moves it, and whether
the source shows the weapon there.  apply() rewrites the motion's group-A node of that type to follow it.  The timeline
(drpgmap.apply_timeline) puts the source's drawing at the source's tick, so tick t of the D5 motion is tick t of the source clip.
"""
import json
import math
import os

import numpy as np

from . import anm, grips

DATA_DIR = os.path.join(os.path.dirname(__file__), "data", "humanoid_grips_src")
# D5 weapon-attack motion -> (weapon node, view, source clip stem)
MOTIONS = {2011: (11, "front", "sword_atk"), 2017: (11, "back", "sword_atk"),
           2021: (12, "front", "spear_atk"), 2027: (12, "back", "spear_atk"),
           2031: (13, "front", "arrow_atk"), 2037: (13, "back", "arrow_atk"),
           2041: (14, "front", "gun_atk"), 2047: (14, "back", "gun_atk"),
           2051: (15, "front", "ax_atk"), 2057: (15, "back", "ax_atk"),
           2061: (16, "front", "wand_atk"), 2067: (16, "back", "wand_atk")}
# the D5 model animation whose picture the data places (a key with another param is shifted by param_offset); the gun's front
# picture and its back picture (gun_back, the same cannon drawn from the other end) are both best matched by model animation 21 (DRPGGRIP1 sheet gunb_all.png: 27, 7, 17 point the wrong way)
CANON = {11: 11, 12: 21, 13: 41, 15: 11, 16: 11, "14f": 21, "14b": 21}
# along-axis refinement of the grip (D5 model px, toward the pommel): the sword's guard sits 8 px above the D5 grip and on the
# holder pivot in the source; a silhouette fit of model 3100 (anim 11) on the source sword + hilt (prefab 10002) put the D5 origin
# 5 px below the pivot (IoU 0.58).  The other types' source art differs too much from the D5 models for a fit: pivot = grip.
GRIP_ADJUST = {11: 5.0}
POS_TOL, ANG_TOL = 0.35, 0.35     # px / degrees: a key is dropped when linear interpolation of its neighbours reproduces it


def path(uid):
    return os.path.join(DATA_DIR, f"{int(uid)}.json")


def load(uid):
    p = path(uid)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


_boxes = {}


def model_box(fs, nid, prm):
    """(x0, y0, x1, y1) of weapon model `nid`'s animation `prm` at t 0 (the base model of the type), model coordinates"""
    k = (nid, prm)
    if k not in _boxes:
        a = grips.weapon_sprite(fs, nid)
        ids = {x.id for x in a.blocks[0].animations}
        wid = prm if prm in ids else a.blocks[0].animations[0].id
        it = anm.evaluate(a, ("id", wid), 0)
        q = np.concatenate([i.quad for i in it]) if it else np.zeros((1, 2))
        _boxes[k] = (float(q[:, 0].min()), float(q[:, 1].min()), float(q[:, 0].max()), float(q[:, 1].max()))
    return _boxes[k]


def param_offset(fs, nid, prm, gun="f"):
    """model-space shift of animation `prm`'s picture against the canonical one: the long weapons are aligned on their tip (the
    shortened spear animations keep the tip and lose shaft), the bow and gun on their box centre"""
    canon = CANON[f"14{gun}"] if nid == 14 else CANON[nid]
    if prm is None or prm == canon:
        return np.zeros(2)
    b, c = model_box(fs, nid, prm), model_box(fs, nid, canon)
    if nid in (13, 14):
        return np.array([(b[0] + b[2] - c[0] - c[2]) / 2, (b[1] + b[3] - c[1] - c[3]) / 2])
    return np.array([(b[0] + b[2] - c[0] - c[2]) / 2, b[1] - c[1]])


PARTIAL = 0.8       # a model animation whose picture is shorter than this share of the canonical one is a partial view


def model_param(fs, nid, prm, gun="f"):
    """the model animation to draw where the source shows its whole weapon picture: the template's own `prm` unless it is a
    partial picture (D5's spear thrust draws only the shaft end, 41 / 47 / 57 ...: under PARTIAL of the canonical length) or,
    for the gun, a picture of the other side (the source switches between its front and back gun pictures: CANON 14f / 14b)"""
    if nid == 14:
        return CANON[f"14{gun}"]
    canon = CANON[nid]
    if prm is None:
        return canon
    b, c = model_box(fs, nid, prm), model_box(fs, nid, canon)
    long_b = max(b[2] - b[0], b[3] - b[1])
    long_c = max(c[2] - c[0], c[3] - c[1])
    return prm if long_b >= PARTIAL * long_c else canon


def _param_index(b, value, like):
    """index of a nested-animation record (motion id, start, duration: three params, anm.NESTED) for model animation `value`
    with the rest of record `like` (the template key's), appended when the block has none"""
    rest = list(b.params[like + 1:like + 3])
    want = [value] + rest
    n = len(want)
    for i in range(len(b.params) - n + 1):
        if b.params[i:i + n] == want:
            return i
    b.params.extend(want)
    return len(b.params) - n


def mount_from_picture(P, grip, nid):
    """D5 mount (3x3, D5 coordinates) of the canonical model picture for a source picture frame P (3x3, D5 coordinates, the
    picture's own axes as the source draws them: x right, y up before the D5 y flip) and the hand point `grip` (picture-local,
    Unity y up).  The model's -y (blade up) goes along the picture's +y."""
    g = np.array(grip, float) - np.array([0.0, GRIP_ADJUST.get(nid, 0.0)])
    return P @ np.array([[1.0, 0, g[0]], [0, -1.0, g[1]], [0, 0, 1.0]])


def _T(x, y):
    return np.array([[1, 0, x], [0, 1, y], [0, 0, 1.0]])


def _row_mat(r):
    a, b, c, d, x, y = r[1:7]
    return np.array([[a, c, x], [b, d, y], [0, 0, 1.0]])


def world_at(rows, t):
    """(3x3, shown, gun picture) of the data rows at tick t: linear between a row and the next when the row says so"""
    cur = 0
    for i, r in enumerate(rows):
        if r[0] <= t:
            cur = i
        else:
            break
    r = rows[cur]
    M = _row_mat(r)
    if len(r) > 8 and r[8] and cur + 1 < len(rows) and rows[cur + 1][0] > r[0]:
        n = rows[cur + 1]
        M = lerp(M, _row_mat(n), (t - r[0]) / float(n[0] - r[0]))
    return M, bool(r[7]), (r[9] if len(r) > 9 else "f")


def _compose(x, y, sx, sy, rot):
    r = math.radians(rot)
    c, s = math.cos(r), math.sin(r)
    return np.array([[c * sx / 100, -s * sy / 100, x], [s * sx / 100, c * sy / 100, y], [0, 0, 1.0]])


def lerp(M, N, f):
    """the matrix between M and N at fraction f the way the game tweens a key: position, scale and rotation (the short way)
    each linear (anm._key_state), not the matrix entries"""
    a, b = np.array(_decompose_close(M)), np.array(_decompose_close(N))
    if np.sign(a[3]) != np.sign(b[3]) or np.sign(a[2]) != np.sign(b[2]):
        return M + (N - M) * f
    b[4] = a[4] + ((b[4] - a[4] + 180) % 360 - 180)
    return _compose(*(a + (b - a) * f))


def _decompose_close(M):
    """(x, y, sx, sy, rot) floats of a 3x3 (anm._mat order: translate * rotate * scale), sy taken positive when det > 0"""
    A = M[:2, :2]
    sy = math.hypot(A[0, 1], A[1, 1])
    rot = math.degrees(math.atan2(-A[0, 1], A[1, 1]))
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    sx = A[0, 0] * c + A[1, 0] * s
    return M[0, 2], M[1, 2], sx * 100, sy * 100, rot


def _simplify(seq, must=()):
    """seq [(t, local 3x3, shown, param)] -> the rows to key: [(t, M, shown, param, lerp)]: a row is dropped when the linear
    interpolation between the kept row before it and the next row reproduces it (POS_TOL px, ANG_TOL degrees) and nothing else
    (shown, param, flip) changes; a run of identical rows becomes one held key"""
    def same(a, b):
        return (a[2] == b[2] and a[3] == b[3] and np.sign(np.linalg.det(a[1][:2, :2])) == np.sign(np.linalg.det(b[1][:2, :2])))

    def close(M, N):
        x0, y0, sx0, sy0, r0 = _decompose_close(M)
        x1, y1, sx1, sy1, r1 = _decompose_close(N)
        return (math.hypot(x0 - x1, y0 - y1) <= POS_TOL and abs((r0 - r1 + 180) % 360 - 180) <= ANG_TOL
                and abs(sx0 - sx1) <= 1 and abs(sy0 - sy1) <= 1)
    out = [seq[0]]
    i = 0
    while i < len(seq) - 1:
        a = seq[i]
        j = i + 1
        # extend the segment a -> seq[j] while every row between lies on the line
        best = j
        while j < len(seq) and same(a, seq[j]) and (j == i + 1 or seq[j - 1][0] not in must):
            ok = True
            for k in range(i + 1, j):
                f = (seq[k][0] - a[0]) / float(seq[j][0] - a[0])
                if not close(lerp(a[1], seq[j][1], f), seq[k][1]):
                    ok = False
                    break
            if not ok:
                break
            best = j
            j += 1
        out.append(seq[best])
        i = best
    keys = []
    for k, r in enumerate(out):
        nxt = out[k + 1] if k + 1 < len(out) else None
        tween = nxt is not None and same(r, nxt) and not close(r[1], nxt[1])
        if keys and not tween and keys[-1][4] is False and close(keys[-1][1], r[1]) and same(keys[-1], r) and r[0] not in must:
            continue            # a held row equal to the held key before it
        keys.append((r[0], r[1], r[2], r[3], tween))
    return keys


def _template_state(b, keys, t):
    """(shown, key in force) of a template weapon node's keys at tick t: high byte 1 shows, 2 hides, a key without either keeps"""
    shown, cur = False, None
    for k in keys:
        if k.time > t:
            break
        cur = k
        if k.flags & grips.HIDE:
            shown = False
        elif k.flags & grips.SHOW:
            shown = True
    return shown, cur


def _open_parents(b, an, ni, t0):
    """The weapon node is drawn only while every keyed ancestor has a key in force (grips.node_states).  A cell-less group
    ancestor whose first key comes after t0 (D5's staff back attack starts its weapon group at 5; the source shows the staff
    from 0) gets a copy of that first key at t0, so the weapon can show from the source's first tick; a group that draws
    cells is left alone.  -> [node index] opened"""
    parent = {}
    for i, d, p in b.walk(an.root):
        parent[i] = p
    out = []
    q = parent.get(ni, -1)
    while q >= 0 and q != an.root:
        ks = sorted(b.node_keys(b.nodes[q]), key=lambda k: k.time)
        if ks and ks[0].time > t0 and not any(k.cell for k in ks):
            k0 = ks[0]
            new = [anm.Key(int(t0), k0.flags & ~0xFF & ~(grips.SHOW | grips.HIDE), 0, k0.xform, k0.color, k0.param)] + ks
            b.nodes[q].first_key, b.nodes[q].num_keys = len(b.keys), len(new)
            b.keys.extend(new)
            out.append(q)
        q = parent.get(q, -1)
    return out


def apply(b, data, fs, log=None, motions=None):
    """Rewrite the group-A weapon node of every weapon-attack motion in `data` (MOTIONS) in block `b` so its world matrix at each
    tick is the source's mount (world_at, the param's picture shift taken out), shown / hidden as the source shows the weapon.
    A motion with several keyed nodes of that id (D5 swaps the weapon between two parents) keeps the first, the others hide.
    The param and colour are the template's in force at the tick (from whichever of its nodes shows the weapon then); a key gets
    the show flag where the weapon appears, where the param changes and where the template restarts the model (its own show
    keys), the hide flag where it disappears.  -> {motion id: summary}"""
    rep = {}
    by_id = {a.id: a for a in b.animations}
    for sid, mo in sorted((data.get("motions") or {}).items(), key=lambda kv: int(kv[0])):
        aid = int(sid)
        if motions is not None and aid not in motions:
            continue
        an = by_id.get(aid)
        if an is None or aid not in MOTIONS:
            continue
        nid = MOTIONS[aid][0]
        rows = mo["keys"]
        info = anm.animation_info(b, an)
        end = min(int(mo.get("end") or info["length"]), max(info["length"], 0) or int(mo.get("end") or 0))
        nodes = [ni for ni, d, p in b.walk(an.root) if b.nodes[ni].id == nid and b.nodes[ni].num_keys]
        if not nodes or not rows:
            rep[aid] = dict(skipped="no weapon node" if not nodes else "no source rows")
            continue
        olds = {ni: sorted(b.node_keys(b.nodes[ni]), key=lambda k: k.time) for ni in nodes}
        ni = nodes[0]
        first_shown = next((r[0] for r in rows if r[7]), None)
        opened = _open_parents(b, an, ni, first_shown) if first_shown is not None else []
        restart = {k.time for n in nodes for k in olds[n] if k.flags & grips.SHOW}
        seq, extra = [], []
        for t in range(0, end + 1):
            W, shown, gun = world_at(rows, t)
            st = grips.node_states(b, an, t).get(ni)
            if st is None:
                continue
            src = None
            for n in nodes:
                sh, k = _template_state(b, olds[n], t)
                if k is not None and (sh or src is None):
                    src = k
                    if sh:
                        break
            k = src or olds[ni][0]
            prm = b.params[k.param] if 0 <= k.param < len(b.params) else None
            pidx = k.param
            use = model_param(fs, nid, prm, gun)
            if use != prm:
                pidx = _param_index(b, use, k.param)
                prm = use
            off = param_offset(fs, nid, prm, gun)
            L = np.linalg.inv(st[0]) @ W @ _T(-off[0], -off[1])
            seq.append((t, L, shown, pidx))
            extra.append(k.color)
        if not seq:
            rep[aid] = dict(skipped="weapon node never reached")
            continue
        colour = {r[0]: c for r, c in zip(seq, extra)}
        must = restart | {seq[0][0]}
        keys = _simplify(seq, must)
        new, last_shown, last_param, like = [], None, None, b.transforms[olds[ni][0].xform]
        for t, L, shown, param, tween in keys:
            x, y, sx, sy, rot = grips._decompose(L, like)
            tr = anm.Transform(x, y, like.pivot, like.unk, sx, sy, rot)
            b.transforms.append(tr)
            like = tr
            if shown and (last_shown is not True or param != last_param or t in restart):
                hi = grips.SHOW
            elif not shown and last_shown is not False:
                hi = grips.HIDE
            else:
                hi = 0
            last_shown, last_param = shown, param
            new.append(anm.Key(int(t), hi | (1 if tween else 0), 0, len(b.transforms) - 1, colour[t], param))
        node = b.nodes[ni]
        node.first_key, node.num_keys = len(b.keys), len(new)
        b.keys.extend(new)
        for other in nodes[1:]:
            k0 = olds[other][0]
            b.nodes[other].first_key, b.nodes[other].num_keys = len(b.keys), 1
            b.keys.append(anm.Key(0, grips.HIDE, 0, k0.xform, k0.color, k0.param))
        rep[aid] = dict(node=nid, clip=mo.get("clip"), keys=len(new), hidden_nodes=len(nodes) - 1, opened_parents=opened,
                        shown_ticks=sum(1 for r in seq if r[2]), ticks=len(seq))
    if log and rep:
        log(f"DRPG source grips: {sum(1 for v in rep.values() if 'keys' in v)} weapon-attack motions mount the weapon on the "
            f"source holder")
    return rep
