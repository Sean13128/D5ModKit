#!/usr/bin/env python3
"""What does an imported monster play when it attacks?  Offline, read-only.

    .venv-macos/bin/python tools/monster_attack_check.py PACK_FOLDER ... [--game CLEAN_GAME] [--exe EXE] [--json FILE]

For every monster row the packs add, in the order the game asks:

  event    the number the game's own lookup code returns, for the attack and for the counter: that piece of
           start_basic_attack is run in an emulator, on --exe as it is, or (default) on the clean exe with the kit's
           hook (d5lib.attacklookup) made for these packs
  donor    the event exists, and its text and that of the two skip events equal the donor's in the clean game
  pose     what the event makes the attacker play, tick by tick (d5lib.stage), pose 100 (stand ready) left out; the
           same whether the scripts read the character's sprite as its own number or as the donor's
  picture  the front and back motion of that pose in the pack's own bank, at the times the event really shows: a script
           can skip parts of a motion.  Something is drawn on every tick, and at least one drawing is not one the bank
           shows while standing, idling, walking or being hurt ("of its own")

Whether the drawing is the source game's attack, and how it looks in the game, is not settled here.
Exit 0 when every row passes.
"""
import argparse
import json
import os
import struct
import sys
from pathlib import Path

sys.dont_write_bytecode = True
KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))

from d5lib import (anm, attacklookup, choreo, database, exepatch, gamefs, newclasses, script, scriptpatch,  # noqa: E402
                   stage)

CLEAN = Path(os.environ.get("D5_CLEAN_GAME", "/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)"))
OTHER = (1, 11, 1001, 1061)                 # stand, walk, idle, hurt (front ids; the back view is + 6)
READY = 100                                 # the pose every attack starts from


class Lookup:
    """the game's own lookup code, run on one exe"""
    HEAP, STACK = 0x10000000, 0x20000000

    def __init__(self, exe):
        import pefile
        from unicorn import UC_ARCH_X86, UC_MODE_64, Uc
        self.sites = attacklookup.sites(exe)
        if len(self.sites) != 2:
            raise ValueError(f"{len(self.sites)} lookups found in this exe, not 2")
        pe = pefile.PE(data=exe, fast_load=True)
        self.mu = Uc(UC_ARCH_X86, UC_MODE_64)
        self.mu.mem_map(exepatch.IMAGE_BASE, (pe.OPTIONAL_HEADER.SizeOfImage + 0xFFFF) & ~0xFFFF)
        for s in pe.sections:
            self.mu.mem_write(exepatch.IMAGE_BASE + s.VirtualAddress,
                              exe[s.PointerToRawData:s.PointerToRawData + min(s.SizeOfRawData, s.Misc_VirtualSize)])
        self.mu.mem_map(self.HEAP, 0x10000)
        self.mu.mem_map(self.STACK, 0x10000)

    def run(self, char_id, sprite):
        """(attack event, counter event) for a unit with this character id whose char.dat row has this sprite"""
        from unicorn import x86_const as X
        mu, unit, rows, out = self.mu, self.HEAP, self.HEAP + 0x8000, {}
        mu.mem_write(unit + 0x2E04, struct.pack("<i", int(char_id)))
        mu.mem_write(unit + 0x2E0A, struct.pack("<h", 1))                              # the row index: row 1
        mu.mem_write(rows + 0x38C + 0xD4, struct.pack("<h", int(sprite)))
        for call, _, _ in self.sites:
            # "mov rax, [char.dat rows]" follows the two instructions of the sprite branch
            rel = struct.unpack("<i", mu.mem_read(call + 0x1B, 4))[0]
            mu.mem_write(call + 0x1F + rel, struct.pack("<Q", rows))
            attack = bytes(mu.mem_read(call - 11, 1)) == b"\xfa"                       # cmp r10d (attack) / r9d (counter)
            for r in (X.UC_X86_REG_R9, X.UC_X86_REG_R10):
                mu.reg_write(r, unit)
            mu.reg_write(X.UC_X86_REG_RSP, self.STACK + 0x8000)
            mu.emu_start(call - 0x1D, call + 0x4C, count=100000)
            if mu.reg_read(X.UC_X86_REG_RIP) != call + 0x4C or mu.reg_read(X.UC_X86_REG_RSP) != self.STACK + 0x8000:
                raise RuntimeError(f"the lookup at {call:#x} did not come back")
            out["attack" if attack else "counter"] = mu.reg_read(X.UC_X86_REG_ESI if attack else X.UC_X86_REG_EBX)
        return out["attack"], out["counter"]


def monster_rows(pack):
    p = Path(pack) / "patches/db/char.dat.json"
    return [r for r in (json.loads(p.read_text()).get("added") or [] if p.is_file() else []) if int(r["body_type"]) == 1]


def pack_events(pack):
    p = Path(pack) / "patches/script/script.json"
    return {int(k): v for k, v in (json.loads(p.read_text()).get("events") or {}).items()} if p.is_file() else {}


def donor_of(pack):
    """the Disgaea 5 class whose normal attack the pack was given: what the build recorded, else the unique's template,
    else 2010, the one body every Disgaea RPG monster is built on (_drpg_build)"""
    pack = Path(pack)
    si = json.loads((pack / "mod.json").read_text()).get("source_import") or {}
    if si.get("normal_attack"):
        return int(si["normal_attack"]["donor"])
    p = pack / "patches/characters/unique.json"
    if p.is_file():
        return int(json.loads(p.read_text())["template"])
    return 2010 if pack.name.startswith("DRPG_") else None


def body(text):
    return text.split("\n", 1)[1].strip() if "\n" in text else ""


def play(events, number, sprite=0):
    """[(tick, pose, steps since the pose started or was moved, time it was moved to, releases)] of the attacker, pose
    100 (stand ready) left out; None = no such event.  sprite: what the scripts read as its number ($62100-$62199)"""
    if number not in events:
        return None
    c = choreo.Context(loading=True, in_battle=(1, 2010))
    c.vars.update({60201: 0, 64000: 1, 62199: sprite})
    c.vars.update({62140 + k: sprite for k in range(10)})
    tl = choreo.simulate(events, number, c)
    sim, out = stage.StageSim(tl, stage.Setup(caster_sprite=2010)), []
    for t in range(1, tl.length + 1):
        ac = sim.at(t).actors.get(choreo.CASTER)
        if ac is not None and ac.motion not in (0, READY):
            out.append((t, ac.motion, ac.mtime - ac.seek, ac.seek, tuple(r - ac.seek for r in ac.releases)))
    return out


def spans(ticks):
    """[(first tick, last tick, pose, first time, last time in the pose)]: one entry per stretch the pose plays on"""
    out = []
    for t, pose, steps, seek, _ in ticks:
        now = seek + steps
        if out and out[-1][2] == pose and out[-1][1] == t - 1 and 0 <= now - out[-1][4] <= 3:      # up to 300 % speed
            out[-1][1], out[-1][4] = t, now
        else:
            out.append([t, t, pose, now, now])
    return [tuple(int(x) for x in o) for o in out]


def drawing(bank, aid, t):
    """the cells on screen at time t of a motion, as the game shows it, each with its tint in rough steps (Baal Slave
    attacks by darkening the picture he stands with); empty = nothing"""
    out = set()
    for i in anm.evaluate(bank, ("id", aid), t, nested=True, game=True):
        tint = [sum(i.color[c:16:4]) / 4 for c in range(4)]                       # the four corners' mean, RGB 128 = 1.0
        if i.cell.w and i.cell.h and tint[3] >= 8:
            out.add((i.cell.tex, i.cell.x, i.cell.y, i.cell.w, i.cell.h, *(round(v / 64) for v in tint)))
    return frozenset(out)


def drawings(bank, aid):
    """(keys, keys that draw, {drawing}) of a whole motion"""
    if not anm.has_animation(bank, aid):
        return 0, 0, set()
    all_ = [drawing(bank, aid, t) for t in anm.frame_times(bank, ("id", aid))]
    return len(all_), sum(map(bool, all_)), {d for d in all_ if d}


def on_screen(bank, aid, steps, seek, releases, depth=0):
    """(motion, time) drawn that many steps after the script moved the motion to `seek`: the control keys (loop, hold)
    count, and a motion held at its end goes on with the one its end key names (skilledit's clock and chain)"""
    bi, ai = anm._resolve_anim(bank, ("id", aid))
    b = bank.blocks[bi]
    control = anm.animation_info(b, b.animations[ai])["control"]
    if not control:
        return aid, int(seek + steps)
    t, held = anm.control_clock(control, int(steps), releases, int(seek))
    ends = [k for k in b.node_keys(b.nodes[b.animations[ai].root]) if k.flags & 0xFF == 5]
    if held and ends and depth < 6 and 0 <= ends[-1].param < len(b.params):
        nxt = int(b.params[ends[-1].param])
        if nxt != aid and anm.has_animation(bank, nxt):
            return on_screen(bank, nxt, held, 0, (), depth + 1)
    return aid, t


def check(packs, game=CLEAN, exe=None, log=print):
    packs = [Path(p) for p in packs]
    fs = gamefs.GameFS(str(game))
    clean = {}
    for e in script.ScriptFile.from_bytes(fs.read(scriptpatch.SCRIPT)).events:
        clean.setdefault(e.id, e)
    clean_ids = {int(r["id"]) for r in database.load_table("char.dat", fs.read(attacklookup.CHAR)).rows}
    events, rows = dict(clean), []
    for p in packs:
        for n, text in pack_events(p).items():
            events[n] = scriptpatch.parse_event_text(text)
        rows += [(p, r) for r in monster_rows(p)]
    if exe is None:
        exe = attacklookup.patch(fs.read(gamefs.EXE_FILE),
                                 attacklookup.ids([r for _, r in rows], clean_ids, events), log=lambda *_: None)
    game_code, own, out = Lookup(exe), attacklookup.table(exe), []
    text = lambda n, src: body(scriptpatch.event_text(src[n], annotate=False)) if n in src else None   # noqa: E731
    for p, r in rows:
        cid, sprite, donor = int(r["id"]), int(r["sprite_id"]), donor_of(p)
        attack, counter = game_code.run(cid, sprite)
        res = dict(pack=p.name, id=cid, sprite=sprite, name=r.get("name_EN"), event=attack, counter=counter, donor=donor,
                   rule=attacklookup.event(cid, sprite, own), problems=[])
        bad = res["problems"].append
        if attack != counter or attack != res["rule"]:
            bad(f"attack {attack}, counter {counter}, kit rule {res['rule']}")
        if attack not in events:
            bad(f"no event {attack}: the game plays {attacklookup.DEFAULT_EVENT} (pose 200)")
        for k, base in enumerate(newclasses.MONSTER_SCRIPTS):
            if donor and attack in events and text(attack + base - newclasses.MONSTER_SCRIPTS[0], events) != text(base + donor, clean):
                bad(f"{('attack', 'effects-skipped', 'cut-short')[k]} event is not donor {donor}'s")
        ticks = play(events, attack) or []
        for seen_as in {sprite, donor or sprite}:
            if (play(events, attack, seen_as) or []) != ticks:
                bad(f"the event plays differently when the scripts read the sprite as {seen_as}")
        res["poses"] = spans(ticks)
        path = p / f"files/Anime/ANM_HI_JP.dat/anm{sprite:05d}.lzs"
        bank = anm.load(path.read_bytes()) if path.is_file() else None
        res["pictures"] = {}
        for pose in sorted({x[2] for x in res["poses"]}) if bank else ():
            for view, off in (("front", 1), ("back", 7)):
                aid = pose * 10 + off
                keys, drawn, every = drawings(bank, aid)
                if not keys:
                    bad(f"{view} motion {aid} is not in the bank")
                    continue
                others = set().union(*(drawings(bank, o + off - 1)[2] for o in OTHER))
                seen = [drawing(bank, *on_screen(bank, aid, *x[2:])) for x in ticks if x[1] == pose]
                shown = set(filter(None, seen))
                blank = seen.count(frozenset())
                res["pictures"][aid] = dict(
                    keys=keys, drawn=drawn, pictures=len(every), own=len(every - others), ticks=len(seen), blank=blank,
                    shown=len(shown), shown_own=len(shown - others), own_ticks=sum(d not in others for d in seen if d),
                    skipped_own=len(every - others - shown), last_key=max(anm.frame_times(bank, ("id", aid))))
                if blank or not shown:
                    bad(f"{view} motion {aid}: nothing drawn on {blank} of {len(seen)} ticks")
                elif not shown - others:
                    bad(f"{view} motion {aid}: the event shows only stand / walk / idle / hurt drawings")
        if not bank:
            bad(f"no bank anm{sprite:05d}")
        elif attack in events and not res["poses"]:
            bad("the event plays no pose but 100 on the attacker")
        out.append(res)
        log(f"{'ok  ' if not res['problems'] else 'LOOK'} {p.name} id {cid} sprite {sprite}: event {attack}, donor {donor}, "
            + "poses " + (", ".join(f"{q} at ticks {a}-{b} (its {c}-{d})" for a, b, q, c, d in res["poses"]) or "none") + "; "
            + ", ".join(f"{m}: {v['shown_own']} of its {v['own']} own pictures shown, on {v['own_ticks']} of {v['ticks']} ticks"
                        + (f", {v['blank']} blank" if v["blank"] else "") for m, v in res["pictures"].items())
            + ("" if not res["problems"] else " | " + "; ".join(res["problems"])))
    fs_reset = getattr(fs, "reset", None)
    if fs_reset:
        fs_reset()
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("packs", nargs="+", type=Path)
    ap.add_argument("--game", type=Path, default=CLEAN)
    ap.add_argument("--exe", type=Path, help="run this exe as it is (an installed one) instead of the clean one with the hook")
    ap.add_argument("--json", type=Path)
    a = ap.parse_args(argv)
    res = check(a.packs, a.game, a.exe.read_bytes() if a.exe else None)
    if a.json:
        a.json.write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n")
    bad = [r for r in res if r["problems"]]
    print(f"{len(res)} monster row(s), {len(bad)} to look at")
    return 1 if bad or not res else 0


if __name__ == "__main__":
    raise SystemExit(main())
