#!/usr/bin/env python3
"""DRPGFIELDS1: a monster role file (d5lib/data/monster_roles/<uid>.json) read from the source's own AnimationClips.

`monstermap.auto_roles` pairs a new monster's atlas pieces with the template twin's by silhouette; for a monster whose
shape differs from the template it pairs wrongly (SRCFID2-DRPG: Amagi walks and flinches in its barrier-casting pose).
The source says which drawing plays which role: every DRPG look has the clips front_wait, front_walk, front_damage,
front_attack, front_magic_start, front_jump, and each clip's sprites are named (wait01, walk03, damage, attack04, magic02,
squat ...).  This tool turns the clips into the role file `monstermap.load_roles` reads:

  stand   first sprite of front_wait (a wait-sheet drawing: written under "wait_front")
  idle    the distinct sprites of front_wait in time order (wait sheet)
  walk    the distinct sprites of front_walk in order (a unit whose walk plays its wait drawings: under wait_front)
  hit     the sprite of front_damage
  crouch  the first front-sheet sprite of front_jump (the squat before the jump)
  jump    the cast / jump poses (D5 anim 1091 is the caster's cast motion): the distinct sprites of
          front_magic_start then front_magic_end, in order, else of front_jump (DRPGMONTL1)
  attack  every distinct sprite of front_attack in time order, including the walk-in / squat it shares with other
          clips (DRPGMONTL1: the clip's own drawing set, not only the drawings no other clip shows)

Clip sprites are tied to the atlas pieces `monstermap.regions` numbers by atlas place when the sprite belongs to the unit's
own atlas (otherwise by picture: outline and colour; unambiguous only when the score is high, else the role is left out and
`pairs_from_roles` falls back to shape for it).  A dependency-atlas sprite (`rpgclipmap.load_unit` keys sprites by atlas
bundle and path_id, RPGTIES1) uses the unit's own namesake when one exists, else the picture fallback.  The back and
wait-back sheets stay 'grid' (packed like the front).  Nothing here edits the importer's default path: the role file is read
only with `import_game.py drpg --drpg-monster-roles`.

  PYTHONPATH=<UnityPy folder> python tools/drpg_monster_roles.py --assetbundle <.../files/assetbundle> \\
      --sprites <prepared folder>/drpg/sprites --uid 20104 [--out d5lib/data/monster_roles/20104.json]
"""
import argparse
import json
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))

MATCH_MIN = 0.78     # a clip sprite is tied to an atlas piece only when picture score (IoU - colour error) is at least this


def distinct(seq):
    out = []
    for k in seq:
        if k not in out:
            out.append(k)
    return out


def _atlas_target(unit, key):
    """(key, sprite info) whose own-atlas rectangle places the clip sprite `key` (a dependency-atlas sprite goes by its
    own-atlas namesake when it has one; without it only the picture fallback applies)"""
    info = unit.get("sprite_info") or {}
    meta = info.get(key)
    target = key
    if meta is not None and not meta.get("own", True):
        twin = (unit.get("own_keys") or {}).get((key[0], key[1]))
        if twin is not None:
            target = twin
    return target, info.get(target)


def pieces_in_rect(unit, regs, atlas_height, key):
    """[(area, region key)] of the atlas pieces whose centre lies inside the clip sprite's own-atlas rectangle, the
    biggest last (a sprite can be drawn as several detached pieces, RPGPIECES1); [] when no rectangle places the sprite"""
    target, meta = _atlas_target(unit, key)
    rect = unit["rects"].get(target)
    if rect is None or not (meta is None or meta.get("own", True)):
        return []
    x, y, w, h = rect
    height = meta.get("sheet_height") if meta is not None else None
    if height is None:
        height = atlas_height.get(key[0])
    if height is None:
        return []
    top = height - y - h
    inside = []
    for rk, r in regs.items():
        if rk[0] != key[0]:
            continue
        cx, cy = r["org"][0] + r["size"][0] / 2, r["org"][1] + r["size"][1] / 2
        if x <= cx < x + w and top <= cy < top + h:
            inside.append((r["img"].shape[0] * r["img"].shape[1], rk))
    return sorted(inside)


def tie_to_regions(unit, regs, atlas_height):
    """{sprite key: (region key, score)} for the unit's sprites.

    Primary: the atlas place -- a region whose centre lies inside the sprite's own-atlas rectangle (Unity rectangles
    count y from the bottom, the bundle's sheet height flips them); a sprite made of several pieces takes the largest.
    Score 1.0.  A sprite drawn from a dependency atlas is not placed by that foreign rectangle: when the unit's own atlas
    has a sprite of the same role and name it ties that namesake, else only the picture fallback is used (RPGTIES1).
    Fallback: the picture (outline IoU minus colour error); only a high score is believed."""
    import numpy as np
    from d5lib import rpgclipmap
    sig = {}
    out = {}
    info = unit.get("sprite_info") or {}
    own_keys = unit.get("own_keys") or {}
    extra = unit.get("extra_sprites") or {}
    for key, im in unit["sprites"].items():
        if key[0] not in ("front", "wait_front", "back", "wait_back"):
            continue
        target, meta = _atlas_target(unit, key)
        inside = pieces_in_rect(unit, regs, atlas_height, key)
        if inside:
            out[key] = (inside[-1][1], 1.0)
            continue
        sm, sc = rpgclipmap.signature(unit["sprites"].get(target) if target in unit["sprites"] else extra.get(target, im))
        best = (None, -1.0)
        for rk, r in regs.items():
            if rk[0] != key[0]:
                continue
            if rk not in sig:
                sig[rk] = rpgclipmap.signature(r["img"])
            tm, tc = sig[rk]
            inter = sm & tm
            iou = float(inter.sum() / max(1, (sm | tm).sum()))
            err = float(np.abs(sc[inter] - tc[inter]).mean() / 255.0) if inter.any() else 1.0
            if iou - err > best[1]:
                best = (rk, iou - err)
        out[key] = best
    return out


def _view_roles(view, unit, regs, tied, report):
    """(main dict, wait dict) of one view ('front' or 'back') read from its clips ``<view>_wait`` ... ``<view>_jump``"""
    from d5lib import rpgclipmap
    wsheet = "wait_" + view
    names = lambda c: distinct(rpgclipmap.clip_names(unit, f"{view}_{c}"))            # noqa: E731
    wait, walk = names("wait"), names("walk")
    damage, jump, attack = names("damage"), names("jump"), names("attack")
    # DRPGMONTL1: the cast is magic_start then magic_end back to back (the humanoid timeline already builds it that way); the
    # role list keeps both halves in clip order instead of magic_start alone, so nothing the clip shows is left unnamed.
    magic = distinct(names("magic_start") + names("magic_end"))
    main, waitd = {}, {}

    def num(key, sheet):
        rk, score = tied.get(key, (None, -1))
        if rk is None or score < MATCH_MIN or rk[0] != sheet:
            report["unmatched"].append(dict(view=view, sprite=key[1], score=round(score, 3)))
            return None
        return int(rk[2])

    def nums(keys, sheet):
        got = [num(k, sheet) for k in keys]
        return [n for n in got if n is not None]

    def put(role, keys, single=False):
        """a role's sprites go to the sheet they live on: the view's main sheet when the clip uses any, else its wait sheet (a
        unit whose walk clip plays its wait drawings: the role file's wait dict answers the main role too)"""
        keys = [k for k in keys if k]
        f, w = [k for k in keys if k[0] == view], [k for k in keys if k[0] == wsheet]
        for group, sheet, dest in ((f, view, main), (w if not f else [], wsheet, waitd)):
            if group:
                got = nums(group, sheet)
                if got:
                    dest[role] = got[0] if single else got
    squat = next((k for k in jump if k[0] == view), None)
    put("walk", walk)
    put("hit", damage[:1], single=True)
    put("crouch", [squat], single=True)
    if squat is None and jump:
        # DRPGPIC2: a look whose jump clip plays only wait drawings (Colossal Prinny Blue, Dark Lord Valvolga) has no squat
        # drawing; its source "crouch" is the first drawing the jump clip shows (a wait-sheet drawing: the wait dict)
        put("crouch", [jump[0]], single=True)
    put("jump", magic if magic else jump)
    # DRPGMONTL1: the attack role is the attack clip's own distinct drawings in time order, including the drawings other clips
    # show too (the source's attack starts with its walk-in and squat).  Keeping only the exclusive drawings is what shortened
    # the role list below the clip's drawing set (Hanako 17 clip drawings, 12 named; Beatrice 8 vs 3).  Other roles may name the
    # same drawings; the template's attack steps are the free steps of the role.
    put("attack", distinct(attack))
    named = {n for v in main.values() for n in (v if isinstance(v, list) else [v])}
    main["other"] = sorted(r[2] for r in regs if r[0] == view and r[2] not in named)
    if wait:
        idle = nums([k for k in wait if k[0] == wsheet], wsheet)
        if idle:
            waitd["idle"] = idle
        s0 = num(wait[0], wsheet) if wait[0][0] == wsheet else None
        if s0 is not None:
            waitd["stand"] = s0
    return main, waitd, bool(wait or walk or damage or jump or attack)


def build_roles(uid, assetbundle, sprites_root, back=False):
    """-> (role dict, report) for look ``uid``.  ``back``: the back view too (DRPGPIC1) from the ``back_*`` clips; a back role
    the clips do not tie to a drawing is filled from the grid (the back sheet packed like the front), see monstermap"""
    from d5lib import monstermap, rpgclipmap
    unit = rpgclipmap.load_unit(uid, assetbundle)
    regs = monstermap.regions(uid, [str(sprites_root)])
    from PIL import Image
    from d5lib import drpg
    heights = {sh: Image.open(p).size[1] for sh, p in drpg.unit_sheets(uid, [str(sprites_root)]).items()}
    tied = tie_to_regions(unit, regs, heights)
    report = dict(uid=uid, unmatched=[], clips={c: len(unit["clips"].get(c, {}).get("timelines") or []) for c in
                                               ("front_wait", "front_walk", "front_damage", "front_attack",
                                                "front_magic_start", "front_jump")})
    front, waitd, _ = _view_roles("front", unit, regs, tied, report)
    roles = {"_about": f"read from the source clips of DRPG look {uid} (tools/drpg_monster_roles.py, DRPGFIELDS1)",
             "front": front, "back": "grid", "wait_front": waitd,
             "wait_back": "grid", "_flash": []}
    if back:
        bmain, bwait, any_back = _view_roles("back", unit, regs, tied, report)
        report["back_clips"] = {c: len(unit["clips"].get(c, {}).get("timelines") or []) for c in
                                ("back_wait", "back_walk", "back_damage", "back_attack", "back_magic_start", "back_jump")}
        if any_back:
            roles["_about"] += "; back view from the back_* clips (DRPGPIC1), roles not tied stay on the grid pairing"
            roles["back"], roles["wait_back"] = bmain, bwait
            roles["back_fill"] = roles["wait_back_fill"] = "grid"
            report["back_roles"] = {k: v for k, v in {**bmain, **{r: bwait[r] for r in bwait if r not in ("idle", "stand")}}.items() if k != "other"}
    report["roles"] = {k: v for k, v in {**front, **{r: waitd[r] for r in waitd if r not in ("idle", "stand")}}.items() if k != "other"}
    report["wait"] = roles["wait_front"]
    return roles, report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--assetbundle", required=True, type=Path)
    ap.add_argument("--sprites", required=True, type=Path, help="folder holding Sprites/Standard/BattleFront ... (prepared drpg/sprites)")
    ap.add_argument("--uid", required=True, type=int)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--back", action="store_true", help="also read the back view from the back_* clips (DRPGPIC1)")
    args = ap.parse_args(argv)
    roles, report = build_roles(args.uid, args.assetbundle, args.sprites, back=args.back)
    print(json.dumps(report, indent=1))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(roles, indent=1) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
