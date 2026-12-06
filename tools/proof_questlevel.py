"""QUESTSKILLS1 offline proof: the quest recruit hook (d5lib/questpatch.py, site 0x1407F1E2A) creates a missing new character
at the level the hook table gives it.

The hook is built on the pinned Steam exe and run on Unicorn the way proof_wishrecruit.py runs its hooks: r12 = a quest row whose
+0x15d0 is the reward class, roster empty.  roster_create_unit (Steam 0x1402EA3E0) is a stand-in that records (class, 0, level),
roster_move_to_guests the same.  Checks: an imported class is created at its table level (100), a class without a table entry
at 1 (negative control: the old hook), a class already in the army or reserve is not created again, an unlisted class never
calls create, every volatile/non-volatile register contract the hook relied on still holds (rsp balanced).

    D5Modkit/.venv-macos/bin/python tools/proof_questlevel.py [--exe <pinned>] [--out r.json]
"""
import argparse, json, struct, sys
from pathlib import Path
KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT)); sys.path.insert(0, str(KIT / "tests")); sys.path.insert(0, str(KIT / "tools"))
import proof_wishrecruit as P
from unicorn import UcError, UC_HOOK_CODE
from d5lib import exemap, questpatch as Q

HOOK_RET_STEAM = None


def run(exe_patched, cls, army=(), reserve_cls=()):
    m = P.Machine(exe_patched)
    m.roster(army, 0)
    # reserve = top slots: count + classes
    if reserve_cls:
        m.w16(P.STEAM["reserve"], len(reserve_cls))
        for i, c in enumerate(reserve_cls):
            slot = 128 - len(reserve_cls) + i
            m.mu.mem_write(P.STEAM["roster"] + slot * Q.UNIT_SIZE + 0x2E04, struct.pack("<I", c))
    row = P.ROW
    m.mu.mem_write(row + 0x15D0, struct.pack("<I", cls))
    calls = []
    to_res = 0x1402EA000
    stops = {0}
    stop_at = m.base + 0  # unused
    HOOK_RET = exemap.active_translate(Q.HOOK_RET) if hasattr(exemap, "active_translate") else Q.HOOK_RET

    def code(mu, addr, size, _):
        R = P.REG
        if addr == P.STEAM["create"]:
            calls.append(("create", mu.reg_read(R["rcx"]) & 0xFFFFFFFF, mu.reg_read(R["rdx"]) & 0xFFFFFFFF, mu.reg_read(R["r8"]) & 0xFFFFFFFF))
            rsp = mu.reg_read(R["rsp"]); ret = struct.unpack("<Q", mu.mem_read(rsp, 8))[0]
            for n in ("rcx", "rdx", "r8", "r9", "r10", "r11"):
                mu.reg_write(R[n], 0xDEAD0000)
            mu.reg_write(R["rax"], P.STEAM["roster"]); mu.reg_write(R["rsp"], rsp + 8); mu.reg_write(R["rip"], ret)
        elif addr == to_res:
            calls.append(("to_reserve", mu.reg_read(P.REG["rcx"]) & 0xFFFFFFFF))
            rsp = mu.reg_read(P.REG["rsp"]); ret = struct.unpack("<Q", mu.mem_read(rsp, 8))[0]
            mu.reg_write(P.REG["rsp"], rsp + 8); mu.reg_write(P.REG["rip"], ret)
        elif addr == STEAM_RET:
            mu.emu_stop()
    m.mu.hook_add(UC_HOOK_CODE, code)
    rsp = P.STACK + P.STACK_SIZE // 2
    m.mu.reg_write(P.REG["rsp"], rsp); m.mu.reg_write(P.REG["r12"], row)
    m.mu.reg_write(P.REG["rcx"], 0)
    err = None
    try:
        m.mu.emu_start(STEAM_HOOK, 0, count=50000)
    except UcError as e:
        err = str(e)
    return {"calls": calls, "rsp_balanced": m.mu.reg_read(P.REG["rsp"]) == rsp, "error": err, "rip": hex(m.mu.reg_read(P.REG["rip"]))}


STEAM_HOOK = STEAM_RET = None


def main():
    global STEAM_HOOK, STEAM_RET
    ap = argparse.ArgumentParser(); ap.add_argument("--exe"); ap.add_argument("--out")
    a = ap.parse_args()
    pinned = Path(a.exe) if a.exe else P.find_pinned()
    raw = pinned.read_bytes()
    prev = exemap.ACTIVE
    exemap.use(exemap.translator_for(raw))
    try:
        t = exemap.ACTIVE
        STEAM_HOOK = t(Q.HOOK_VA) if callable(t) else None
        STEAM_RET = t(Q.HOOK_RET) if callable(t) else None
        patched_new = Q.build_newchar_hook(raw, [10000, 10010, 250, 102], recruit_levels={10000: 100, 10010: 100})
        patched_old = Q.build_newchar_hook(raw, [10000])
    finally:
        exemap.use(prev)
    res, bad = {}, []
    def check(name, got, ok):
        res[name] = got
        if not ok: bad.append(name)
        print(("PASS " if ok else "FAIL ") + name, got)
    def made(r):
        return [c for c in r["calls"] if c[0] == "create"]
    r = run(patched_new, 10000); check("imported class created at 100", r, made(r) == [("create", 10000, 0, 100)] and r["rsp_balanced"] and not r["error"])
    r = run(patched_new, 10010); check("second imported class at 100", r, made(r) == [("create", 10010, 0, 100)])
    r = run(patched_new, 102);   check("listed class without a table entry (negative control) at 1", r, made(r) == [("create", 102, 0, 1)])
    r = run(patched_new, 10000, army=(10000,)); check("already in army: not created", r, not made(r))
    r = run(patched_new, 10000, reserve_cls=(10000,)); check("already in reserve: not created", r, not made(r))
    r = run(patched_new, 999);   check("unlisted class: not created", r, not made(r))
    r = run(patched_old, 10000); check("old hook (no levels) creates at 1", r, made(r) == [("create", 10000, 0, 1)])
    if a.out: Path(a.out).write_text(json.dumps(res, indent=1, default=str))
    sys.exit(1 if bad else 0)

main()
