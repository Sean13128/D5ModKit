"""Caster copies and the sprite bank the game binds them to (COPYBANK1, 2026-12-06).

A script's `6410 dest, 1256` / `6410 dest, 11256` (mode 0 / 1: "copy actor 1256, the caster") calls
`unit_copy_appearance` (decomp 0x14014a220).  The copy does not take the caster's bank: it takes the sprite id of the
caster's character row (`char.dat` +0xd4, `B`) and adds an offset read from the last digit of the caster's currently
bound anm id `N` (unit +0x2a6): 1 -> +1, 2 -> +2 (only while N < 3000), anything else -> +0
(`unit_set_appearance` 0x14014ea10 requests `B + offset`).  The vanilla game keeps that safe by layout: a base id ends
in 0, its +1 companion bank is a reduced copy, its +2 bank is a small standing picture that no copy plays a motion on.

An imported unique whose art id ends in 1 or 2 breaks the layout: Kurtis 922 binds the copy to bank 924, a
three-animation stub, so every pose the script plays on the copy is absent and the copy draws nothing (measured live,
TWINFIX15LIVE).  `check_mod` reports it offline, from a built mod folder, and `importcore.copy_bank_gate` fails the
build.

Motion m on a unit is animation m*10+1 (front) / m*10+7 (back) (`skillmotions.anims_of`).  A copy is *broken* when a
motion the script plays on it is absent from the bank it is bound to although the caster's own bank holds it; a motion
absent from both is the business of `importcore.skill_motion_gate` (vanilla runs those too: the game falls back to the
first animation).
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path

from . import choreo
from .skillmotions import Survey, anims_of

# facings ($60201) and the other scene branch variable the choreographies test ($60730) the scan tries
FACINGS = (0, 1, 2, 3)
BRANCHES = (1, 2, 3, 4, 5)
REBIND = (0x6402, 0x6405, 0x6411)        # give the slot a sprite of its own: the copy is gone


def bound_bank(sprite):
    """the anm id a unit of char row sprite `sprite` is bound to in battle (skillmotions: +1 above 2000)"""
    sprite = int(sprite)
    return sprite + (1 if sprite > 2000 else 0)


def copy_offset(bound):
    """offset `unit_copy_appearance` adds to the char row's sprite id for a source bound to anm `bound`"""
    bound = int(bound)
    if bound < 3000 and bound % 10 in (1, 2):
        return bound % 10
    return 0


def copy_bank(sprite, bound=None):
    """(bank a copy of that unit requests, the source's bound anm id)"""
    n = bound_bank(sprite) if bound is None else int(bound)
    return int(sprite) + copy_offset(n), n


def copy_events(ops, sprite):
    """[{dest, frame, bank, motions (6510 pose ids), anims (6500 exact animation ids), source}] of one simulated tree.

    Tracks every `6410 dest, mode*10000 + n` (mode 0 / 1) whose source is the caster or an earlier caster copy (a copy
    of a copy binds the first copy's bank: its anm id is the bank's).  Sources the scan cannot bind (the target, a
    unit the script did not copy) are returned with `bank` None.  A slot that gets its own sprite (6402 / 6405 / 6411,
    or 6410 mode 2+) stops being a copy."""
    caster_n = bound_bank(sprite)
    live, out = {}, []

    def close(d):
        rec = live.pop(d, None)
        if rec:
            rec["motions"] = sorted(rec["motions"])
            rec["anims"] = sorted(rec["anims"])
            out.append(rec)
    for op in ops:
        c, a = op.cid, op.args
        if not a or not isinstance(a[0], int):
            continue
        if c == 0x6410 and 1000 <= a[0] < 1256:
            close(a[0])
            mode, num = choreo.copy_source(a[1]) if len(a) > 1 else (9, 0)
            if mode >= 2:
                continue
            src = choreo.actor_id(num)
            if src == choreo.CASTER:
                bank, n = copy_bank(sprite, caster_n)
            elif src in live and live[src]["bank"] is not None:
                bank, n = copy_bank(sprite, live[src]["bank"])
            else:
                bank, n = None, None
            live[a[0]] = dict(dest=a[0], frame=op.frame, bank=bank, source=src, bound=n, motions=set(), anims=set())
        elif c in REBIND and a[0] in live:
            close(a[0])
        elif c == 0x6510 and a[0] in live and len(a) > 1 and isinstance(a[1], int):
            live[a[0]]["motions"].add(abs(a[1]))
        elif c == 0x6500 and a[0] in live and len(a) > 1 and isinstance(a[1], int):
            live[a[0]]["anims"].add(abs(a[1]))      # cmd_6500: an exact animation id (D1C scripts: 1611, 1617)
    for d in list(live):
        close(d)
    return out


class CopyBankSurvey(Survey):
    """skillmotions.Survey plus the caster-copy scan"""

    def mod_events(self, mod):
        """the events a mod adds: its skills.json events and its script patch (normal-attack events 12010<id>)"""
        mod = Path(mod)
        text = {}
        for rel in ("patches/skills/skills.json", "patches/script/script.json"):
            p = mod / rel
            if p.is_file():
                text.update(json.loads(p.read_text(encoding="utf-8")).get("events") or {})
        return text

    def roots(self, mod, row):
        """[(label, root event id, events)] the unit can run: each learn-list skill, the normal-attack events"""
        mod = Path(mod)
        self._load_skills(mod)
        text = self.mod_events(mod)
        evs = self.events(mod, text) if text else self.vanilla
        out = []
        n = min(int(row.get("learn_count") or 0), 16)
        for i in range(1, n + 1):
            sid = int(row.get(f"learn{i}_skill") or 0)
            if not sid:
                continue
            ev, root = evs, None
            if sid in self.mskills:
                m, root, mtext = self.mskills[sid]
                ev = self.events(m, mtext)
            else:
                try:
                    root = self.sc.root_of(sid)
                except Exception:                              # noqa: BLE001
                    root = None
            if root is not None and int(root) in ev:
                out.append((f"skill {sid}", int(root), ev))
        sprite = int(row.get("sprite_id") or 0)
        for base, name in ((12010000, "attack"), (12110000, "attack (skipped effects)"), (12210000, "attack (cut short)")):
            if base + sprite in evs:
                out.append((name, base + sprite, evs))
        return out

    def simulate(self, ev, root, facings=FACINGS, branches=BRANCHES):
        for f, b in itertools.product(facings, branches):
            ctx = choreo.Context(loading=True, in_battle=(1, 2010))
            ctx.vars[60201], ctx.vars[64000], ctx.vars[60730] = f, 1, b
            try:
                yield (f, b), choreo.simulate(ev, int(root), ctx)
            except Exception:                                  # noqa: BLE001  (unresolvable tree: skill_motion_gate's)
                return

    def _ids(self, mod, bank, kind):
        ids = self.bank_ids(mod, bank)
        if ids is not None and kind == 0:
            ids = ids | self.resident_ids()
        return ids

    def check_row(self, mod, row):
        """records for every learn-list skill / normal attack of a char row that puts a motion on a caster copy.

        status: `ok`, `broken` (a motion the caster's bank holds is absent from the copy's bank, or the copy's bank
        does not exist), `absent` (absent from both banks) or `unbound` (the copy's source is not the caster)."""
        sprite = int(row.get("sprite_id") or 0)
        kind = int(row.get("body_type") or 0)
        if not sprite:
            return []
        caster_ids = self._ids(mod, bound_bank(sprite), kind)
        recs = []
        for label, root, ev in self.roots(mod, row):
            seen = {}
            for (f, b), tl in self.simulate(ev, root):
                for c in copy_events(tl.ops, sprite):
                    key = (c["dest"], c["bank"], tuple(c["motions"]), tuple(c["anims"]))
                    seen.setdefault(key, (c, f, b))
            for (dest, bank, motions, anims), (c, f, b) in sorted(seen.items(), key=lambda kv: (kv[0][0], str(kv[0][1]), kv[0][2], kv[0][3])):
                rec = dict(mod=Path(mod).name, unit=int(row.get("id", 0)), sprite=sprite, skill=label, root=root,
                           dest=dest, source=c["source"], bank=bank, motions=list(motions), anims=list(anims), facing=f, branch=b,
                           frame=c["frame"])
                if bank is None:
                    rec["status"] = "unbound"
                else:
                    ids = self._ids(mod, bank, kind)
                    rec["bank_anims"] = None if ids is None else len(ids)
                    need = {x: anims_of(x) for x in motions if x}
                    need.update({a: (a,) for a in anims if a})
                    lost = {x: [a for a in an if (ids is None or a not in ids) and (caster_ids is None or a in caster_ids)]
                            for x, an in need.items()}
                    lost = {x: v for x, v in lost.items() if v}
                    absent = {x: [a for a in an if (ids is None or a not in ids)] for x, an in need.items()}
                    absent = {x: v for x, v in absent.items() if v}
                    rec["missing"] = {str(x): v for x, v in lost.items()}
                    rec["status"] = "broken" if lost else "absent" if absent else "ok"
                recs.append(rec)
        return recs

    def check_mod(self, mod):
        """copy records of every char row the mod adds whose copies bind a different bank than the row's own"""
        mod = Path(mod)
        p = mod / "patches" / "db" / "char.dat.json"
        if not p.is_file():
            return []
        out = []
        for row in json.loads(p.read_text(encoding="utf-8")).get("added") or []:
            sprite = int(row.get("sprite_id") or 0)
            if not sprite or copy_bank(sprite)[0] == bound_bank(sprite) or copy_offset(bound_bank(sprite)) == 0:
                continue                       # offset 0: the copy binds the row's own main bank (see risk_rows)
            out.extend(self.check_row(mod, row))
        return out
