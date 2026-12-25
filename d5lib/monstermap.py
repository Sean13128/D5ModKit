"""Generic monsters from Disgaea RPG units (docs/MONSTERS.md).

The vanilla monsters and their Disgaea RPG twins draw the same pictures, but unlike humanoids the DRPG monster atlases
have no fixed layout (they are packed by size) and every monster has its own number of poses.  What they share is
the ROLES of the poses: a stand pose, a walk cycle, a hit pose, an attack sequence, a few extra poses and an idle
cycle (the wait sheets), front and back.  So a new monster is built like this:

  template  a vanilla monster (all of its animations are reused: timing, movement, effects)
  twin map  the template's cells located on its DRPG twin's atlas (data/monster_twins/<template>.json, made by
            _research/monster_twins.py): which twin pose each cell draws, where, mirrored or turned
  roles     what each of the template's twin poses is, read from the animations the engine plays (twin_roles), and
            the new monster's poses by role (data/monster_roles/<uid>.json, load_roles)
  poses     the new monster's pose for each twin pose ({twin region: new region}): pairs_from_roles (by role) or
            suggest (by shape); pose_sheet() shows the pairing for checking
  build     every template cell gets the new monster's drawing of the same role, standing on the ground point of
            the template's own D5 cell art; cells that are only a part of a pose (an arm drawn as its own layer) are
            hidden, the cell drawing the main body carries the whole pose; the idle loops show every wait drawing
"""
import copy
import dataclasses
import json
import os
from collections import Counter

import numpy as np
from scipy import ndimage

from . import anm, drpg, drpgmap, sprites

DATA = os.path.join(os.path.dirname(__file__), "data", "monster_twins")
ROLE_DIR = os.path.join(os.path.dirname(__file__), "data", "monster_roles")
HOVER_FILE = os.path.join(os.path.dirname(__file__), "data", "drpg_hover.json")   # DRPGHOVER1
SHEETS = ("front", "back", "wait_front", "wait_back")
PARTNER = {"front": "wait_front", "wait_front": "front", "back": "wait_back", "wait_back": "back"}
MIN_AREA = 1500            # smaller atlas pieces are effect specks (flames, sparks), not poses
WHOLE = 0.5                # a cell covering at least this share of its pose draws the whole pose

# (role, front anim, back anim, kind)   kind: first = the animation's first whole pose, seq = all, in time order
ROLE_ANIMS = [("stand", 1, 7, "first"), ("hit", 1061, 1067, "first"), ("idle", 1001, 1007, "seq"),
              ("walk", 11, 17, "seq"), ("crouch", 1121, 1127, "first"), ("jump", 1091, 1097, "seq"),
              ("attack", 2071, 2077, "seq")]
PRIORITY = ["stand", "hit", "idle", "walk", "crouch", "jump", "attack"]
HIT_FALLBACK = (1141, 1147)        # some templates draw the damage pose there (Dragon King's are cell-less links)
FLASH = 0.03               # near-white share (and >= 10x the sheet median) of a DRPG flash frame: never a pose
ROT_COLOUR_ERR = 25        # a turned placement with more colour error than this ...
ROT_MIN_IOU = 0.7          # ... and less outline overlap than this is not the same drawing
LYING = 1.4                # D5 cell art this much wider than tall draws a body lying down
HOLD_MIN_PX = 50           # a hidden cell with less art than this (an empty or speck cell) is hidden, not held
FEET_IOU = 0.3             # feet-band registration this good places an idle drawing on the first one's feet

# D5 generic monster family -> DRPG generic monster (variant 1); Sea Angel (2130) has no DRPG twin
TWINS = {2010 + 10 * k: 30001 + 4 * k for k in range(12)}
TWINS.update({2140: 30053, 2150: 30057, 2160: 30061, 2170: 30065, 2180: 30069, 2190: 30073, 2200: 30077,
              2210: 30081})
# DRPG generic monsters D5 doesn't have (variant 1; +1..+3 are colour variants)
NEW = {30085: "Spirit", 30089: "Gargoyle", 30097: "Death", 30105: "Dragon Zombie", 30113: "Rifle Demon",
       30117: "Lantern", 30125: "Living Armor", 30129: "Serpent", 30133: "Dragon", 30137: "Space Yellowtail"}


# ------------------------------------------------------------------------------------------ regions
_TEMPLATE_UIDS = set(TWINS.values()) | set(NEW)


def _cut(uid, roots, pieces_only, small=False):
    regs = drpgmap.regions(uid, roots, pieces_only=pieces_only)
    if small:
        return regs
    return {k: r for k, r in regs.items() if r["img"].shape[0] * r["img"].shape[1] >= MIN_AREA}


def _paired(regs):
    """the back sheets are read by the front sheets' reading order ('grid'): front / back and wait front / wait back
    must hold as many pieces each"""
    n = lambda s: sum(k[0] == s for k in regs)      # noqa: E731
    return n("front") == n("back") and n("wait_front") == n("wait_back")


# REPROFIX1 froze units whose atlases stay as cut before SHEETFIX1, because the merged satellites make the bank one
# atlas page bigger than the installed one (the wheel-freeze rule compares image-header counts for equality).
# ASAGI4P (Sean, 2026-11-18, ASK-AD0982): "take the merged 4-page Creator Asagi atlas" -- look 20055 takes the
# SHEETFIX1 merge and the bank's approved shape is 4 pages, declared in importcore.APPROVED_SHAPE_CHANGES so the
# wheel gate still pins it.  Empty again; add a uid only with an owner-approved shape declaration.
_FROZEN_UIDS = set()


def regions(uid, roots=None):
    """{(sheet, 'loose', key): dict(img, org, size)}: every pose-sized piece of the unit's atlases.  A floating
    companion drawn apart from the body (Lord Desdeath's orb) is its own piece, which breaks the front <-> back
    pairing and makes an idle loop show the orb alone; its pieces are joined to their frame
    (drpg.merge_satellites) when that is what makes the sheets pair up (SHEETFIX1).  The template twins' region
    numbers are stored in data/monster_twins: their atlases stay as cut before."""
    base = _cut(uid, roots, True)
    if int(uid) in _TEMPLATE_UIDS or int(uid) in _FROZEN_UIDS or _paired(base):
        return base
    joined = _cut(uid, roots, "satellites")
    return joined if _paired(joined) else base


def regions_with_specks(uid, roots=None):
    """regions(uid) cut the same way (same pieces, same numbers) but keeping the pieces under MIN_AREA too: the specks a
    source sprite is drawn with next to its body (RPGPIECES1: Rainier's 32x32 sparks inside the magic03 rectangle)"""
    base = _cut(uid, roots, True)
    if int(uid) in _TEMPLATE_UIDS or int(uid) in _FROZEN_UIDS or _paired(base):
        return _cut(uid, roots, True, small=True)
    joined = _cut(uid, roots, "satellites")
    return _cut(uid, roots, "satellites", small=True) if _paired(joined) else _cut(uid, roots, True, small=True)


def _key(region):
    return tuple(region[:2]) + (int(region[2]),)


def white_share(img):
    a = img[..., 3] > 0
    return float(((img[..., :3].min(axis=2) > 200) & a).sum() / max(1, a.sum()))


# ------------------------------------------------------------------------------------------ template data
def twin_data(cls):
    with open(os.path.join(DATA, f"{int(cls)}.json")) as f:
        return json.load(f)


def templates():
    return sorted(int(f[:-5]) for f in os.listdir(DATA) if f.endswith(".json")) if os.path.isdir(DATA) else []


def is_pose(p):
    """a placement that draws (most of) one whole pose: a good match (exact, or alpha overlap >= 0.6) covering
    50-130% of the piece (effect layers such as Dragon King's flames match pieces badly or only partly)"""
    return p is not None and WHOLE <= p["part"] <= 1.3 and (p.get("exact") or p.get("votes", 0) >= 0.6)


def _anim_poses(b, pl, an):
    """[(time, twin key)] of the whole-pose cells an animation shows inside its played range, in time order"""
    info = anm.animation_info(b, an)
    end = info["loop"][1] if info["loop"] else info["length"]
    out = []
    for ni, depth, parent in b.walk(an.root):
        for k in b.node_keys(b.nodes[ni]):
            if k.cell and k.time <= max(end, 0):
                p = pl.get(-abs(k.cell))
                if is_pose(p):
                    out.append((k.time, _key(p["region"])))
    out.sort(key=lambda x: x[0])
    return out


def twin_roles(fs, cls):
    """{twin region key: [(view 'f' / 'b', role, step)]}, read from the animations the engine plays: stand 1/7, hit
    1061/1067 (the damage pose; 1141/1147 when those are empty), idle 1001/1007, walk 11/17 (inside the loop),
    crouch 1121/1127 (jump / lift take-off), jump 1091/1097, attack 2071/2077.  step = the pose's place among the
    role's distinct poses.  Per pose in PRIORITY order; whole poses no animation above shows get []."""
    d = twin_data(cls)
    pl = {int(c): p for c, p in d["map"].items()}
    base = anm.parse(fs.read(sprites.sprite_vpath(fs, cls, "EN")))
    b = base.blocks[0]
    by_id = {a.id: a for a in b.animations}
    roles = {}
    for role, fid, bid, kind in ROLE_ANIMS:
        for view, aid in (("f", fid), ("b", bid)):
            an = by_id.get(aid)
            seq = _anim_poses(b, pl, an) if an is not None else []
            if role == "hit" and not seq:
                an = by_id.get(HIT_FALLBACK[0 if view == "f" else 1])
                seq = _anim_poses(b, pl, an) if an is not None else []
            order = []
            for t, k in seq:
                if k not in order:
                    order.append(k)
            if kind == "first":
                order = order[:1]
            for i, k in enumerate(order):
                roles.setdefault(k, []).append((view, role, i))
    for k in roles:
        roles[k].sort(key=lambda r: PRIORITY.index(r[1]))
    for c, p in pl.items():
        if is_pose(p) and _key(p["region"]) not in roles:
            roles[_key(p["region"])] = []
    return roles


def role_names(rs):
    return ", ".join(f"{v}:{r}{s + 1 if r not in ('stand', 'hit', 'crouch') else ''}" for v, r, s in rs) or "other"


# ------------------------------------------------------------------------------------------ pairing
def _silhouette(img, size=64):
    """alpha mask scaled into a size x size box, bottom-centred (ground contact)"""
    from PIL import Image
    a = (img[..., 3] > 0).astype(np.uint8) * 255
    h, w = a.shape
    f = size / max(h, w)
    m = np.asarray(Image.fromarray(a).resize((max(1, round(w * f)), max(1, round(h * f)))), np.uint8) > 127
    out = np.zeros((size, size), bool)
    x0 = (size - m.shape[1]) // 2
    out[size - m.shape[0]:, x0:x0 + m.shape[1]] = m
    return out


def _iou(a, b):
    return (a & b).sum() / max(1, (a | b).sum())


def suggest(fs, cls, uid, roots=None):
    """{twin region key: new region key}: the new monster's poses paired with the twin's, sheet by sheet, by
    silhouette (bottom-centred, scaled) with an optimal one-to-one assignment; a sheet with fewer poses repeats
    the best ones.  A role file (pairs_from_roles) pairs better: use this for a first look."""
    from scipy.optimize import linear_sum_assignment
    twin = regions(twin_data(cls)["uid"], roots)
    new = regions(uid, roots)
    used = set(twin_roles(fs, cls))
    out = {}
    for sheet in SHEETS:
        tk = [k for k in twin if k[0] == sheet and k in used]
        nk = [k for k in new if k[0] == sheet]
        if not tk or not nk:
            continue
        ts = [_silhouette(twin[k]["img"]) for k in tk]
        ns = [_silhouette(new[k]["img"]) for k in nk]
        cost = np.array([[1 - _iou(a, b) for b in ns] for a in ts])
        r, c = linear_sum_assignment(cost)
        for i, j in zip(r, c):
            out[tk[i]] = nk[j]
        for i in set(range(len(tk))) - set(r):
            out[tk[i]] = nk[int(np.argmin(cost[i]))]
    return out


FRONT_ROLES = ("stand", "walk", "hit", "crouch", "jump", "attack")
SEQ_ROLES = ("walk", "jump", "attack")


def auto_roles(fs, cls, uid, roots=None):
    """a first role file for a new monster, guessed: the new front poses are paired with the template twin's by
    shape (suggest), and each takes the role its twin pose plays (stand, walk, hit, crouch, jump, attack); flash
    frames are left out, the rest are 'other'.  The back and wait sheets are taken as packed like the front ('grid').
    A guess to check: the monster wizard shows it pose by pose."""
    pairs = suggest(fs, cls, uid, roots)
    troles = twin_roles(fs, cls)
    new = regions(uid, roots)
    front = [k for k in new if k[0] == "front"]
    ws = {k: white_share(new[k]["img"]) for k in front}
    med = float(np.median(list(ws.values()))) if ws else 0.0
    flash = {k for k in front if ws[k] >= max(FLASH, 10 * med)}
    seq = {r: [] for r in SEQ_ROLES}
    single = {}
    for tk, nk in sorted(pairs.items(), key=lambda kv: kv[0][2]):
        if tk[0] != "front" or nk in flash:
            continue
        for view, role, step in troles.get(tk, []):
            if view != "f" or role not in FRONT_ROLES:
                continue
            if role in SEQ_ROLES:
                seq[role].append((step, nk))
            elif role not in single or step < single[role][0]:
                single[role] = (step, nk)
            break
    out = {}
    for role in FRONT_ROLES:
        if role in SEQ_ROLES:
            keys = []
            for _, k in sorted(seq[role]):
                if k[2] not in keys:
                    keys.append(k[2])
            if keys:
                out[role] = keys
        elif role in single:
            out[role] = single[role][1][2]
    named = {v for x in out.values() for v in (x if isinstance(x, list) else [x])}
    out["other"] = [k[2] for k in grid_order(front) if k[2] not in named and k not in flash]
    return {"_about": f"guessed by shape on template {cls} (d5lib.monstermap.auto_roles)", "front": out,
            "back": "grid", "wait_front": "grid", "wait_back": "grid", "_flash": sorted(k[2] for k in flash)}


def stand_height(img):
    a = img[..., 3] > 0
    rows = np.nonzero(a.any(axis=1))[0]
    return int(rows[-1] - rows[0] + 1) if len(rows) else 0


def template_heights(fs, roots=None):
    """{template class: its twin's front stand height in px} (cached per run)"""
    global _HEIGHTS
    try:
        return _HEIGHTS
    except NameError:
        pass
    out = {}
    for cls in templates():
        try:
            tr = twin_roles(fs, cls)
            twin = regions(twin_data(cls)["uid"], roots)
            k = next((k for k, rs in tr.items() if any(v == "f" and r == "stand" for v, r, _ in rs)), None)
            if k is not None and k in twin:
                out[cls] = stand_height(twin[k]["img"])
        except Exception:
            continue
    _HEIGHTS = out
    return out


def recommend_templates(fs, uid, stand_key=None, roots=None):
    """the templates for a new monster, best first: its D5 twin, then by how close the twin's stand height is"""
    twin_of = {v: k for k, v in TWINS.items()}
    first = twin_of.get(int(uid) // 4 * 4 + 1)
    new = regions(uid, roots)
    front = [k for k in new if k[0] == "front"]
    key = (("front", drpgmap.LOOSE, int(stand_key)) if stand_key is not None else
           (grid_order(front)[0] if front else None))
    h = stand_height(new[key]["img"]) if key in new else 0
    hs = template_heights(fs, roots)
    mons = [c for c in templates() if 2000 <= c < 3000]       # (70.json is Usalia, a story character: no monster)
    order = sorted(mons, key=lambda c: (c != first, abs(hs.get(c, 0) - h) if h else 0))
    return [(c, hs.get(c, 0)) for c in order], h


def drpg_monsters(roots=None):
    """[(uid, name, D5 twin class or None)]: the Disgaea RPG generic monsters whose sheets are on this PC"""
    twin_of = {v: k for k, v in TWINS.items()}
    out = []
    for uid in sorted(set(TWINS.values()) | set(NEW)):
        try:
            if not regions(uid, roots):
                continue
        except Exception:
            continue
        out.append((uid, NEW.get(uid), twin_of.get(uid)))
    return out


def grid_order(keys):
    """region keys of one sheet in reading order (rows = centres less than ~64 px apart)"""
    ks = sorted(keys, key=lambda k: k[2] % 1000)
    rows, cur = [], []
    for k in ks:
        if cur and k[2] % 1000 - cur[-1][2] % 1000 > 8:
            rows.append(cur)
            cur = []
        cur.append(k)
    if cur:
        rows.append(cur)
    return [k for r in rows for k in sorted(r, key=lambda k: k[2] // 1000)]


def role_path(uid):
    return os.path.join(ROLE_DIR, f"{int(uid)}.json")


SOURCE_ROLE_DIR = os.path.join(os.path.dirname(__file__), "data", "monster_roles_src")


def source_role_path(uid):
    """DRPGFIELDS1: the role file read from the source's own clips (tools/drpg_monster_roles.py); used only with the importer
    option drpg_monster_roles, so the default path keeps reading ``role_path`` alone"""
    return os.path.join(SOURCE_ROLE_DIR, f"{int(uid)}.json")


# ------------------------------------------------------------------------------------------ DRPGHOVER1: flying looks
_HOVER = None


def hover_table():
    """d5lib/data/drpg_hover.json (Tools/drpg_hover_measure.py): the DRPG looks whose body floats above the shadow, with
    the body's rest height per view and motion role.  No source flag exists (the character master has no move/fly field and
    the prefab puts chara_img at (0, 0) for every look), so the measured height is the source fact carried here."""
    global _HOVER
    if _HOVER is None:
        try:
            with open(HOVER_FILE, encoding="utf-8") as f:
                _HOVER = json.load(f)
        except FileNotFoundError:
            _HOVER = {"looks": {}}
    return _HOVER


def is_flyer(uid):
    """True for a look in the hover table: its art floats above the ground in Disgaea RPG (D5 flyer convention)."""
    return str(int(uid)) in hover_table().get("looks", {})


def hover_for(uid):
    """{view: {role: dy delta}} for a flying look, or None.  delta = the source body height minus the template's own art
    feet at that role (d5lib/data/drpg_hover.json _template_feet, template 2010); it is ADDED to a cell's dy (image y
    down), so a negative delta raises the drawing, putting the pack's body where the source draws it."""
    look = hover_table().get("looks", {}).get(str(int(uid)))
    if not look:
        return None
    feet = hover_table().get("_template_feet") or {}
    out = {}
    for view in ("front", "back"):
        tv = feet.get(view) or {}
        out[view] = {role: int(round(float(v) - float(tv.get(role, 0)))) for role, v in (look.get(view) or {}).items()}
    return out


def _hover_offset(hover, view_char, role):
    if not hover:
        return 0
    view = "front" if view_char in ("f", "front") else "back"
    return int((hover.get(view) or {}).get(role, 0))


def raise_cells(matches, pl, troles, hover):
    """{cell: dy} -> the same with each role's hover delta added to dy (dy is the frame's top-left in the cell's space,
    image y down, so a negative delta raises the drawing); returns {role: cells raised}.  Synth cells (not in pl) and
    cells with no role are left alone; stand/idle/hit/walk/attack/crouch/jump come from twin_roles."""
    raised = {}
    for cid, m in matches.items():
        p = pl.get(cid)
        if p is None:
            continue
        rs = troles.get(_key(p["region"]))
        if not rs:
            continue
        view, role, _step = rs[0]
        off = _hover_offset(hover, view, role)
        if off:
            m["dy"] += off
            raised[role] = raised.get(role, 0) + 1
    return raised


def load_roles(path):
    """the new monster's poses by role:
    {"front": {"stand": key, "walk": [keys in order], "hit": key, "crouch": key, "jump": [keys],
               "attack": [keys in order], "other": [keys]},
     "back": same, or "grid" (the back sheet is packed like the front: same place in reading order = same pose);
     with "back_fill": "grid" (and "wait_back_fill") a role the back dict does not name keeps the grid pairing (DRPGPIC1),
     "wait_front": [keys] / "grid", "wait_back": [keys] / "grid"}   keys = region numbers (atlas place).
    Leave DRPG flash frames (mostly white impact drawings) out of every role."""
    with open(path) as f:
        return json.load(f)


def _resolve_roles(roles, new):
    """role file -> {sheet: {role: key or [keys]}} with region tuples, 'grid' expanded"""
    def key(sheet, n):
        return (sheet, drpgmap.LOOSE, int(n))
    out = {}
    order = {s: grid_order([k for k in new if k[0] == s]) for s in SHEETS}
    for sheet in ("front", "wait_front"):
        r = roles.get(sheet)
        if r == "grid" or r is None:
            out[sheet] = {"idle": order[sheet]} if sheet == "wait_front" else {}
        elif isinstance(r, list):
            out[sheet] = {"idle": [key(sheet, n) for n in r]}
        else:
            out[sheet] = {k: ([key(sheet, n) for n in v] if isinstance(v, list) else key(sheet, v))
                          for k, v in r.items() if not k.startswith("_")}
    for sheet, src in (("back", "front"), ("wait_back", "wait_front")):
        r = roles.get(sheet, "grid")
        if r == "grid":
            pos = {k: i for i, k in enumerate(order[src])}
            dst = order[sheet]

            def conv(k):
                i = pos.get(k)
                return dst[i] if i is not None and i < len(dst) else None
            out[sheet] = {k: ([conv(x) for x in v] if isinstance(v, list) else conv(v)) for k, v in out[src].items()}
        elif isinstance(r, list):
            out[sheet] = {"idle": [key(sheet, n) for n in r]}
        else:
            out[sheet] = {k: ([key(sheet, n) for n in v] if isinstance(v, list) else key(sheet, v))
                          for k, v in r.items() if not k.startswith("_")}
            if roles.get(sheet + "_fill") == "grid":
                # DRPGPIC1: a role the file does not name keeps the grid pairing (the back sheet packed like the front)
                pos = {k: i for i, k in enumerate(order[src])}
                dst = order[sheet]
                for role, v in out[src].items():
                    if role in out[sheet] or role == "other":
                        continue
                    conv = lambda k: dst[pos[k]] if k in pos and pos[k] < len(dst) else None    # noqa: E731
                    out[sheet][role] = [conv(x) for x in v] if isinstance(v, list) else conv(v)
    return out


def pairs_from_roles(fs, cls, uid, roles, roots=None, log=None, why=None):
    """{twin region: new region}: every twin pose gets the new monster's pose of the same role.  Sequences (walk,
    attack, jump, idle) are spread over the template's FREE steps only (poses a higher-priority role does not
    already claim), so a 3-pose attack list maps 1:1 onto a 3-drawing attack.  Poses without a role get the 'other'
    pose (or any pose of the sheet that is no flash frame) most similar in silhouette.  why: dict filled with the
    reason per pose."""
    twin = regions(twin_data(cls)["uid"], roots)
    new = regions(uid, roots)
    r = _resolve_roles(roles, new)
    troles = twin_roles(fs, cls)
    named = {v for s in r.values() for x in s.values() for v in (x if isinstance(x, list) else [x]) if v}
    free = {}
    for k, rs in troles.items():
        if rs:
            view, role, step = rs[0]
            free.setdefault((view, role), []).append((step, k))
    for v in free.values():
        v.sort()
    free_idx = {vr: {k: i for i, (s, k) in enumerate(v)} for vr, v in free.items()}
    why = {} if why is None else why
    out = {}
    for k, rs in troles.items():
        sheet = k[0]
        pick = None
        for view, role, step in rs:
            if k not in free_idx.get((view, role), {}):
                continue                                  # claimed by a higher-priority role
            i, n = free_idx[(view, role)][k], len(free[(view, role)])
            for pool in (r.get(sheet, {}), r.get(PARTNER[sheet], {})):   # this sheet's roles, then its partner's
                v = pool.get(role)                                        # (Dragon King's back stand: wait sheet)
                if isinstance(v, list) and [x for x in v if x]:
                    v = [x for x in v if x]
                    pick = v[min(len(v) - 1, i * len(v) // max(1, n))]
                elif v is not None and not isinstance(v, list):
                    pick = v
                if pick is not None:
                    break
            if pick is not None:
                why[k] = f"{view}:{role}{i + 1}/{n}"
                break
        if pick is None:
            ws = {x: white_share(new[x]["img"]) for x in new if x[0] == sheet}
            med = float(np.median(list(ws.values()))) if ws else 0.0
            cand = [x for x in (r.get(sheet, {}).get("other") or []) if x] or \
                   [x for x in ws if x in named or ws[x] < max(FLASH, 10 * med)]
            if cand:
                ts = _silhouette(twin[k]["img"])
                pick = max(cand, key=lambda c: _iou(ts, _silhouette(new[c]["img"])))
                why[k] = "shape"
        if pick is not None:
            out[k] = pick
    if log:
        for k in sorted(out, key=lambda k: (SHEETS.index(k[0]), k[2])):
            log(f"  {k[0]:10s} {k[2]:6d} -> {out[k][0]:10s} {out[k][2]:6d}  {why.get(k, '')}")
    return out


# ---------------------------------------------------------------------------------------- DRPGMONTL1: source timelines
# D5 motion id -> source clip(s) of the same view (the comparator's ROLES_MON table, Tools/source_readers/drpg/compare.py)
MONSTER_TIMELINE_CLIPS = {11: ("front", ("walk",)), 17: ("back", ("walk",)),
                          1091: ("front", ("magic_start", "magic_end")), 1097: ("back", ("magic_start", "magic_end")),
                          2071: ("front", ("attack",)), 2077: ("back", ("attack",)),
                          1061: ("front", ("damage",)), 1067: ("back", ("damage",))}
MONSTER_TIMELINE_DIR = os.path.join(os.path.dirname(__file__), "data", "monster_timeline_src")
TICKS = 60


def monster_timeline_path(uid):
    return os.path.join(MONSTER_TIMELINE_DIR, f"{int(uid)}.json")


def load_monster_timeline(uid):
    """the look's source timeline file (tools/drpg_monster_timeline.py) or None"""
    p = monster_timeline_path(uid)
    if not os.path.exists(p):
        return None
    with open(p) as f:
        return json.load(f)


def _has_parts(table):
    return any(len(e) > 4 for c in table.get("clips", {}).values() for e in c["seq"])


def timeline_sequence(clips, parts=False):
    """([(tick, sheet, region number)], length in ticks) of source clips played back to back (cast: start then end); a
    drawing with no atlas piece keeps its tick with a null region, so the build holds the previous drawing there.
    parts=True: each entry is (tick, sheet, region number, other piece numbers) -- the region numbers of the source
    sprite's detached pieces (RPGPIECES1; empty tuple for a sprite drawn as one piece)"""
    seq, base = [], 0
    for c in clips:
        for ent in c["seq"]:
            t, sheet, n = ent[0], ent[1], ent[2]
            n = int(n) if (sheet and n is not None) else None
            if parts:
                seq.append((base + int(t), sheet, n, tuple(int(x) for x in ent[4]) if len(ent) > 4 and n is not None else ()))
            else:
                seq.append((base + int(t), sheet, n))
        base += int(round(c["stop"] * TICKS))
    return seq, max(1, base)


def extra_sequences(clips, names=None):
    """RPGBOARD1: the own-atlas layers other than the body (a name sign) of source clips played back to back ->
    [dict(path, above, seq=[(tick, sheet, region number, dx, dy, rot, centre)])]; sheet None = not shown from the tick on.
    (dx, dy) = where the layer's atlas piece's top-left lies from the body's atlas piece's top-left (source px, y down),
    rot = degrees counter-clockwise about `centre` (from the piece's top-left).  A clip without the layer hides it."""
    paths = []
    for c in clips:
        for lay in c.get("layers") or ():
            if lay["path"] not in paths:
                paths.append(lay["path"])
    out = []
    for path in paths:
        seq, base, above, shown = [], 0, False, False
        for c in clips:
            lay = next((l for l in (c.get("layers") or ()) if l["path"] == path), None)
            if lay is None:
                if shown or not seq:
                    seq.append((base, None, None, 0, 0, 0.0, None))
                    shown = False
            else:
                above = bool(lay["above"])
                for ent in lay["seq"]:
                    t, sheet, n = ent[0], ent[1], ent[2]
                    if not sheet or n is None:
                        seq.append((base + int(t), None, None, 0, 0, 0.0, None))
                        shown = False
                    else:
                        seq.append((base + int(t), sheet, int(n), int(ent[3]), int(ent[4]), float(ent[5]),
                                    (float(ent[6]), float(ent[7])) if len(ent) > 7 else None))
                        shown = True
            base += int(round(c["stop"] * TICKS))
        if any(e[1] for e in seq):
            out.append(dict(path=path, above=above, seq=seq))
    return out


TIMELINE_ROLE = {11: "walk", 17: "walk", 1091: "jump", 1097: "jump", 2071: "attack", 2077: "attack",
                 1061: "hit", 1067: "hit"}     # DRPGHOVER1: D5 motion id -> template role for the hover offset


def _layer_offset(body_nk, board_nk, d, new, frame_src, fi_body, fi_board, plain_of, rot_main):
    """RPGBOARD1: (x, y) of the layer's drawing's top-left from the body drawing's top-left (D5 px), from the table's offset
    d = (dx, dy) of the layer's atlas piece from the body's atlas piece (both main pieces).  Each drawing is a trimmed
    crop of its region (frame_src crop origin); the body may be a joined composite of several pieces; a mirrored drawing is
    the region flipped about a vertical axis."""
    bk, bm, _ = body_nk
    pk, pm, _ = board_nk
    bmain = plain_of.get(body_nk, body_nk)[0]
    pmain = rot_main.get(pk, pk)
    xb = (new[bk]["org"][0] - new[bmain]["org"][0], new[bk]["org"][1] - new[bmain]["org"][1])
    xp = (d[0] + new[pk]["org"][0] - new[pmain]["org"][0], d[1] + new[pk]["org"][1] - new[pmain]["org"][1])
    cb, cp = frame_src[fi_body][3], frame_src[fi_board][3]
    if pm:
        wb, wp = new[bk]["img"].shape[1], new[pk]["img"].shape[1]
        return -(xp[0] - xb[0]) - wp + wb + cp[0] - cb[0], (xp[1] - xb[1]) + cp[1] - cb[1]
    return (xp[0] - xb[0]) + cp[0] - cb[0], (xp[1] - xb[1]) + cp[1] - cb[1]


def _add_layer_nodes(b, a, body, key0, xlayers, bplace, allowed, frame_src, new, plain_of, rot_main, virt):
    """RPGBOARD1: one node per own-atlas layer of the source clip (a name sign), a sibling of the body node: its keys
    follow the layer's own source ticks and the body's key ticks (the layer stands where the body drawing stands)"""
    done = {}
    if not xlayers or not bplace:
        return done
    par = next((pp for i, d, pp in b.walk(a.root + 1) if i == body), -1)
    if par < 0:
        return done
    for lay in xlayers:
        ents = lay["items"]
        times = sorted({e[0] for e in ents} | {x[0] for x in bplace})
        keys = []
        for t in times:
            be = [x for x in bplace if x[0] <= t][-1:]
            if not be:
                continue
            _t, bnk, bfi, bx, by, xf = be[0]
            en = [e for e in ents if e[0] <= t][-1:]
            cell = 0
            if en and en[0][1] is not None:
                fi = allowed.get(en[0][1])
                if fi is not None and bfi is not None:
                    ox, oy = _layer_offset(bnk, en[0][1], en[0][2], new, frame_src, bfi, fi, plain_of, rot_main)
                    cell = virt(fi, bx + round(ox), by + round(oy))
            if keys and keys[-1].cell == cell and keys[-1].xform == xf:
                continue
            keys.append(dataclasses.replace(key0, time=int(t), flags=0, cell=cell, xform=xf))
        if not keys or keys[0].time != 0 or not any(k.cell for k in keys):
            continue
        bn = b.nodes[body]
        node = anm.Node(0, bn.flags & ~0x100, 0, 0, 0, 0, len(b.keys), len(keys), -1, -1)
        b.keys.extend(keys)
        b.nodes.append(node)
        ni = len(b.nodes) - 1
        if lay["above"]:                    # file order = front to back: the head of the children is drawn on top
            node.next = b.nodes[par].child
            b.nodes[par].child = ni
        else:
            last = b.nodes[par].child
            while b.nodes[last].next >= 0:
                last = b.nodes[last].next
            b.nodes[last].next = ni
        done[lay["path"]] = dict(node=ni, keys=len(keys), above=lay["above"])
    return done


def apply_monster_timeline(b, table, matches, new_frame, new, gp_new, cell_gp, pl, log=None, frame_src=None,
                           frames=None, hover=None, page_budget=None, page_heights=None, specks=None, join_pieces=True):
    """DRPGMONTL1: the template's walk, attack, cast and hurt motions play the source clip's own drawings at the source's own
    ticks, for a monster whose source clip is longer than the template's role cells.  For each motion of
    MONSTER_TIMELINE_CLIPS:
      * the body node (the node drawing the most matched body cells) gets one key per source drawing, at the source's tick,
        pointing at a cell that draws that source atlas piece; the drawing stands on the ground point of the template cell
        the old key at that phase drew (cell_gp), so it keeps D5's placement and movement;
      * the other nodes and the control keys are re-timed proportionally to the clip's length, the end/loop key set to it.
    A drawing with no source atlas piece (a null entry) holds the previous one; a source clip the look lacks is skipped.
    `table` = load_monster_timeline(uid); new_frame(nkey, mirror, k) -> frame index (build's own cache); new = regions(uid).
    RPGPIECES1: a source sprite drawn as several detached pieces (a table entry with a list of other piece numbers) is
    drawn whole: the pieces are joined in atlas position into one drawing (a composite region added to `new`; `specks` =
    regions_with_specks(uid) supplies the pieces under MIN_AREA), standing on the main piece's ground point.  When the
    bank cannot take the joined drawings (page budget), the motion falls back to the main piece alone as before.
    -> {motion id: summary} for the motions changed"""
    clips = table["clips"]
    rep = {}
    by_id = {a.id: a for a in b.animations}
    synth = {}                              # (frame, dx, dy) -> synthetic cell id (a cell assemble repoints per frame)
    next_syn = 100000
    # a drawing the build already drew (some cell was paired to it) reuses that frame, so a source sheet is packed once:
    # the timeline must not add a second copy of the same drawing in another orientation (it would grow the atlas page count)
    # RPGORIENT1: keyed by (region, mirror, k), not the region alone: a frame the build drew turned 90 degrees for a lying
    # template pose is another picture than the same region upright, and the clip's drawing is the upright one
    have_frame = {}
    for fi, src in (frame_src or {}).items():
        have_frame.setdefault((src[0], int(bool(src[1])), src[2]), fi)

    def virt(fi, dx, dy):
        nonlocal next_syn
        key = (fi, dx, dy)
        if key not in synth:
            synth[key] = next_syn
            next_syn += 1
            matches[synth[key]] = dict(frame=fi, dx=int(dx), dy=int(dy))
        return synth[key]

    def body_node(a):
        # the merged template block negates its own cells (ownanim._merge): a body cell is a signed id in matches
        best, cnt = None, 0
        for ni in drpgmap._game_nodes(b, a):
            n = b.nodes[ni]
            c = sum(1 for k in b.node_keys(n) if k.cell and k.cell in matches)
            if c > cnt:
                best, cnt = ni, c
        return best

    plain_of = {}                           # composite frame key -> the main piece's own key (the page-budget fallback)
    comps = {}                              # (sheet, main number, other numbers) -> composite region key
    canvas = {}                             # composite region key -> the main piece alone on the composite's canvas

    def composite(sheet, n, extra):
        """region key of the sprite's pieces joined in atlas position, None when a piece is unknown"""
        ck = (sheet, int(n), tuple(extra))
        if ck in comps:
            return comps[ck]
        pool = specks if specks is not None else new
        keys = [(sheet, drpgmap.LOOSE, int(n))] + [(sheet, drpgmap.LOOSE, int(x)) for x in extra]
        if not all(k in pool for k in keys):
            comps[ck] = None
            return None
        x0 = min(pool[k]["org"][0] for k in keys)
        y0 = min(pool[k]["org"][1] for k in keys)
        x1 = max(pool[k]["org"][0] + pool[k]["img"].shape[1] for k in keys)
        y1 = max(pool[k]["org"][1] + pool[k]["img"].shape[0] for k in keys)
        img = np.zeros((y1 - y0, x1 - x0, 4), np.uint8)
        main = None
        for i, k in enumerate(keys):
            r = pool[k]
            h, w = r["img"].shape[:2]
            ox, oy = r["org"][0] - x0, r["org"][1] - y0
            sl = (slice(oy, oy + h), slice(ox, ox + w))
            opaque = r["img"][..., 3] > 0
            img[sl][opaque] = r["img"][opaque]
            if i == 0:
                main = np.zeros_like(img)
                main[sl][opaque] = r["img"][opaque]
        key = (sheet, drpgmap.LOOSE, 9000000 + len(comps))
        new[key] = dict(img=img, org=(x0, y0), size=(x1 - x0, y1 - y0))
        canvas[key] = main
        comps[ck] = key
        return key

    rots = {}                               # (region key, rot, centre) -> rotated region key
    rot_main = {}                           # rotated region key -> the region it was made from

    def rotated(key, rot, oc):
        """RPGBOARD1: the region turned `rot` degrees counter-clockwise about `oc` (from its top-left), on a padded canvas
        added to `new` (org = the canvas' top-left, so a drawing keeps its place in atlas coordinates)"""
        rk = (key, round(float(rot), 1), oc)
        if rk not in rots:
            from PIL import Image
            img = new[key]["img"]
            h, w = img.shape[:2]
            pad = int(np.hypot(h, w)) + 2
            canvas = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
            canvas.paste(Image.fromarray(img, "RGBA"), (pad, pad))
            cx, cy = (oc if oc else (w / 2.0, h / 2.0))
            canvas = canvas.rotate(float(rot), resample=Image.BICUBIC, center=(pad + cx, pad + cy))
            nk = (key[0], drpgmap.LOOSE, 9500000 + len(rots))
            new[nk] = dict(img=np.asarray(canvas), org=(new[key]["org"][0] - pad, new[key]["org"][1] - pad),
                           size=(w + 2 * pad, h + 2 * pad))
            rot_main[nk] = key
            rots[rk] = nk
        return rots[rk]

    def plan(aid, view, names):
        a = by_id.get(aid)
        got = [clips.get(f"{view}_{n}") for n in names]
        if a is None or not all(got):
            return None
        seq, end_new = timeline_sequence(got, parts=True)
        if not seq:
            return None
        info = anm.animation_info(b, a)
        end_old = int(info.get("length") or 0)
        body = body_node(a)
        if body is None:
            return None
        old_keys = sorted(b.node_keys(b.nodes[body]), key=lambda k: k.time)
        if not old_keys:
            return None

        def old_at(t):
            ot = t * end_old / float(end_new) if end_old > 0 else 0
            hit = old_keys[0]
            for k in old_keys:
                if k.time <= ot:
                    hit = k
                else:
                    break
            return hit
        items = []
        for t, sheet, n, extra in seq:
            if not sheet or n is None or (sheet, drpgmap.LOOSE, int(n)) not in new:
                items.append((t, None, None))
            else:
                # RPGORIENT1: the drawing is oriented for the clip (upright, facing as the replaced cell's twin art faces),
                # not turned like the twin art of the cell the old key drew (a lying pose's cell is k 1..3)
                old = old_at(t)
                pp = pl.get(old.cell) if old.cell else None
                mirror = pp["mirror"] if pp is not None else (view == "back")
                fk = ((sheet, drpgmap.LOOSE, int(n)), int(bool(mirror)), 0)
                if fk not in have_frame:        # an upright frame of the region the build drew in the other facing: reuse
                    fk = next((x for x in have_frame if x[0] == fk[0] and x[2] == 0), fk)
                ck = composite(sheet, int(n), extra) if (extra and join_pieces) else None
                if ck is not None:
                    plain_of[(ck, fk[1], 0)] = fk
                    fk = (ck, fk[1], 0)
                items.append((t, fk, old))
        xlayers = []
        for lay in extra_sequences(got):
            xitems = []
            for t, sheet, n, dx, dy, rot, oc in lay["seq"]:
                key = (sheet, drpgmap.LOOSE, int(n)) if sheet else None
                if key is not None and key not in new:
                    key = None
                if key is None:
                    xitems.append((t, None, None))
                    continue
                before = [it for it in items if it[1] is not None and it[0] <= t] or [it for it in items if it[1] is not None]
                mirror = before[-1][1][1] if before else int(view == "back")
                if rot:
                    key = rotated(key, rot, oc)
                xitems.append((t, (key, mirror, 0), (dx, dy)))
            if any(x[1] for x in xitems):
                xlayers.append(dict(path=lay["path"], above=lay["above"], items=xitems))
        # a source clip that shows one drawing is not a sequence (Colossal Prinny Blue's back walk/attack is its dead pose):
        # playing it would freeze the motion, so leave D5's own motion.  Hurt (damage) is one drawing by nature and stays.
        if aid not in (1061, 1067):
            if end_new < 3 or len({nk for _t, nk, _o in items if nk}) < 2:
                return None
        return dict(a=a, body=body, old_keys=old_keys, end_old=end_old, end_new=end_new, got=got, items=items, xlayers=xlayers)

    plans = {}
    for aid, (view, names) in MONSTER_TIMELINE_CLIPS.items():
        p = plan(aid, view, names)
        if p is not None:
            plans[aid] = (view, p)
    # The source drawings the build already draws are packed once (have_frame); a drawing it never drew (a role list longer
    # than the template's cells) needs a new atlas frame.  If those extra frames would take the bank over the page count the
    # installed bank has (the hire-wheel rule, ownanim.PAGE_BUDGET), drop them: the motion keeps the source's ticks and order
    # with the drawings the bank can hold (those drawings stay lost, as PIC3 recorded them).
    orig_frames = set(have_frame.values())
    new_frames, drop_new = set(), False

    def all_nkeys(p):
        return [nk for _t, nk, _o in p["items"] if nk is not None] + \
               [nk for lay in p["xlayers"] for _t, nk, _e in lay["items"] if nk is not None]

    def settle():
        """frames for every drawing the plans need; -> (the new ones, whether the page budget is over)"""
        fresh = set()
        for aid, (view, p) in plans.items():
            for nkey in all_nkeys(p):
                if nkey not in have_frame:
                    fi = new_frame(*nkey)
                    have_frame[nkey] = fi
                    if nkey[0] in canvas:                   # the joined drawing stands on the main piece's ground point
                        gp_new[fi] = _main_ground(canvas[nkey[0]], nkey[1], frame_src[fi][3], frames[fi]["rgba"].shape, gp_new[fi])
                    fresh.add(fi)
                if have_frame[nkey] not in orig_frames:
                    fresh.add(have_frame[nkey])
        return fresh

    def pages_over(new_frames):
        if not page_budget:
            return False
        from . import ownanim
        used_list = sorted({m["frame"] for m in matches.values()} | new_frames)
        sizes = [(frames[i]["rgba"].shape[1], frames[i]["rgba"].shape[0]) for i in used_list if i < len(frames)]
        stand = ownanim._stand_frame(b, matches)
        corner = used_list.index(stand) if stand in used_list else None
        # RPGCOSTUME1: with an owner-declared page shape (ASAGI4P) assemble packs into the declared page rectangles,
        # so the budget decision is that packing (a 4th page of 1024x512 can take drawings a shelf-packing guess
        # would call over)
        heights = [int(h) for _w, h in page_heights] if (page_heights and len(page_heights) == int(page_budget)) else None
        if sizes and heights:
            pos, npages = ownanim._pack_spread(sizes, int(page_budget), corner=corner, exact=True, heights=heights)
        else:
            # the exact decision assemble makes (ownanim.assemble): the shelf packer first, then the page-exact spreader
            pos, npages = ownanim._pack(sizes, corner=corner) if sizes else (None, 0)
            if npages != int(page_budget):
                pos, npages = ownanim._pack_spread(sizes, int(page_budget), corner=corner, exact=True) if sizes else (None, 0)
        over = npages > int(page_budget)
        if not over and page_heights and pos is not None:
            # an owner-declared page shape (ASAGI4P) also pins each page's height: a page that grew past it fails the gate
            used_h = [0] * npages
            for (p, x, y), (w, h) in zip(pos, sizes):
                used_h[p] = max(used_h[p], y + h + ownanim.PAD)
            for p, (_dw, dh) in enumerate(page_heights):
                if p < npages and min(ownanim.PAGE, max(16, 1 << (used_h[p] - 1).bit_length())) > dh:
                    over = True
        if log:
            log(f"  timeline page budget {page_budget}: {len(used_list)} frames ({len(new_frames)} new) pack into {npages}"
                + (" over" if over else ""))
        return over

    # the motions start with the main piece alone (the build before RPGPIECES1), then each motion that has joined drawings
    # takes them if the bank's pages still hold (cast first: the clip the pieces were seen missing in)
    joined = {aid: p["items"] for aid, (_v, p) in plans.items()}
    plain = {aid: [(t, plain_of.get(nk, nk) if nk is not None else None, old) for t, nk, old in its] for aid, its in joined.items()}
    for aid, (_v, p) in plans.items():
        p["items"] = plain[aid]
    new_frames = settle()
    drop_new = pages_over(new_frames)
    taken, refused = [], []
    if not drop_new:
        for aid in sorted((a for a in plans if joined[a] != plain[a]), key=lambda a: (a not in (1091, 1097), a)):
            plans[aid][1]["items"] = joined[aid]
            fresh = settle()
            if pages_over(fresh):
                plans[aid][1]["items"] = plain[aid]
                refused.append(aid)
            else:
                taken.append(aid)
        new_frames = settle()
    if log and (taken or refused):
        log(f"  timeline pieces: joined drawings in motions {sorted(taken)}; main piece only (page budget) in {sorted(refused)}")
    kept = set(new_frames)
    if drop_new:
        # RPGCAST1: not all-or-nothing.  Add the motions' new drawings one motion at a time, the cast first (a cast left on
        # the 102-tick template never plays the source's magic), then attack, then the rest; a motion whose drawings would
        # take the bank over its recorded page count stays on D5's own motion.  Banks that fit unchanged are not affected.
        kept = set()
        need = {aid: {have_frame[nk] for nk in all_nkeys(p) if have_frame[nk] in new_frames}
                for aid, (_v, p) in plans.items()}
        for aid in sorted(plans, key=lambda a: ({1091: 0, 1097: 0, 2071: 1, 2077: 1}.get(a, 2), a)):
            if need[aid] and not need[aid] <= kept and not pages_over(kept | need[aid]):
                kept |= need[aid]
        if log:
            log(f"  timeline page budget: {len(kept)} of {len(new_frames)} new drawings kept (cast first)")
    held_fr = new_frames - kept
    allowed = {nk: fi for nk, fi in have_frame.items() if fi not in held_fr}
    held_nkeys = {nk for nk, fi in have_frame.items() if fi in held_fr}

    for aid, (view, p) in plans.items():
        a, body, old_keys = p["a"], p["body"], p["old_keys"]
        end_old, end_new, got = p["end_old"], p["end_new"], p["got"]
        if held_nkeys and any(nk in held_nkeys for nk in all_nkeys(p)):
            # this motion needs a drawing the page budget made us hold: keep D5's own motion for it rather than play
            # the source's ticks with a missing drawing (that is what a motion D5 already passed would regress on)
            rep[aid] = dict(clip="+".join(f"{view}_{nm}" for nm in MONSTER_TIMELINE_CLIPS[aid][1]),
                            ticks=end_old, template_ticks=end_old, keys=0, held=0, retimed_nodes=0,
                            loop=bool(got[-1]["loop"]), skipped="drawings held back (page budget)")
            continue
        newkeys, new_count, held = [], 0, 0
        bplace = []                     # RPGBOARD1: (tick, body frame key, frame, x, y, xform) of the body's keys
        for t, nkey, old in p["items"]:
            fi = allowed.get(nkey) if nkey is not None else None
            if fi is None:
                held += 1
                continue
            cid = old.cell if (old.cell and old.cell in cell_gp) else None
            if cid is None:
                cid = next(iter(cell_gp), None)
            gx, gy = cell_gp.get(cid, (0, 0)) if cid is not None else (0, 0)
            tx, ty = gp_new[fi]
            off = _hover_offset(hover, view, TIMELINE_ROLE.get(aid, ""))
            cell = virt(fi, round(gx - tx), round(gy - ty) + off)
            if newkeys and newkeys[-1].time == t:
                newkeys.pop()
                bplace.pop()
            newkeys.append(dataclasses.replace(old_keys[0], time=int(t), flags=0, cell=cell, xform=old.xform))
            bplace.append((int(t), nkey, fi, round(gx - tx), round(gy - ty) + off, old.xform))
            new_count += 1
        if not newkeys or newkeys[0].time != 0:
            continue
        n = b.nodes[body]
        n.first_key = len(b.keys)
        n.num_keys = len(newkeys)
        b.keys.extend(newkeys)
        # the other nodes and the control keys: scaled to the clip's length (end_old 0: the hurt still cell has no motion)
        ratio = end_new / float(end_old) if end_old > 0 else 0.0
        scaled = 0
        for ni in drpgmap._game_nodes(b, a):
            if ni == body:
                continue
            nd = b.nodes[ni]
            if nd.first_key < 0 or not nd.num_keys:
                continue
            ks = drpgmap._copy_range(b, ni)
            tm = drpgmap._monotone([k.time * ratio for k in ks]) if ratio else [0 for _ in ks]
            for k, t in zip(ks, tm):
                k.time = t
            scaled += 1
        root = b.nodes[a.root]
        rks = drpgmap._copy_range(b, a.root)
        tm = drpgmap._monotone([k.time * ratio for k in rks]) if ratio else [0 for _ in rks]
        for k, t in zip(rks, tm):
            k.time = t
        for k in rks:
            if (k.flags & 0xFF) in (2, 5):
                k.time = end_new
        boards = _add_layer_nodes(b, a, body, old_keys[0], p["xlayers"], bplace, allowed, frame_src, new, plain_of, rot_main, virt)
        rep[aid] = dict(clip="+".join(f"{view}_{nm}" for nm in MONSTER_TIMELINE_CLIPS[aid][1]), ticks=end_new, template_ticks=end_old,
                        keys=new_count, held=held, retimed_nodes=scaled, loop=bool(got[-1]["loop"]),
                        dropped_drawings=(len(held_fr) if drop_new else 0))
        if boards:
            rep[aid]["layers"] = boards
    if log and rep:
        log(f"DRPG monster timeline: {len(rep)} motions play the source clips' own drawings and ticks"
            + (f" (page budget: {len(held_fr)} new drawings held back)" if drop_new else ""))
    return rep


def pose_sheet(fs, cls, uid, pairs, path, roots=None):
    """picture of the pairing: per twin pose (with its roles) the new monster's pose next to it"""
    from PIL import Image, ImageDraw
    twin = regions(twin_data(cls)["uid"], roots)
    new = regions(uid, roots)
    roles = twin_roles(fs, cls)
    cell = 150
    keys = sorted(pairs, key=lambda k: (SHEETS.index(k[0]), role_names(roles.get(k, []))))
    sheet = Image.new("RGB", (cell * 2 + 220, (cell + 4) * len(keys)), (30, 30, 50))
    d = ImageDraw.Draw(sheet)
    for i, k in enumerate(keys):
        y = i * (cell + 4)
        for j, img in enumerate((twin[k]["img"], new[pairs[k]]["img"])):
            im = Image.fromarray(img)
            im.thumbnail((cell, cell))
            sheet.paste(im, (j * cell + (cell - im.width) // 2, y + cell - im.height), im)
        d.text((2 * cell + 8, y + 8), f"{k[0]} {k[2]} -> {pairs[k][2]}", fill=(255, 255, 0))
        d.text((2 * cell + 8, y + 26), role_names(roles.get(k, []))[:34], fill=(200, 200, 255))
    sheet.save(path)
    return path


def save_pairs(pairs, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump({f"{k[0]}:{k[2]}": f"{v[0]}:{v[2]}" for k, v in pairs.items()}, f, indent=1)


def load_pairs(path):
    with open(path) as f:
        d = json.load(f)

    def k(s):
        a, b = s.split(":")
        return (a, drpgmap.LOOSE, int(b))
    return {k(a): k(b) for a, b in d.items()}


# ------------------------------------------------------------------------------------------ geometry
def _cell_rgba(base, cell, cache):
    key = (cell.tex, cell.pal)
    if key not in cache:
        cache[key] = np.asarray(anm.texture_to_image(base, cell.tex, cell.pal))
    return cache[key][cell.y:cell.y + cell.h, cell.x:cell.x + cell.w]


def placement_fit(base, twin, cid, p, cache):
    """(alpha IoU, mean colour error, aspect of the D5 art) of the twin drawing, placed as the twin map says, against
    the D5 cell's own art"""
    art = _cell_rgba(base, base.blocks[0].cells[-cid], cache)
    r = drpgmap.cell_image(twin, p)
    if r is None:
        return 0.0, 255.0, 1.0
    timg, (dx, dy) = r
    H, W = art.shape[:2]
    can = np.zeros((H, W, 4), np.uint8)
    x0, y0, x1, y1 = max(0, dx), max(0, dy), min(W, dx + timg.shape[1]), min(H, dy + timg.shape[0])
    if x1 > x0 and y1 > y0:
        can[y0:y1, x0:x1] = timg[y0 - dy:y1 - dy, x0 - dx:x1 - dx]
    a, b = art[..., 3] >= 128, can[..., 3] >= 128
    both = a & b
    err = float(np.abs(art[both][:, :3].astype(int) - can[both][:, :3].astype(int)).mean()) if both.any() else 255.0
    ys, xs = np.nonzero(a)
    aspect = (xs.max() - xs.min() + 1) / (ys.max() - ys.min() + 1) if len(ys) else 1.0
    return float(both.sum() / max(1, (a | b).sum())), err, float(aspect)


def is_pose2(p, fit=None):
    """is_pose, minus turned placements that are not the same drawing as the D5 cell: not exact, outline overlap with
    the D5 art < ROT_MIN_IOU and colour error > ROT_COLOUR_ERR, and the art doesn't lie down.  Dragon King's charge
    pose (1511 / 4021), rearing pose (4027) and dash (1501) were 'matched' to other poses turned 90 degrees (overlap
    0.61, colour error 65), which drew the new monster lying on its side.  Real turned drawings are exact, or overlap
    well (Prinny's spin: 0.75-0.89, shaded differently in DRPG), or have little colour error (Bear, Orc)."""
    if not is_pose(p):
        return False
    if p["k"] % 4 and not p.get("exact"):
        return fit is not None and (fit[0] >= ROT_MIN_IOU or fit[1] <= ROT_COLOUR_ERR or fit[2] >= LYING)
    return True


def ground_point(img, alpha=128):
    """(x, y) of a drawing's ground point: x centroid of its silhouette eroded by 8% of its height (tails, wing tips
    and flame wisps drop out), y = one below the bottom row"""
    a = img[..., 3] >= alpha
    ys, xs = np.nonzero(a)
    if not len(ys):
        return None
    h = ys.max() - ys.min() + 1
    core = ndimage.distance_transform_edt(a) >= max(3, int(0.08 * h))
    cy, cx = np.nonzero(core)
    x = float(cx.mean()) if len(cx) else float(xs.mean())
    return x, float(ys.max() + 1)


def _main_ground(main_canvas, mirror, crop, shape, fallback):
    """ground point of a joined drawing: the main piece's own (the one its plain frame has), in the joined frame's cropped
    coordinates"""
    img = np.ascontiguousarray(drpgmap._untransform(main_canvas, mirror, 0))
    cx, cy = crop
    img = img[cy:cy + shape[0], cx:cx + shape[1]]
    ys, xs = np.nonzero(img[..., 3] > 0)
    if not len(ys):
        return fallback
    tight = np.ascontiguousarray(img[ys.min():ys.max() + 1, xs.min():xs.max() + 1])
    gp = ground_point(tight)
    return (gp[0] + int(xs.min()), gp[1] + int(ys.min())) if gp is not None else fallback


def feet_mask(img, frac=0.12):
    a = img[..., 3] >= 128
    ys, xs = np.nonzero(a)
    band = max(8, int(frac * (ys.max() - ys.min() + 1)))
    m = a.copy()
    m[: ys.max() - band + 1] = False
    return m


def register_feet(A, B, search=30):
    """(dx, dy, iou): shift to add to drawing B, bottom-left aligned with A, so that B's feet band (the bottom 12%
    of the silhouette) lies best on A's.  Idle drawings stand on the same feet."""
    ma, mb = feet_mask(A), feet_mask(B)
    H = max(A.shape[0], B.shape[0]) + 2 * search
    W = max(A.shape[1], B.shape[1]) + 2 * search
    ca = np.zeros((H, W), bool)
    ca[H - search - A.shape[0]:H - search, search:search + A.shape[1]] = ma
    ya, xa = np.nonzero(ca)
    best = (-1.0, 0, 0)
    cb = np.zeros((H, W), bool)
    for dy in range(-6, 7):
        y0 = H - search - B.shape[0] + dy
        if y0 < 0 or y0 + B.shape[0] > H:
            continue
        for dx in range(-search, search + 1):
            x0 = search + dx
            if x0 < 0 or x0 + B.shape[1] > W:
                continue
            cb[:] = False
            cb[y0:y0 + B.shape[0], x0:x0 + B.shape[1]] = mb
            s = (ca & cb).sum() / max(1, (ca | cb).sum())
            if s > best[0]:
                best = (float(s), dx, dy)
    return best[1], best[2], best[0]


# ------------------------------------------------------------------------------------------ build
def build(fs, uid, template_cls, sprite_id, pairs, variants=None, log=print, roots=None, roles=None, keep_fx=None,
          timeline=None, hover=None, join_pieces=True):
    """DRPG monster `uid` -> sprite `sprite_id` with all of vanilla monster `template_cls`'s animations, each cell
    showing the new monster's pose of the same role -> (AnmFile, report)

    * ground: the new drawing's ground point (ground_point) stands on the ground point of the template's own D5 cell
      art (flame-free); the twin drawing only when the cell art is cut off at its bottom; a drawing that IS the twin
      drawing (rebuild, colour variant) keeps the twin map's exact placement
    * turned twin placements that are not the same drawing are rejected (is_pose2) and rescued (_rescuer)
    * gaps where the template draws a part hold the layer's previous pose (_hold)
    * idle loops show every wait drawing of the role file (roles; default data/monster_roles/<uid>.json, else the
      wait sheets in reading order), feet planted (_idle_cycles)
    * breath: a template with data/monster_fx/<template>.json "breath" (Dragon King) keeps its breath layers, aimed
      at the new monster's mouth (role file "mouth"); keep_fx=False leaves them out, keep_fx=True (templates
      without breath data) keeps every effect-only layer of the attacks / skills where the template had it
    * hover (DRPGHOVER1): {view: {role: px}} from hover_for(uid): a flying look's cells are raised by it so the body
      keeps the height the source draws it at (the D5 flyer convention; the template 2010 art stands on the ground)"""
    from . import ownanim
    d = twin_data(template_cls)
    pl = {int(c): p for c, p in d["map"].items()}
    base = anm.parse(fs.read(sprites.sprite_vpath(fs, template_cls, "EN")))
    empty = anm.AnmBlock(1)
    b, own_ids = ownanim._merge(empty, base.blocks[0])
    twin = regions(d["uid"], roots)
    new = regions(uid, roots)
    if roles is None:
        roles = load_roles(role_path(uid)) if os.path.exists(role_path(uid)) else {}
    frames, matches, hidden = [], {}, []
    frame_of, cache, gp_new, cell_gp, turned = {}, {}, {}, {}, {}
    frame_src, cell_twin = {}, {}      # frame -> (new region key, mirror, k, crop origin); cell -> twin placement

    def new_frame(nkey, mirror, k):
        fk = (nkey, mirror, k)
        if fk not in frame_of:
            nimg = drpgmap._untransform(new[nkey]["img"], mirror, k)
            ys, xs = np.nonzero(nimg[..., 3] > 0)
            nimg = np.ascontiguousarray(nimg[ys.min():ys.max() + 1, xs.min():xs.max() + 1])
            frame_of[fk] = len(frames)
            frames.append(dict(rgba=nimg))
            gp_new[frame_of[fk]] = ground_point(nimg)
            frame_src[frame_of[fk]] = (nkey, mirror, k, (int(xs.min()), int(ys.min())))
        return frame_of[fk]

    for cid in sorted({k.cell for k in b.keys if k.cell}):
        p = pl.get(cid)
        fit = placement_fit(base, twin, cid, p, cache) if p is not None and p["k"] % 4 and is_pose(p) else None
        if fit is not None:
            turned[cid] = dict(decision="kept" if is_pose2(p, fit) else "rejected", colour_err=round(fit[1], 1),
                               aspect=round(fit[2], 2))
        if not is_pose2(p, fit):
            hidden.append(cid)
            continue
        tkey = _key(p["region"])
        nkey = pairs.get(tkey)
        r = drpgmap.cell_image(twin, p)
        if nkey is None or nkey not in new or r is None:
            hidden.append(cid)
            continue
        timg, (dx, dy) = r
        fi = new_frame(nkey, p["mirror"], p["k"])
        nimg = frames[fi]["rgba"]
        ts, ns = _silhouette(timg), _silhouette(nimg)
        if _iou(ts, ns) >= 0.9 and abs(timg.shape[0] - nimg.shape[0]) <= 2:
            gx, gy = dx + timg.shape[1] / 2, dy + timg.shape[0]          # the twin drawing itself: exact place
            nx, ny = nimg.shape[1] / 2, nimg.shape[0]
        else:
            cimg = _cell_rgba(base, base.blocks[0].cells[-cid], cache)
            g = ground_point(cimg)
            tg = ground_point(timg)
            if g is None or (g[1] >= cimg.shape[0] - 1 and dy + tg[1] - g[1] > 12):
                g = (dx + tg[0], dy + tg[1])     # cell art cut off at its bottom (upper part of a pose in pieces)
            gx, gy = g
            nx, ny = gp_new[fi]
        cell_gp[cid] = (gx, gy)
        cell_twin[cid] = p
        matches[cid] = dict(frame=fi, dx=int(round(gx - nx)), dy=int(round(gy - ny)))
    rescue_one, rescued = _rescuer(b, base, pl, twin, pairs, matches, new_frame, gp_new, cache, hidden)
    for cid in [c for c, t in turned.items() if t["decision"] == "rejected"]:
        rescue_one(cid)
    held = _hold(b, base, matches, gp_new, cache, rescue_one)
    for cid in rescued:
        if cid in turned:
            turned[cid]["decision"] = "rescued"
    breath = load_fx(template_cls).get("breath") if keep_fx is not False else None
    aimed = None
    if breath:
        cells = {-abs(int(c)) for c in breath["cells"]}
        mouths = roles.get("mouth") or {}
        if not mouths:
            if log:
                log(f"  no mouth points for {uid} (role file 'mouth'): the template's breath is left out")
            kept = []
        else:
            kept = _keep_fx(b, base, pl, matches, frames, cache, only=cells)
            aimed = _aim_breath(b, matches, frames, cell_twin, frame_src, twin, new, cells,
                                _mouth_table(breath.get("mouth")), _mouth_table(mouths), base, cache,
                                set(breath.get("fade_behind_mouth") or ()))
            if log and aimed["missing"]:
                log(f"  breath: no mouth point for {sorted(aimed['missing'])} (template twin 't:' / new 'n:'); "
                    f"(the breath is aimed at its first moment that has both)")
    else:
        kept = _keep_fx(b, base, pl, matches, frames, cache) if keep_fx else []
    idle = {}
    if int(uid) != int(d["uid"]):       # the twin itself already plays its own idle drawings
        idle = _idle_cycles(b, pl, matches, _resolve_roles(roles, new), new_frame, frames, gp_new, cell_gp,
                            idle_anims(b, pl, twin_roles(fs, template_cls)), hover=hover)
    timeline_rep = {}
    if timeline:
        # DRPGMONTL1: the source clips' own drawings and ticks for walk / attack / cast / hurt (option drpg_monster_timeline)
        timeline_rep = apply_monster_timeline(b, timeline, matches, new_frame, new, gp_new, cell_gp, pl, log=log,
                                              frame_src=frame_src, frames=frames, hover=hover,
                                              specks=(regions_with_specks(uid, roots) if join_pieces and _has_parts(timeline) else None),
                                              join_pieces=join_pieces,
                                              page_budget=ownanim.PAGE_BUDGET.get(sprite_id),
                                              page_heights=ownanim.PAGE_HEIGHTS.get(sprite_id))
    if hover:
        # DRPGHOVER1: raise the template-role cells (stand, idle, hit, walk, attack, crouch, jump) by the measured hover.
        # The timeline's own cells were raised inside apply_monster_timeline; its synthetic ids are not in pl, so skipped.
        raised = raise_cells(matches, pl, twin_roles(fs, template_cls), hover)
        if log and raised:
            log(f"  DRPG hover: cells raised {raised}")
    out = ownanim.assemble(b, base.blocks[0], base, frames, matches, sprite_id, variants)
    rep = dict(cells=len(matches), hidden=len(hidden), frames=len(frames), held=held, rescued=rescued, idle=idle,
               turned=turned, fx_kept=len(kept), breath=aimed)
    if timeline_rep:
        rep["timeline"] = timeline_rep
    if log:
        log(f"DRPG monster {uid} on {template_cls}'s animations: {len(matches)} cells drawn, {len(hidden)} hidden "
            f"(parts of a pose or unmatched), {len(frames)} drawings; idle {idle}; "
            f"turned placements {sum(t['decision'] != 'kept' for t in turned.values())} replaced")
    return out, rep


def _rescuer(b, base, pl, twin, pairs, matches, new_frame, gp_new, cache, hidden):
    """-> (rescue_one(cid) -> bool, {cell: what it got}).  A body cell without a usable twin pose (a rejected turned
    placement, or a weak match at a moment no earlier pose can be held: a static animation, a layer's first key) gets
    the new pose paired with the twin pose whose silhouette best matches the D5 cell's own art (upright, in the view's
    facing), standing on the cell's ground point.  Dragon King: the charge pose of 1511 / 4021, the rearing 4027."""
    views = {}
    for an in b.animations:
        for ni, depth, parent in b.walk(an.root):
            for k in b.node_keys(b.nodes[ni]):
                if k.cell:
                    views.setdefault(k.cell, set()).add("f" if an.id % 10 == 1 else "b")
    fam = {"f": ("front", "wait_front"), "b": ("back", "wait_back")}
    cand = [k for k in pairs if k in twin]
    mvote = {"f": [0, 0], "b": [0, 0]}          # the mirror most upright whole poses of a view use = its facing
    for q in pl.values():
        if is_pose(q) and not q["k"] % 4:
            mvote["f" if q["region"][0] in fam["f"] else "b"][q["mirror"]] += 1
    facing = {v: int(m[1] > m[0]) for v, m in mvote.items()}
    sil, out = {}, {}

    def rescue_one(cid):
        p = pl.get(cid)
        if cid in matches:
            return True
        if p is None or not (0.5 <= p["part"] <= 1.3) or cid not in hidden:
            return False
        art = _cell_rgba(base, base.blocks[0].cells[-cid], cache)
        if (art[..., 3] >= 128).sum() < 2000:
            return False
        vs = views.get(cid, set())
        view = next(iter(vs)) if len(vs) == 1 else ("f" if p["region"][0] in fam["f"] else "b")
        a0 = _silhouette(art)
        best = None
        mir = facing[view]
        for tk in cand:
            if tk[0] not in fam[view]:
                continue
            if (tk, mir) not in sil:
                sil[(tk, mir)] = _silhouette(twin[tk]["img"][:, ::-1] if mir else twin[tk]["img"])
            s = _iou(a0, sil[(tk, mir)])
            if best is None or s > best[0]:
                best = (s, tk)
        if best is None:
            return False
        fi = new_frame(pairs[best[1]], mir, 0)
        g = ground_point(art)
        nx, ny = gp_new[fi]
        matches[cid] = dict(frame=fi, dx=int(round(g[0] - nx)), dy=int(round(g[1] - ny)))
        hidden.remove(cid)
        out[cid] = f"{best[1][0]}:{best[1][2]}{'m' if mir else ''} iou {best[0]:.2f}"
        return True
    return rescue_one, out


def _hold(b, base, matches, gp_new, cache, rescue_one=None):
    """A key whose cell has no drawing (a part or an effect layer of the template) would leave a gap in the body.
    The main body layer is handled first.  A hidden cell is held (keeps showing the layer's previous pose) unless
    another layer shows a pose at that moment (Dragon King 1501 t12: two dragons) or the cell has (almost) no art;
    the held drawing stands on the hidden cell's own ground point, so hops and dashes keep their motion.  Hiding small
    part cells instead was tried: it blanked the monster in skill animations of 2050 / 2110 / 2140 / 2190.  A layer's
    first key with nothing earlier to hold is rescued.
    -> {anim id: number of held keys}"""
    area, synth, held = {}, {}, {}

    def art_area(cid):
        if cid not in area:
            c = base.blocks[0].cells[-cid] if cid < 0 and -cid < len(base.blocks[0].cells) else None
            area[cid] = 0 if c is None or not c.w else int((_cell_rgba(base, c, cache)[..., 3] >= 128).sum())
        return area[cid]

    for an in b.animations:
        nodes = [ni for ni, depth, parent in b.walk(an.root) if b.nodes[ni].first_key >= 0 and b.nodes[ni].num_keys]

        def shown_by_other(ni, t):
            for nj in nodes:
                if nj != ni:
                    act = [k for k in b.node_keys(b.nodes[nj]) if k.time <= t]
                    if act and act[-1].cell in matches:
                        return True
            return False

        nodes.sort(key=lambda nj: -sum(1 for k in b.node_keys(b.nodes[nj]) if k.cell in matches))
        for ni in nodes:
            n = b.nodes[ni]
            last = None
            for k in b.keys[n.first_key:n.first_key + n.num_keys]:
                if not k.cell:
                    last = None
                elif k.cell in matches:
                    last = (k.cell, matches[k.cell]["frame"])
                elif last is None:
                    if rescue_one is not None and not shown_by_other(ni, k.time) and rescue_one(k.cell):
                        last = (k.cell, matches[k.cell]["frame"])
                else:
                    if art_area(k.cell) < HOLD_MIN_PX or shown_by_other(ni, k.time):
                        k.cell = 0          # hidden here; the pose is still held at the layer's later gaps
                        continue
                    fi = last[1]
                    if (k.cell, fi) not in synth:
                        g = ground_point(_cell_rgba(base, base.blocks[0].cells[-k.cell], cache))
                        nx, ny = gp_new[fi]
                        sid = -(800000 + len(synth))
                        matches[sid] = dict(frame=fi, dx=int(round(g[0] - nx)), dy=int(round(g[1] - ny)))
                        synth[(k.cell, fi)] = sid
                    k.cell = synth[(k.cell, fi)]
                    held[an.id] = held.get(an.id, 0) + 1
    return held


def idle_anims(b, pl, troles):
    """{anim id: 'f' / 'b'}: the idle loops = looping animations showing at least two whole poses, all of them the
    template's stand / idle poses (1001 / 1007 everywhere, 1051 / 1057 on Dragon King; Prinny's 1051 spin is not)"""
    calm = {k for k, rs in troles.items() if any(r[1] in ("stand", "idle") for r in rs)}
    idle = {k for k, rs in troles.items() if any(r[1] == "idle" for r in rs)}
    out = {}
    for an in b.animations:
        if an.id % 10 not in (1, 7) or not anm.animation_info(b, an)["loop"]:
            continue
        ks = {k for t, k in _anim_poses(b, pl, an)}
        if len(ks) >= 2 and ks <= calm and ks & idle:
            out[an.id] = "f" if an.id % 10 == 1 else "b"
    return out


def _idle_cycles(b, pl, matches, r, new_frame, frames, gp_new, cell_gp, anims, hover=None):
    """Idle loops: the body layer shows every wait drawing of its view once, evenly over the loop (the template's
    idle collapses to 2-3 twin poses).  The first drawing stands where the loop's first cell stood, the others on
    its feet (register_feet); keys before the loop start show the first drawing.  Other layers' poses are hidden.
    -> {anim id: [wait region numbers]}"""
    waits = {"f": [x for x in (r.get("wait_front", {}).get("idle") or []) if x],
             "b": [x for x in (r.get("wait_back", {}).get("idle") or []) if x]}
    done, ids = {}, {}
    for an in b.animations:
        view = anims.get(an.id)
        if view is None or len(waits[view]) < 2:
            continue
        info = anm.animation_info(b, an)
        l0, l1 = info["loop"]
        best, bn = None, 0
        for ni, depth, parent in b.walk(an.root):
            c = sum(1 for k in b.node_keys(b.nodes[ni]) if k.cell in matches)
            if c > bn:
                best, bn = ni, c
        if best is None:
            continue
        node = b.nodes[best]
        first = next((k for k in b.node_keys(node) if k.cell in cell_gp), None)
        if first is None:
            continue
        gx, gy = cell_gp[first.cell]
        p0 = pl.get(first.cell)
        mir, kk = (p0["mirror"], p0["k"]) if p0 else (0, 0)
        seq = waits[view]
        fis = [new_frame(n, mir, kk) for n in seq]
        img0 = frames[fis[0]]["rgba"]
        X0, Y0 = gx - gp_new[fis[0]][0], gy - gp_new[fis[0]][1]
        new_keys = []
        for j, fi in enumerate(fis):
            img = frames[fi]["rgba"]
            X, Y = X0, Y0
            if j:
                dx, dy, s = register_feet(img0, img)
                if s >= FEET_IOU:
                    X, Y = X0 + dx, Y0 + img0.shape[0] - img.shape[0] + dy
                else:
                    X, Y = gx - gp_new[fi][0], gy - gp_new[fi][1]
            # a cell id per (drawing, first cell): the placement is relative to that cell's pivot
            cid = ids.setdefault((fi, first.cell, int(round(X)), int(round(Y))), -(900000 + len(ids)))
            dy_off = _hover_offset(hover, view, "idle")     # DRPGHOVER1: the wait drawings float with the body
            matches[cid] = dict(frame=fi, dx=int(round(X)), dy=int(round(Y) + dy_off))
            k = copy.copy(first)
            k.time = 0 if j == 0 else l0 + int(round(j * (l1 - l0) / len(fis)))
            k.flags = first.flags & ~0xFF
            k.cell = cid
            new_keys.append(k)
        node.first_key, node.num_keys = len(b.keys), len(new_keys)
        b.keys.extend(new_keys)
        for ni, depth, parent in b.walk(an.root):
            if ni != best:
                for k in b.node_keys(b.nodes[ni]):
                    if k.cell in matches:
                        k.cell = 0
        done[an.id] = [x[2] for x in seq]
    return done


FX_ANIM = lambda aid: aid >= 1500       # noqa: E731  attacks / skills (1501.. specials, 2071 attack, 3xxx, 4xxx)
FX_DIR = os.path.join(os.path.dirname(__file__), "data", "monster_fx")


def load_fx(cls):
    """data/monster_fx/<template>.json: the template's effects a new monster keeps.
    {"breath": {"cells": [D5 cell numbers of the breath layers],
                "mouth": {"front:<twin region>": [x, y], ...}}}   the template twin's mouth in its DRPG drawings"""
    p = os.path.join(FX_DIR, f"{int(cls)}.json")
    if not os.path.exists(p):
        return {}
    with open(p) as f:
        return json.load(f)


def _mouth_table(d):
    """{"front:13080": [x, y]} -> {(sheet, 'loose', 13080): (x, y)}"""
    out = {}
    for k, v in (d or {}).items():
        if ":" in k and not k.startswith("_"):
            s, n = k.split(":")
            out[(s, drpgmap.LOOSE, int(n))] = (float(v[0]), float(v[1]))
    return out


def _marker(img, pt):
    m = np.zeros_like(img)
    x, y = int(round(pt[0])), int(round(pt[1]))
    m[max(0, y - 2):y + 3, max(0, x - 2):x + 3] = 255
    return m


def _twin_point(twin, p, pt):
    """cell coordinates of point pt (in the twin's region drawing) when the drawing is placed by twin-map placement p:
    a marker drawn there goes through drpgmap.cell_image exactly like the drawing"""
    key = tuple(p["region"])
    if key[1] == drpgmap.LOOSE:
        key = drpgmap._loose_near(twin, key[0], key[2]) or key
    r = twin.get(key)
    if r is None:
        return None
    res = drpgmap.cell_image({key: dict(r, img=_marker(r["img"], pt))}, dict(p, region=list(key)))
    if res is None:
        return None
    img, (dx, dy) = res
    ys, xs = np.nonzero(img[..., 3])
    return dx + xs.mean(), dy + ys.mean()


def _new_point(new, src, pt):
    """frame coordinates of point pt (in the new monster's region drawing) for frame source (key, mirror, k, crop)"""
    nkey, mirror, k, (x0, y0) = src
    m = drpgmap._untransform(_marker(new[nkey]["img"], pt), mirror, k)
    ys, xs = np.nonzero(m[..., 3])
    return (xs.mean() - x0, ys.mean() - y0) if len(xs) else None


def _states(b, an, t):
    """{node: (parent world matrix, active key, world matrix, pivot)} of animation `an` at frame t"""
    out = {}

    def rec(ni, parent, seen):
        while 0 <= ni < len(b.nodes) and ni not in seen:
            seen.add(ni)
            n = b.nodes[ni]
            ks = b.node_keys(n)
            act, m, piv = None, parent, (0.0, 0.0)
            a = anm._active_key(ks, t) if ks else None
            if a is not None:
                k, nx, f = a
                act = k
                vals, pts, col = anm._key_state(b, n, k, nx, f)
                m = parent @ anm._mat(*vals)
                piv = tuple(pts[0])
            out[ni] = (parent, act, m, piv)
            if (not ks or act is not None) and n.child >= 0:
                rec(n.child, m, seen)
            ni = n.next

    rec(an.root, np.eye(3), set())
    return out


def _aim_breath(b, matches, frames, cell_twin, frame_src, twin, new, cells, tmouth, nmouth, base=None,
                cache=None, fade=()):
    """The template's breath layers come out of the new monster's mouth.  Per animation, the breath layer groups
    (the top-most layers drawing the breath cells) move by (new mouth - template mouth), both taken through the body
    drawing shown at the breath's first moment that has mouth points on both sides (the template's twin drawing and
    the new drawing share the body cell's place, so the shift is that cell-space difference turned into world
    space).  The stream keeps the template's own motion.  -> report {anim id: [(key time, (dx, dy))], 'missing'}"""
    rep = {"missing": set()}
    for an in b.animations:
        par = {ni: p for ni, d, p in b.walk(an.root)}
        show = {ni for ni in par if any(k.cell in cells for k in b.node_keys(b.nodes[ni]))}
        if not show:
            continue

        def under_breath(ni):
            q = par.get(ni)
            while q is not None and q >= 0:
                if q in show:
                    return True
                q = par.get(q)
            return False
        groups = [ni for ni in show if not under_breath(ni)]
        offsets = {}
        times = sorted({k.time for g in groups for k in b.node_keys(b.nodes[g])})
        for t in times:
            st = _states(b, an, t)
            best = None
            for ni, (P, k, M, piv) in st.items():
                if k is None or ni in show or k.cell not in matches or k.cell in cells:
                    continue
                fi = matches[k.cell]["frame"]
                if fi not in frame_src:
                    continue
                area = int((frames[fi]["rgba"][..., 3] > 0).sum())       # the body = the biggest drawing shown
                if best is None or area > best[0]:
                    best = (area, k, M, piv)
            if best is None:
                continue
            area, k, M, piv = best
            p = cell_twin.get(k.cell)
            src = frame_src[matches[k.cell]["frame"]]
            tk = tuple(p["region"]) if p is not None else None
            if tk is None or tk not in tmouth:
                rep["missing"].add(f"t:{tk[0]}:{tk[2]}" if tk else f"t:held cell {k.cell}")
                continue
            if src[0] not in nmouth:
                rep["missing"].add(f"n:{src[0][0]}:{src[0][2]}")
                continue
            tp = _twin_point(twin, p, tmouth[tk])
            npt = _new_point(new, src, nmouth[src[0]])
            if tp is None or npt is None:
                continue
            m = matches[k.cell]
            d_cell = np.array([m["dx"] + npt[0] - tp[0], m["dy"] + npt[1] - tp[1]])
            h, w = frames[m["frame"]]["rgba"].shape[:2]
            mouth = M @ np.array([m["dx"] + npt[0] - piv[0], m["dy"] + npt[1] - piv[1], 1.0])
            centre = M @ np.array([m["dx"] + w / 2 - piv[0], m["dy"] + h / 2 - piv[1], 1.0])
            offsets[t] = (M[:2, :2] @ d_cell, mouth[:2], centre[:2])
        if not offsets:
            continue
        # one aim per animation, at the breath's first moment: the stream then moves exactly as the template's
        # (re-aiming at every key made it jump when the body changed drawing mid-breath, Dragon King 4017 t10)
        off, mouth, centre = offsets[min(offsets)]
        done = []
        for g in groups:
            n = b.nodes[g]
            for ki in range(n.first_key, n.first_key + n.num_keys):
                key = b.keys[ki]
                P = _states(b, an, key.time)[g][0]
                dl = np.linalg.solve(P[:2, :2], off) if abs(np.linalg.det(P[:2, :2])) > 1e-9 else off
                xf = b.transforms[key.xform]
                b.transforms.append(anm.Transform(int(round(xf.x + dl[0])), int(round(xf.y + dl[1])), xf.pivot, xf.unk,
                                                  xf.sx, xf.sy, xf.rot))
                key.xform = len(b.transforms) - 1
                done.append((key.time, tuple(int(round(v)) for v in off)))
        rep[an.id] = done
        if an.id in fade:
            forward = 1.0 if mouth[0] >= centre[0] else -1.0
            rep.setdefault("faded", {})[an.id] = _fade_behind(b, an, show, cells, matches, frames, base, cache, mouth,
                                                              forward)
    return rep


FADE_ZERO_BEHIND = 8       # px behind the mouth where the breath has faded out ...
FADE_FULL_AHEAD = 20       # ... and in front of it where it shows fully: the fire emerges from the mouth
FADE_CONE = 0.6            # px further ahead per px above / below the mouth: the fire opens out from the mouth like a
                           # cone instead of starting at a straight edge (the game blends it additively: a straight
                           # faded edge still shows as a line)


def _fade_behind(b, an, show, cells, matches, frames, base, cache, mouth, forward):
    """The breath part behind the mouth (a torrent trailing back over the template's head and shoulders) fades out,
    so the fire visibly starts at the new monster's mouth: every breath key of the animation gets a copy of its cell
    art whose pixels fade by their world x behind the mouth (forward = +1 facing right, -1 facing left).  Breath
    keys are steps (no tweens, no meshes), so one copy per key is exact.  -> keys changed"""
    copies, changed = {}, 0
    for ni in show:
        n = b.nodes[ni]
        for ki in range(n.first_key, n.first_key + n.num_keys):
            key = b.keys[ki]
            if key.cell not in cells:
                continue
            st = _states(b, an, key.time)
            P, act, M, piv = st[ni]
            c = base.blocks[0].cells[-key.cell]
            if not c.w or not c.h:
                continue
            sig = (key.cell, tuple(np.round(M[:2].ravel(), 3)), piv)
            if sig not in copies:
                art = _cell_rgba(base, c, cache).copy()
                h, w = art.shape[:2]
                xs = np.arange(w)[None, :] - piv[0]
                ys = np.arange(h)[:, None] - piv[1]
                wx = M[0, 0] * xs + M[0, 1] * ys + M[0, 2]
                wy = M[1, 0] * xs + M[1, 1] * ys + M[1, 2]
                ahead = (wx - mouth[0]) * forward - FADE_CONE * np.abs(wy - mouth[1])
                f = np.clip((ahead + FADE_ZERO_BEHIND) / (FADE_ZERO_BEHIND + FADE_FULL_AHEAD), 0.0, 1.0)
                if f.min() >= 1.0:
                    copies[sig] = key.cell
                elif not (art[..., 3] * f > 8).any():
                    copies[sig] = 0
                else:
                    art[..., 3] = (art[..., 3] * f).astype(np.uint8)
                    frames.append(dict(rgba=np.ascontiguousarray(art)))
                    sid = -(700000 + len([s for s in matches if -800000 < s <= -700000]))
                    matches[sid] = dict(frame=len(frames) - 1, dx=0, dy=0)
                    copies[sig] = sid
            if copies[sig] != key.cell:
                key.cell = copies[sig]
                changed += 1
    return changed


def _keep_fx(b, base, pl, matches, frames, cache, only=None):
    """the template's own effect layers (Dragon King's fire breath, flame bursts) in attack / skill animations stay
    as they are: cells that are not a pose, used ONLY by attack / skill animations, and not drawn in the body's own
    colours (Dragon King's horns have their own layers).  only: exactly these (merged, negative) cells instead"""
    if only is not None:
        kept = []
        for cid in sorted(only):
            if cid in matches or -cid >= len(base.blocks[0].cells):
                continue
            c = base.blocks[0].cells[-cid]
            if not c.w or not c.h:
                continue
            frames.append(dict(rgba=np.ascontiguousarray(_cell_rgba(base, c, cache))))
            matches[cid] = dict(frame=len(frames) - 1, dx=0, dy=0)
            kept.append(cid)
        return kept
    used = {}
    for an in b.animations:
        for ni, depth, parent in b.walk(an.root):
            for k in b.node_keys(b.nodes[ni]):
                if k.cell:
                    used.setdefault(k.cell, set()).add(an.id)
    cnt, tot = Counter(), 0
    for cid, p in pl.items():
        if is_pose(p) and -cid < len(base.blocks[0].cells):
            q = _cell_rgba(base, base.blocks[0].cells[-cid], cache)
            q = q[q[..., 3] >= 128][:, :3]
            cnt.update(map(tuple, q))
            tot += len(q)
    body = {c for c, n in cnt.items() if n > 0.003 * max(1, tot)}
    kept = []
    for cid, aids in used.items():
        if cid in matches or cid >= 0 or -cid >= len(base.blocks[0].cells):
            continue
        p = pl.get(cid)
        if (p is not None and p["part"] <= 1.3) or not all(FX_ANIM(a) for a in aids):
            continue
        c = base.blocks[0].cells[-cid]
        if not c.w or not c.h:
            continue
        art = _cell_rgba(base, c, cache)
        if (art[..., 3] > 0).sum() < 10:
            continue
        q = art[art[..., 3] >= 128][:, :3]
        if len(q) and np.mean([tuple(x) in body for x in q]) > 0.5:
            continue
        frames.append(dict(rgba=np.ascontiguousarray(art)))
        matches[cid] = dict(frame=len(frames) - 1, dx=0, dy=0)
        kept.append(cid)
    return kept
