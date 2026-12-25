#!/usr/bin/env python3
"""DRPGFIELDS1: Disgaea RPG packs against the RPG source -- values, idle clock, monster role pairing.

Report mode lists, per DRPG_Core_* / DRPG_Sample_* pack, what differs from the source; gate mode (--gate) exits 1 when a
check is over its threshold, so a donor value, a donor idle clock or a wrong monster pose can no longer ship silently
(SRCFID2-DRPG found all three in 146 of 146 installed packs and no gate looked).  Modelled on tools/d1c_motion_audit.py
(branch d1crig1).  Offline; reads built packs, never the game.

Checks (each can be switched off with --skip):
  values   char.dat rows against masters/character: kind_gender, res_fire/ice/wind/star and name_JP (source-exact),
           weapon mastery through d5lib.importers._drpg_fields.RANK_TO_D5 and the A2 base stats through
           statfidelity.drpg_map (rule), counted per pack.  --expect donor reports what a donor build would show.
  idle     the built idle animations 6001 / 6007 of every humanoid bank against the source front_wait / back_wait clip
           (loop length in ticks, number of poses); needs --rpg-root (the client's assetbundle folder) and UnityPy.
  monster  for monster-route banks: which source clip's drawings the built stand / idle / walk / hurt / attack / cast
           motions show (silhouette match against the unit's own atlas sprites, named by the source: walk01, damage,
           attack02, magic01 ...), against the clip the source names for that role.  A role is WRONG when a matched
           drawing is not in the expected clip.  Same inputs as idle.

  PYTHONPATH=<UnityPy folder> python tools/drpg_source_audit.py --mods <mods> --rpg-root <assetbundle> \\
      --masters <character.json> [--only Amagi,Aileen] [--json out.json] [--md out.md] [--gate]

Thresholds (gate): --max-value-packs (default 0), --max-idle-banks (0), --max-wrong-roles (0).  Exit 0 = pass, 1 = fail,
2 = a check could not run (a gate that cannot look must not pass).
"""
import argparse
import json
import os
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))

from d5lib import statfidelity as sf  # noqa: E402
from d5lib.importers import _drpg_fields as F  # noqa: E402

DONOR_BASE = [26, 15, 14, 15, 15, 15, 21, 16]          # vanilla Seraphina (char 40) base HP SP ATK DEF INT RES HIT SPD
ROLES = dict(stand=(1, 7), idle=(1001, 1007), walk=(11, 17), hurt=(1061, 1067), attack=(2071, 2077), cast=(1091, 1097))
EXPECT_CLIP = dict(stand=("wait",), idle=("wait",), walk=("walk",), hurt=("damage",), attack=("attack",),
                   cast=("magic_start", "magic_end"))
MIN_IOU = 0.55
BOUNDS = (-280, -340, 280, 140)
DEFAULT_MASTERS = ("{src}/drpg/masters/character.json", "/Volumes/Data/ai-tmp/claude/SRCFID2/drpg/masters/character.json")


# ----------------------------------------------------------------------------------------------- packs
def packs(mods, only=None):
    out = []
    for d in sorted(Path(mods).iterdir()):
        if d.name.startswith(("DRPG_Core_", "DRPG_Sample_")) and (d / "mod.json").is_file():
            if not only or any(o.lower() in d.name.lower() for o in only):
                out.append(d)
    return out


def pack_info(d):
    mj = json.loads((d / "mod.json").read_text(encoding="utf-8"))
    si = mj["source_import"]
    lid = si["leased_ids"]
    rows = json.loads((d / "patches/db/char.dat.json").read_text(encoding="utf-8")).get("added") or []
    banks = [dict(look=lid["looks"][0]["id"], sprite=lid["sprite"], type=lid["looks"][0]["type"])]
    for c in lid.get("costumes") or []:
        lk = next((x for x in lid["looks"] if x["id"] == c.get("look")), None)
        banks.append(dict(look=c.get("look"), sprite=c["sprite"], type=(lk or {}).get("type", "humanoid")))
    return dict(pack=d.name, base_id=si["source"]["character"]["base_id"], rows=rows, banks=banks,
                labels=si.get("field_labels"), options=si.get("importer_options") or {})


# ----------------------------------------------------------------------------------------------- values
def load_masters(path=None):
    cands = [path] if path else [c.format(src=os.environ.get("D5_SOURCE_DIR", "")) for c in DEFAULT_MASTERS]
    for c in cands:
        if c and Path(c).is_file():
            return {int(r["id"]): r for r in json.loads(Path(c).read_text(encoding="utf-8"))}
    raise FileNotFoundError("masters/character.json not found; pass --masters (prepared folder drpg/masters/character.json)")


def expected_values(master_row, medians, donor_base=DONOR_BASE):
    """{field: (value, label)} a source build writes for one character"""
    out = {k: (v, "source-exact") for k, v in F.row_values(master_row).items() if k != "name_JP"}
    out["name_JP"] = (master_row["name"], "source-exact")
    for k in [k for k in out if k.startswith("mastery_")]:
        out[k] = (out[k][0], "rule")
    src = sf.drpg_rows_from_master([master_row])[int(master_row["id"])]["base"]
    new = sf.drpg_map(src, list(donor_base), medians)
    for k in sf.DRPG_STATS:
        out["base_" + sf.STATS[k]] = (new[k], "rule")
    return out


NAME_TAG = ""        # DRPGTEXT1: the playtest tag after name_JP (" (DRPG)"); compared with the tag stripped ("by rule"), set by --name-tag


def check_values(info, master, medians):
    row = master.get(int(info["base_id"]))
    if row is None:
        return dict(status="no-source-row", differs=[], equal=0)
    want = expected_values(row, medians)
    differs = []
    equal = 0
    base = info["rows"][0]
    for k, (v, label) in want.items():
        got = base.get(k)
        if k == "name_JP" and NAME_TAG and isinstance(got, str) and got.endswith(f" ({NAME_TAG})"):
            got = got[:-len(NAME_TAG) - 3]
        if got == v:
            equal += 1
        else:
            differs.append(dict(field=k, built=base.get(k), source=v, label=label))
    return dict(status="ok" if not differs else "differs", equal=equal, differs=differs)


# ----------------------------------------------------------------------------------------------- idle / roles
def _bank(d, sprite):
    from d5lib import anm
    p = d / f"files/Anime/ANM_HI_JP.dat/anm{sprite}.lzs"
    return anm.load(str(p)) if p.is_file() else None


def built_clock(b, aid):
    from d5lib import anm
    bl = b.blocks[0]
    idx = next((i for i, a in enumerate(bl.animations) if a.id == aid), None)
    if idx is None:
        return None
    ft = anm.frame_times(b, idx)
    return dict(ticks=int(ft[-1]) if ft else 0, poses=max(0, len(ft) - 1))


def source_wait(unit, view):
    """the source wait clip's clock: loop ticks and distinct poses of the body timeline.  The body timeline is the one drawn from
    the wait atlas of this view (a prefab also carries effect and companion curves, and some looks draw other looks' wait
    sprites), the one with the most distinct drawings, then the largest sprites; consecutive switches to one drawing are
    one pose (the idle tool holds it, the clip only repeats the switch)"""
    import numpy as np
    c = unit["clips"].get(f"{view}_wait")
    if not c or c["main"] is None:
        return None
    role = f"wait_{view}"
    best, best_key = None, None
    for tl in c["timelines"]:
        keys = [k for _, k in tl if k]
        if not keys or any(k[0] != role for k in keys):
            continue
        key = (len(set(keys)), float(np.mean([unit["sprites"][k].shape[0] * unit["sprites"][k].shape[1] for k in keys])))
        if best_key is None or key > best_key:
            best, best_key = tl, key
    tl = best if best is not None else c["timelines"][c["main"]]
    runs = [k for i, (_, k) in enumerate(tl) if i == 0 or k != tl[i - 1][1]]
    return dict(ticks=round(c["stop"] * 60), poses=len(runs))


def declared_idle(d):
    """{look id: reason} for looks the build itself recorded as keeping the donor clock (receipt idle_clock events): the
    importer refused to change the bank's shape (hire-wheel freeze class, Sean's decision) or the tool refused the body"""
    f = d / "CORERPG1-receipt.json"
    if not f.is_file():
        return {}
    try:
        ev = json.loads(f.read_text(encoding="utf-8")).get("idle_clock") or []
    except ValueError:
        return {}
    return {int(e["unit"].rsplit(" ", 1)[1]): e["reason"] for e in ev if not e.get("applied") and e.get("unit", "").startswith("RPG unit ")}


def check_idle(d, info, unit_of):
    """per humanoid-route bank: built 6001 / 6007 clock against the source wait clip.  A bank whose pack receipt says the
    build kept the donor clock on purpose is ``declared`` (counted apart: it is a labelled donor, not a silent one)"""
    out = []
    declared = declared_idle(d)
    for bk in info["banks"]:
        b = _bank(d, bk["sprite"])
        if b is None or not any(a.id == 6001 for a in b.blocks[0].animations):
            continue                                  # a monster-route body: no donor idle animation; see check_monster
        unit = unit_of(bk["look"])
        for view, aid in (("front", 6001), ("back", 6007)):
            got, want = built_clock(b, aid), source_wait(unit, view)
            ok = bool(got and want and got["ticks"] == want["ticks"] and got["poses"] == want["poses"])
            rec = dict(look=bk["look"], sprite=bk["sprite"], view=view, built=got, source=want, equal=ok)
            if not ok and bk["look"] in declared:
                rec["declared"] = declared[bk["look"]]
            out.append(rec)
    return out


def shown(b, aid, unit, roles):
    """[(candidate sprite keys, iou)] for the distinct drawings an animation shows, in time order (candidates: every sprite
    of the unit's own atlases whose outline matches best; empty when no sprite matches at MIN_IOU)"""
    import numpy as np
    from d5lib import anm, rpgclipmap
    bl = b.blocks[0]
    idx = next((i for i, a in enumerate(bl.animations) if a.id == aid), None)
    if idx is None:
        return None
    ft = anm.frame_times(b, idx)
    if len(ft) > 10:
        ft = [ft[int(i * (len(ft) - 1) / 9)] for i in range(10)]
    seq = []
    for t in ft or [0]:
        it = anm.evaluate(b, ("id", aid), t, nested=True, game=True)
        if not it:
            continue
        img, _ = anm.render_items(b, it, 0, bounds=BOUNDS)
        a = np.asarray(img)
        if not (a[..., 3] > 16).any():
            continue
        keys, iou = rpgclipmap.best_sprites(a, unit["sprites"], roles)
        m = (keys if iou >= MIN_IOU else frozenset(), round(iou, 3))
        if not seq or seq[-1][0] != m[0] or not m[0]:
            seq.append(m)
    return seq


ACTION_CLIPS = ("walk", "damage", "attack", "magic_start", "magic_end", "jump")


def neutral_keys(unit, view):
    """the drawings every action may pass through: the wait clip's own, and any sprite two different action clips both show
    (the squat before a jump), and the pose each action clip starts on (the stand pose an attack starts from).  The source's own front_attack starts on them."""
    from d5lib import rpgclipmap
    keys = set(rpgclipmap.clip_names(unit, f"{view}_wait"))
    seen = {}
    for c in ACTION_CLIPS:
        names = rpgclipmap.clip_names(unit, f"{view}_{c}")
        if c != "damage" and names:
            keys.add(names[0])                      # the pose a clip starts from is the neutral stance it leaves
        for k in set(names):
            seen.setdefault(k, set()).add(c)
    return keys | {k for k, cs in seen.items() if len({"magic_end" if x == "magic_start" else x for x in cs}) >= 2}


def expected_keys(unit, view, role):
    """(allowed sprite keys, clip names): the clip the source names for the role, plus the neutral drawings (not for hurt)"""
    from d5lib import rpgclipmap
    keys, names = set(), []
    for suffix in EXPECT_CLIP[role]:
        name = f"{view}_{suffix}"
        if name in unit["clips"]:
            names.append(name)
            keys |= set(rpgclipmap.clip_names(unit, name))
    if keys and role != "hurt":
        keys |= neutral_keys(unit, view)
    return keys, names


def clips_with(unit, key, view):
    from d5lib import rpgclipmap
    return sorted(n for n in unit["clips"] if n.startswith(view + "_") and key in set(rpgclipmap.clip_names(unit, n)))


MONSTER_TEMPLATE = 2010
INPUT_ROLES = dict(stand="stand", walk="walk", hit="hurt", attack="attack", jump="cast")      # monstermap twin role -> D5 motion


def pairing_from_inputs(uid, fs, sprites_root, unit, source_roles):
    """{role: [sprite names]} the monster builder pairs for look ``uid``: the roles of the template twin's poses
    (monstermap.twin_roles) mapped through the pairing the builder uses (role file when given, else auto_roles ->
    pairs_from_roles), each new atlas piece named by the source sprite whose rectangle holds it.  Exact for the front
    sheets (no picture matching) -- it is what the build consumed; the built bank is checked separately."""
    import os
    from PIL import Image
    from d5lib import drpg, monstermap
    roots = [str(sprites_root)]
    rp = monstermap.source_role_path(uid)
    if source_roles and os.path.exists(rp):
        roles = monstermap.load_roles(rp)
    elif os.path.exists(monstermap.role_path(uid)):
        roles = monstermap.load_roles(monstermap.role_path(uid))
    else:
        roles = monstermap.auto_roles(fs, MONSTER_TEMPLATE, uid, roots=roots)
    pairs = monstermap.pairs_from_roles(fs, MONSTER_TEMPLATE, uid, roles, roots=roots)
    troles = monstermap.twin_roles(fs, MONSTER_TEMPLATE)
    regs = monstermap.regions(uid, roots)
    height = {sh: Image.open(p).size[1] for sh, p in drpg.unit_sheets(uid, roots).items()}
    info = unit.get("sprite_info") or {}

    def names(rk):
        r = regs.get(rk)
        if r is None:
            return ["?"]
        cx, cy = r["org"][0] + r["size"][0] / 2, r["org"][1] + r["size"][1] / 2
        hit = []
        for k, (x, y, w, h) in unit["rects"].items():
            meta = info.get(k)
            if k[0] != rk[0] or (meta is not None and not meta.get("own", True)):
                continue
            hh = meta.get("sheet_height") if meta is not None else None
            hh = hh if hh is not None else height[rk[0]]
            if x <= cx < x + w and hh - y - h <= cy < hh - y:
                hit.append(k[1])
        return sorted(hit) or ["?"]
    out = {}
    steps = {}
    for k, rs in troles.items():
        if k not in pairs:
            continue
        for view, role, step in rs:
            if view == "f" and (role in INPUT_ROLES or (role == "idle")):
                steps.setdefault("idle" if role == "idle" else INPUT_ROLES[role], {})[step] = pairs[k]
    for role, st in steps.items():
        seq = []
        for step in sorted(st):
            n = names(st[step])
            if not seq or seq[-1] != n:
                seq.append(n)
        out[role] = seq
    return out


def check_monster(d, info, unit_of, inputs=None):
    """per monster-route bank: the front roles judged from what the build paired (``inputs`` = dict(fs, sprites, roles) when
    given: exact), and always the built bank's drawings matched by picture (informational cross-check)"""
    out = []
    for bk in info["banks"]:
        b = _bank(d, bk["sprite"])
        if b is None or any(a.id == 6001 for a in b.blocks[0].animations):
            continue                                  # a humanoid-route body
        unit = unit_of(bk["look"])
        built = {}
        # informational: the monster idle (1001 / 1007) is the unit's own wait drawings on the template's clock
        out.append(dict(look=bk["look"], role="idle_clock", view="front", verdict="info", built=built_clock(b, 1001),
                        source=source_wait(unit, "front"), built_back=built_clock(b, 1007), source_back=source_wait(unit, "back")))
        for role, (fid, bid) in ROLES.items():
            for view, aid, rs in (("front", fid, ("front", "wait_front")), ("back", bid, ("back", "wait_back"))):
                seq = shown(b, aid, unit, rs)
                want, names_ = expected_keys(unit, view, role)
                if seq is None:
                    out.append(dict(look=bk["look"], role=role, view=view, anim=aid, verdict="no-animation"))
                    continue
                drawn = [c for c, _ in seq if c]
                bad = [c for c in drawn if want and not (c & want)]
                verdict = "no-source-clip" if not want else ("wrong" if bad else ("ok" if drawn else "unmatched"))
                name = lambda c: "/".join(sorted(k[1] for k in c)) if c else "?"      # noqa: E731
                rec = dict(look=bk["look"], sprite=bk["sprite"], role=role, view=view, anim=aid, verdict=verdict, basis="built-bank picture",
                           shows=[name(c) for c, _ in seq],
                           paired_with=sorted({n for c in drawn for k in c for n in clips_with(unit, k, view)})[:8],
                           should_be=names_, wrong=[name(c) for c in bad])
                if view == "front":
                    built[role] = rec
                out.append(rec)
        if inputs:
            pr = pairing_from_inputs(bk["look"], inputs["fs"], inputs["sprites"], unit, inputs["roles"])
            for role, seq in pr.items():
                if role not in ROLES:
                    continue
                want, names_ = expected_keys(unit, "front", role)
                keys = [{k for k in unit["sprites"] if k[1] == n and k[0] in ("front", "wait_front")} for sq in seq for n in sq if n != "?"]
                # a step is one drawing; its names are the sprites sharing that rectangle: right when any is allowed
                bad = [sq for sq in seq if want and "?" not in sq and not any(((r, n) in want) for n in sq for r in ("front", "wait_front"))]
                verdict = "no-source-clip" if not want else ("wrong" if bad else "ok")
                rec = dict(look=bk["look"], sprite=bk["sprite"], role=role, view="front", anim=ROLES[role][0], verdict=verdict,
                           basis="what the build paired (exact)", shows=["/".join(sq) for sq in seq],
                           paired_with=sorted({c for sq in seq for n in sq for r in ("front", "wait_front") for c in clips_with(unit, (r, n), "front")})[:8],
                           should_be=names_, wrong=["/".join(sq) for sq in bad],
                           built_picture=(built.get(role) or {}).get("verdict"))
                out = [x for x in out if not (x["look"] == bk["look"] and x["role"] == role and x["view"] == "front")] + [rec]
    return out


# ----------------------------------------------------------------------------------------------- mastery evidence
D5_DB = "/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)/Data/Database/Database_0.dat"
D5_FIELDS = dict(zip(("mastery_sword", "mastery_fist", "mastery_spear", "mastery_bow", "mastery_gun", "mastery_axe", "mastery_staff"),
                     (1, 2, 3, 4, 5, 6, 7)))


def mastery_evidence(master):
    """RANK_TO_D5 against the D5 values of the characters that exist in both games (drpg_outfit_catalog twins: the RPG unit
    drawn exactly like the D5 character).  Returns the cross-tab, the exact-match counts of the rule and of two others."""
    import collections
    from d5lib import database
    db = database.load_database(D5_DB)
    t = database.load_table("char.dat", db.raw["char.dat"])
    cat = json.loads((KIT / "d5lib/data/drpg_outfit_catalog.json").read_text())["characters"]
    cross = collections.defaultdict(collections.Counter)
    n = 0
    for c in cat:
        d5, tw = t.find(c["class"]), master.get(c.get("twin"))
        if d5 is None or tw is None:
            continue
        n += 1
        for f, i in D5_FIELDS.items():
            cross[int(tw[f"weapon_mastery_rank_{i}"])][int(d5[f])] += 1
    pairs = sum(sum(c.values()) for c in cross.values())
    rules = {"RANK_TO_D5 (modal)": F.RANK_TO_D5, "5*ceil(rank/2)": {r: 5 * -(-r // 2) for r in range(11)},
             "2.5*rank rounded to 5, half down": {r: 5 * round((r * 2.5) / 5 - 1e-9) for r in range(11)}}
    hit = {name: sum(c[rule[r]] for r, c in cross.items()) for name, rule in rules.items()}
    return dict(characters=n, pairs=pairs, cross={r: dict(sorted(c.items())) for r, c in sorted(cross.items())},
                exact_matches=hit, exact_rate={k: round(v / pairs, 3) for k, v in hit.items()})


# ----------------------------------------------------------------------------------------------- run
def run(mods, masters_path=None, rpg_root=None, only=None, skip=(), expect="source", inputs=None):
    master = load_masters(masters_path)
    medians = sf.drpg_medians(sf.drpg_rows_from_master(list(master.values())))
    cache = {}

    def unit_of(look):
        if look not in cache:
            from d5lib import rpgclipmap
            cache[look] = rpgclipmap.load_unit(look, rpg_root)
        return cache[look]
    res = []
    for d in packs(mods, only):
        info = pack_info(d)
        rec = dict(pack=info["pack"], base_id=info["base_id"], labels=sorted((info["labels"] or {})), importer=info["options"])
        if "values" not in skip:
            rec["values"] = check_values(info, master, medians)
        if rpg_root and "idle" not in skip:
            rec["idle"] = check_idle(d, info, unit_of)
        if rpg_root and "monster" not in skip:
            rec["monster"] = check_monster(d, info, unit_of, inputs)
        cache.clear()
        res.append(rec)
    return res


def summarize(res):
    s = dict(packs=len(res), value_packs=0, value_fields=0, idle_banks=0, idle_declared=0, idle_checked=0, wrong_roles=0, roles_checked=0,
             monster_packs=0, monster_packs_wrong=0)
    for r in res:
        v = r.get("values")
        if v and v["differs"]:
            s["value_packs"] += 1
            s["value_fields"] += len(v["differs"])
        for i in r.get("idle") or []:
            s["idle_checked"] += 1
            if not i["equal"] and i.get("declared"):
                s["idle_declared"] += 1
            else:
                s["idle_banks"] += not i["equal"]
        # the back view's silhouettes tie too often to judge (the front view carries the verdict; back is informational)
        m = [x for x in r.get("monster") or [] if x["verdict"] in ("ok", "wrong") and x["view"] == "front"]
        if r.get("monster"):
            s["monster_packs"] += 1
        wrong = [x for x in m if x["verdict"] == "wrong"]
        s["roles_checked"] += len(m)
        s["wrong_roles"] += len(wrong)
        s["monster_packs_wrong"] += bool(wrong)
    return s


def markdown(res, s):
    out = ["# DRPG source audit", "", "```", json.dumps(s, indent=1), "```", ""]
    out.append("| pack | value fields differing | idle banks off | monster roles wrong |")
    out.append("|---|---:|---:|---|")
    for r in res:
        v = len((r.get("values") or {}).get("differs") or [])
        i = sum(not x["equal"] and not x.get("declared") for x in r.get("idle") or [])
        w = [f"{x['role']}/{x['view']}" for x in r.get("monster") or [] if x["verdict"] == "wrong"]
        out.append(f"| {r['pack']} | {v} | {i} | {', '.join(w)} |")
    return "\n".join(out) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mods", type=Path)
    ap.add_argument("--masters", help="masters/character.json (prepared folder or a dump)")
    ap.add_argument("--rpg-root", type=Path, help="the client's assetbundle folder (idle / monster checks)")
    ap.add_argument("--inputs", action="store_true", help="judge monster roles from what the build paired (needs --state, --sprites): exact")
    ap.add_argument("--state", type=Path, help="kit state folder of the game (backups) for --inputs")
    ap.add_argument("--game-path", type=Path, default=Path("/Volumes/Data/SteamLibrary/steamapps/common/Disgaea 5 Complete"))
    ap.add_argument("--sprites", type=Path, help="prepared folder drpg/sprites (the sheets of the template twins and the units) for --inputs")
    ap.add_argument("--source-roles", action="store_true", help="--inputs: use the source role files (monster_roles_src) where they exist, as the build does with --drpg-monster-roles")
    ap.add_argument("--only")
    ap.add_argument("--name-tag", default="DRPG", help="the playtest tag the packs' name slots carry (DRPGTEXT1); name_JP is compared with it stripped. '' = none")
    ap.add_argument("--skip", default="", help="comma list of values,idle,monster")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--md", type=Path)
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--max-value-packs", type=int, default=0)
    ap.add_argument("--max-idle-banks", type=int, default=0)
    ap.add_argument("--max-wrong-roles", type=int, default=0)
    ap.add_argument("--mastery-evidence", action="store_true", help="print the rank -> D5 mastery evidence (26 twin characters)")
    args = ap.parse_args(argv)
    global NAME_TAG
    NAME_TAG = args.name_tag
    skip = {x for x in args.skip.split(",") if x}
    if not args.mods and not args.mastery_evidence:
        ap.error("--mods is required")
    if args.mastery_evidence:
        print(json.dumps(mastery_evidence(load_masters(args.masters)), indent=1))
        return 0
    try:
        inputs = None
        if args.inputs:
            import json as _j
            from d5lib import gamefs, modsys
            inst = object.__new__(modsys.Installer)
            inst.backup_dir = str(args.state / "backups")
            inst.index = _j.loads((args.state / "backups.json").read_text())
            inputs = dict(fs=gamefs.GameFS(str(args.game_path), backup_resolver=inst.backup_resolver), sprites=args.sprites, roles=args.source_roles)
        res = run(args.mods, args.masters, args.rpg_root, args.only.split(",") if args.only else None, skip, inputs=inputs)
    except Exception as exc:                            # noqa: BLE001
        print(f"audit could not run: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    s = summarize(res)
    if args.json:
        args.json.write_text(json.dumps(dict(summary=s, packs=res), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.md:
        args.md.write_text(markdown(res, s), encoding="utf-8")
    print(json.dumps(s))
    if not args.gate:
        return 0
    if not args.rpg_root and not {"idle", "monster"} <= skip:
        print("gate: --rpg-root is needed for the idle / monster checks (or --skip them): not looked, not passed", file=sys.stderr)
        return 2
    fails = []
    if s["value_packs"] > args.max_value_packs:
        fails.append(f"{s['value_packs']} packs carry values that differ from the source (max {args.max_value_packs})")
    if s["idle_banks"] > args.max_idle_banks:
        fails.append(f"{s['idle_banks']} idle clocks differ from the source without a declared reason (max {args.max_idle_banks})")
    if s["wrong_roles"] > args.max_wrong_roles:
        fails.append(f"{s['wrong_roles']} monster roles show another clip's drawing (max {args.max_wrong_roles})")
    for f in fails:
        print("FAIL", f)
    print("PASS" if not fails else "FAIL")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
