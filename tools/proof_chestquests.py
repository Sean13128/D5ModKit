"""CHESTQUEST2B offline proof: the chest-quest hooks (d5lib/chestquests.py, section .d5cq) run as code on the pinned exe.

The patched exe is built by the module (chestquests.build_patch on the pinned Steam exe, exemap's shipped map), then
the game's OWN chest handlers run on Unicorn x86-64 from their entry points:

  * base_loot            0x1406A7340  (opened in the field/base)
  * FUN_140533B50        0x140533B50  (a chest destroyed in battle by a player-side unit)

Every call these functions make to other game code is a stand-in recorded by name (game_rng_draw, base_loot_hl_amount,
base_loot_item_roll, the pick-up messages, ...); the handlers' own branches (the rng(100) > 80 HL rule, the class tests)
are the game's code.  For each handler, each chest kind (normal 5000, silver 5001, gold 5002), and each reward path
(item, and for a normal chest HL: roll 81..99) the proof checks that

  * the reward path taken is the same on the pinned and patched exe (the hook changes nothing the game decides),
  * exactly one pool flag is set in the game flag bitmap 0x144FCCB0E (a bit of byte f >> 3), the one the stand-in
    pool draw picked, and no other bit changed; with a kind that has no pool, or a class 5003..5009, none,
  * the pool draw is game_rng_draw(pool size) and happens AFTER the rng(100) draw (the HL/item decision is not
    disturbed),
  * the registers the game relies on after the site (non-volatile ones, the displaced load) match the pinned run and
    RSP is balanced.

    D5Modkit/.venv-macos/bin/python tools/proof_chestquests.py [--exe <pinned>] [--out r.json]
Exit 0 = every check passed.
"""
import argparse
import json
import struct
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "tools"))
sys.path.insert(0, str(KIT / "tests"))

try:
    import unicorn_darwin_shim                                    # noqa: F401,E402
except ImportError:                                               # pragma: no cover
    pass
from unicorn import UC_HOOK_CODE, UcError                         # noqa: E402

import proof_wishrecruit as PW                                    # noqa: E402  (Machine, find_pinned, registers)
from d5lib import chestquests as C, exemap                        # noqa: E402

STEAM_FLAGS = 0x144FCCB0E
STEAM_RNG = 0x140136660
POOLS = {"0": [12000, 12001, 12002], "1": [12010, 12011], "2": [12020]}
CALLEES = {   # Steam addresses of the game functions the handlers call (stand-ins record them by name)
    0x140136660: "game_rng_draw", 0x14010EAF0: "memset", 0x1401B3480: "base_loot_hl_amount",
    0x1401C6C70: "pickup_message_money", 0x1401B3020: "base_loot_item_roll", 0x140533720: "pickup_money_battle",
    0x14015B910: "events_env_team_of", 0x140157330: "cmdmenu_preds", 0x140533760: "pickup_message_item_battle",
    0x14008C170: "data_item_reresolve", 0x1401C6E70: "pickup_message_item",
}
OBJ_A, OBJ_B = PW.OBJ, PW.OBJ + 0x40000          # chest objects; their unit records sit at +0x10000
BATTLER = PW.OBJ + 0x80000
SENT = PW.SENTINEL


def _callee_table(exe):
    """every call target of the two handlers: unknown ones become anonymous stand-ins (return 0)"""
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    md.detail = True
    from d5lib.exemap import Exe
    x = Exe(exe)
    names = dict(CALLEES)
    for start, size in ((0x1406A7340, 374), (0x140533B50, 866)):
        for i in md.disasm(x.read(start - x.base, size), start):
            if i.mnemonic == "call" and i.operands and i.operands[0].type == capstone.x86.X86_OP_IMM:
                names.setdefault(i.operands[0].imm, f"fn_{i.operands[0].imm:x}")
    return names


def run_handler(exe, names, which, cls, roll, pool_pick=0, null_record=False):
    """run base_loot (which='field') or FUN_140533B50 ('battle') for a chest of class `cls`; `roll` = what rng(100)
    returns (81..99 pays HL for a normal chest), `pool_pick` = what a pool draw returns"""
    m = PW.Machine(exe)
    mu = m.mu
    obj = OBJ_A if which == "field" else OBJ_B
    rec = obj + 0x10000
    if null_record:
        mu.mem_write(obj + 0x240, struct.pack("<Q", 0))
        mu.mem_write(obj + 0x258, struct.pack("<I", cls))
    else:
        mu.mem_write(obj + 0x240, struct.pack("<Q", rec))
        mu.mem_write(rec + 0x2E04, struct.pack("<I", cls))
        mu.mem_write(rec + 0x3030, struct.pack("<i", -1))               # no skill list: the 0x446 / 0x17c1 searches skip
    # the attacker (battle only): param_1 with a record that has no skill list
    mu.mem_write(BATTLER + 0x240, struct.pack("<Q", BATTLER + 0x10000))
    mu.mem_write(BATTLER + 0x10000 + 0x3030, struct.pack("<i", -1))
    mu.mem_write(obj + 0x2F0, struct.pack("<h", -1))                    # not yet opened
    calls, state = [], {"team": 0}
    stop_rsp = PW.STACK + PW.STACK_SIZE // 2 - 8
    mu.mem_write(stop_rsp, struct.pack("<Q", SENT))
    rng_draws = []

    def code(uc, addr, size, _):
        if addr in names:
            nm = names[addr]
            rsp = uc.reg_read(PW.REG["rsp"])
            ret = struct.unpack("<Q", uc.mem_read(rsp, 8))[0]
            rcx = uc.reg_read(PW.REG["rcx"]) & 0xFFFFFFFF
            r9 = uc.reg_read(PW.REG["r9"]) & 0xFFFFFFFF
            val = 0
            if nm == "game_rng_draw":
                val = roll if rcx == 100 and not rng_draws else pool_pick
                rng_draws.append(rcx)
            elif nm == "events_env_team_of":
                state["team"] += 1
                val = 1 if state["team"] == 2 else 0                   # the opener is a player unit, the chest is team 1
            elif nm == "base_loot_hl_amount":
                val = 777
            calls.append((nm, r9 if nm == 'base_loot_item_roll' else rcx))
            for n in ("rcx", "rdx", "r8", "r9", "r10", "r11"):
                uc.reg_write(PW.REG[n], 0xDEAD0000 + len(n))
            uc.reg_write(PW.REG["rax"], val)
            uc.reg_write(PW.REG["rsp"], rsp + 8)
            uc.reg_write(PW.REG["rip"], ret)

    mu.hook_add(UC_HOOK_CODE, code)
    nonvol = {n: 0x3333333300000000 + i for i, n in enumerate(PW.NONVOL) if n != "rbp"}
    for n, v in nonvol.items():
        mu.reg_write(PW.REG[n], v)
    mu.reg_write(PW.REG["rsp"], stop_rsp)
    if which == "field":
        mu.reg_write(PW.REG["rcx"], obj)
        mu.reg_write(PW.REG["rdx"], 12)
        entry = 0x1406A7340
    else:
        mu.reg_write(PW.REG["rcx"], BATTLER)
        mu.reg_write(PW.REG["rdx"], obj)
        mu.reg_write(PW.REG["r8"], 12)
        entry = 0x140533B50
    before = bytes(mu.mem_read(STEAM_FLAGS, 2500))
    err = None
    try:
        mu.emu_start(entry, SENT, count=400000)
    except UcError as e:
        err = str(e)
    after = bytes(mu.mem_read(STEAM_FLAGS, 2500))
    changed = [i * 8 + b for i in range(len(before)) for b in range(8)
               if (before[i] ^ after[i]) >> b & 1]
    r = m.regs()
    return {"which": which, "class": cls, "roll": roll, "error": err, "rip": hex(mu.reg_read(PW.REG["rip"])),
            "paid": "HL" if any(c[0] == "base_loot_hl_amount" for c in calls) else
                    "item" if any(c[0] == "base_loot_item_roll" for c in calls) else "nothing",
            "kind_passed": next((c[1] for c in calls if c[0] == "base_loot_item_roll"), None),
            "rng_draws": rng_draws, "flags_changed": changed, "calls": [c[0] for c in calls if c[0] != "game_rng_draw"], "pool_draws": rng_draws[1:],
            "rsp_balanced": r["rsp"] == stop_rsp + 8, "nonvolatile_kept": all(r[n] == v for n, v in nonvol.items())}


def prove(pinned):
    prev = exemap.ACTIVE
    exemap.use(exemap.translator_for(pinned))
    try:
        patched = C.build_patch(pinned, C.merge({}, POOLS))
        empty = C.build_patch(pinned, C.merge({}, {"2": [12020]}))      # a build with only a gold pool
    finally:
        exemap.use(prev)
    names = _callee_table(pinned)
    checks = []

    def check(name, ok, got):
        checks.append({"check": name, "ok": bool(ok), "got": got})

    check("section .d5cq present in the patched exe and absent in the pinned one",
          C.is_hooked(patched) and not C.is_hooked(pinned), None)
    flagged = {0: [12000, 12001, 12002], 1: [12010, 12011], 2: [12020]}
    for which in ("field", "battle"):
        for cls, kind in ((5000, 0), (5001, 1), (5002, 2)):
            pool = flagged[kind]
            rolls = [10, 50, 80] + ([81, 90, 99] if kind == 0 else [])    # silver/gold never pay HL (the game's rule)
            for roll in rolls:
                for pick in range(len(pool)):
                    ctl = run_handler(pinned, names, which, cls, roll, pick)
                    got = run_handler(patched, names, which, cls, roll, pick)
                    ok = (not got["error"] and not ctl["error"]
                          and got["paid"] == ctl["paid"] and got["calls"] == ctl["calls"] and got["kind_passed"] == ctl["kind_passed"] == (kind if got["paid"] == "item" else None)
                          and got["flags_changed"] == [pool[pick]] and ctl["flags_changed"] == []
                          and got["rng_draws"] == [100, len(pool)] and ctl["rng_draws"] == [100]
                          and got["rsp_balanced"] and got["nonvolatile_kept"]
                          and got["paid"] == ("HL" if roll > 80 and kind == 0 else "item"))
                    if not ok or (roll in (10, 90) and pick == 0):
                        check(f"{which}: {C.KIND_NAMES[kind]} chest {cls}, rng(100)={roll} -> pays {got['paid']}, sets "
                              f"flag {pool[pick]} (pool draw {pick} of {len(pool)}), nothing else; control sets none",
                              ok, {"patched": got, "pinned": ctl})
                    elif roll in (10, 90) and pick == 0:
                        pass
                    if not ok:
                        break
    # exhaustive sweep result as one check: every (handler, kind, roll, pick) above passed
    sweep_bad = [c for c in checks if not c["ok"]]
    check("sweep: every handler x kind x roll (HL and item) x pool pick sets exactly the drawn flag and changes no "
          "reward decision", not sweep_bad, [c["check"] for c in sweep_bad][:3])
    # a kind without a pool and classes outside the Treasure rows set nothing
    for which in ("field", "battle"):
        g = run_handler(empty, names, which, 5000, 10, 0)
        check(f"{which}: normal chest, only a gold pool is configured -> no flag set, same reward",
              g["flags_changed"] == [] and g["paid"] == "item" and g["rng_draws"] == [100] and g["rsp_balanced"], g)
        for cls in (5003, 5009, 4999):
            g = run_handler(patched, names, which, cls, 10, 0)
            ctl = run_handler(pinned, names, which, cls, 10, 0)
            check(f"{which}: class {cls} (not Treasure 5000..5002) -> no flag set, same behaviour as the pinned exe",
                  g["flags_changed"] == [] and g["rng_draws"] == ctl["rng_draws"] and g["calls"] == ctl["calls"], g)
        if which == "field":      # the battle handler's own guard reads the record unconditionally
            g = run_handler(patched, names, which, 5002, 10, 0, null_record=True)
            check("field: gold chest whose unit record pointer is null (class from obj+0x258) -> flag set",
                  g["flags_changed"] == [12020], g)
    return {"exe_bytes": len(pinned), "patched_bytes": len(patched), "checks": checks,
            "pass": all(c["ok"] for c in checks)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    path = Path(a.exe) if a.exe else PW.find_pinned()
    if not path or not path.is_file():
        print("no pinned exe (EXE__disgaea5.exe.full) found; pass --exe", file=sys.stderr)
        return 2
    receipt = prove(path.read_bytes())
    receipt["exe"] = str(path)
    if a.out:
        Path(a.out).write_text(json.dumps(receipt, indent=1, default=str))
    for c in receipt["checks"]:
        print(("PASS " if c["ok"] else "FAIL ") + c["check"])
    print("OVERALL", "PASS" if receipt["pass"] else "FAIL")
    return 0 if receipt["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
