"""Chest quests: opening a treasure chest sets one save flag from a pool (exe section .d5cq).

CHESTQUEST2B, Option B of CHESTQUEST1.  A quest made on the Quests page with "Needs the flag" (req_flag1) set to one of
the pool flags is hidden from the Quest Shop until a chest has set that flag; once it has, the quest appears, and
accepting/completing it grants its reward as usual (a character joins, a class unlocks, an item, ...).  That is the
"random unlock from a chest" of Tec's Discord request (2026-12-14), made of existing parts: the flag gate is the game's
own (Quest Shop board builder FUN_1407ec450 tests req_flag1..4 against the flag bitmap), only the flag setting is new.

A mod lists its pools in patches/chests/chest_quests.json:

    {"pools": {"0": [12000, 12001], "1": [12002], "2": [12003, 12004]}}

kind 0 = normal chest (char.dat 5000), 1 = silver (5001), 2 = gold (5002); a kind with no entry does nothing.  Every
time a chest of that kind is opened the hook draws one flag of its pool at random (game_rng_draw(n)) and sets it.  An
already-set flag stays set (so a pool of N flags is exhausted by about N log N chests, and a quest stays available
once earned).  Flags must lie in 12000..12999, the range reserved for this feature (DLCKITFLAG1: no game data, exe code,
save, Overlord file or Kit module uses it; DECISIONS.md 2026-12-15 "Kit save-flag leases").

WHERE it hooks (a change from CHESTQUEST1's "hook base_loot_item_roll"): the roll is NOT reached on every opening.  The
two chest-opening handlers draw rng(100) first and give HL instead of an item when the draw is > 80 (a normal chest,
~19%; silver and gold always give an item):
  * base_loot 0x1406A7340 (opened in the field/base; caller base_s0_update 0x1406A9D10), and
  * FUN_140533B50 (a chest destroyed in battle by a player-side unit; caller damage_after_hit_evaluate),
both continue `call game_rng_draw(100)` / `mov rbx|rsi, [obj+0x240]`.  The hook sits right after that rng call in each
(0x1406A7388 and 0x140533C0D), where the chest object is in rsi / rdi, so a chest that pays HL counts the same as one
that pays an item: every opening of class 5000, 5001 or 5002 draws from its kind's pool.  (Item World's post-clear
chest and the field chests reach one of these two handlers; kind 5 bonus-item and evility rolls that call
base_loot_item_roll directly are not chest openings and do not.)

The class is read the way the game reads it: [obj+0x240] -> unit class record +0x2e04, or [obj+0x258] when the record
pointer is null.  Classes 5003..5009 (the rest of the object range) are left alone.

* The flag bitmap is the game's own (0x144FCCB0E on the Steam build, the Kit's known-build name 0x144FFA9AE: exemap
  translates it); bit n is bit (n & 7) of byte n >> 3, the same read-modify-write the game's script commands use
  (script_cmd_global_flag_set_*).  The draw calls game_rng_draw 0x140136660 (Steam build), written in decimal because
  Python-side hex addresses are translated from the known build.
* Registers: both sites sit immediately after a call returned, so xmm0..5 are dead by the Windows x64 ABI; rax (the
  rng result the game uses next), rcx, rdx, r8..r11 are saved and restored; the displaced `mov reg, [obj+0x240]` runs
  after the restore.
* Hook sites are Steam-build addresses (native hooks: exact original bytes, another exe build is refused).  Overlord's
  source names neither site (grep of overlord-source for 0x1406A7340 / 0x140533B50 / 0x1401B3020: none), so nothing is
  registered in d5lib.overlord_compat.
"""
from . import exepatch
from .modsys import register_finalizer, register_patch_handler

SECTION_NAME = b".d5cq"
FOLDER = "chests"
DATA_FILE = "chest_quests.json"

FLAG_MIN, FLAG_MAX = 12000, 12999          # DECISIONS.md 2026-12-15 Kit save-flag leases
KINDS = (0, 1, 2)
KIND_NAMES = {0: "normal", 1: "silver", 2: "gold"}
CLASS_BASE = 5000                          # char.dat Treasure rows 5000, 5001, 5002 = kinds 0, 1, 2
MAX_FLAGS = FLAG_MAX - FLAG_MIN + 1

# Steam build (sha1 9460a641...): the chest handlers, right after their `call game_rng_draw(100)`
FIELD_SITE = 0x1406A7388                   # base_loot: mov rbx, [rsi+0x240]   (rsi = chest object, eax = the draw)
FIELD_ORIG = bytes.fromhex("488b9e40020000")
FIELD_RET = 0x1406A738F
BATTLE_SITE = 0x140533C0D                  # FUN_140533B50: mov rsi, [rdi+0x240]   (rdi = chest object)
BATTLE_ORIG = bytes.fromhex("488bb740020000")
BATTLE_RET = 0x140533C14
RNG_DRAW = 0x140136660                     # game_rng_draw(n) -> 0..n-1 (Steam build; written in decimal below)
FLAGS_VA = 0x144FFA9AE                     # known-build name of the flag bitmap (Steam 0x144FCCB0E)


# ------------------------------------------------------------------------------------------ the table
def _int(v, what):
    if isinstance(v, bool) or not isinstance(v, int):
        try:
            v = int(str(v), 10)
        except ValueError:
            raise ValueError(f"chest quests: {what} {v!r} is not a whole number") from None
    return v


def _kind(k):
    names = {n: i for i, n in KIND_NAMES.items()}
    if isinstance(k, str) and k.strip().lower() in names:
        return names[k.strip().lower()]
    k = _int(k, "chest kind")
    if k not in KINDS:
        raise ValueError(f"chest quests: chest kind {k} is not 0 (normal), 1 (silver) or 2 (gold)")
    return k


def normalise(pools):
    """{kind: [flag, ...]} from a mod's "pools" (kind keys 0/1/2 or normal/silver/gold) -> {kind: sorted flags}.
    Raises ValueError for a flag outside 12000..12999, a flag twice in one pool, or an unknown kind."""
    out = {}
    for k, v in (pools or {}).items():
        kind = _kind(k)
        if not isinstance(v, list):
            raise ValueError(f"chest quests: the {KIND_NAMES[kind]} pool must be a list of flag ids")
        flags = [_int(f, "flag") for f in v]
        for f in flags:
            if not FLAG_MIN <= f <= FLAG_MAX:
                raise ValueError(f"chest quests: flag {f} is outside {FLAG_MIN}..{FLAG_MAX} (the range kept for "
                                 f"chest-quest flags; DECISIONS.md 2026-12-15)")
        if len(set(flags)) != len(flags):
            raise ValueError(f"chest quests: the {KIND_NAMES[kind]} pool lists a flag twice")
        if kind in out:
            raise ValueError(f"chest quests: the {KIND_NAMES[kind]} pool is given twice")
        if flags:
            out[kind] = sorted(flags)
    return out


def merge(acc, pools, where="a mod"):
    """add one mod's pools to acc ({kind: [flags]}); two mods' pools for a kind are joined (the flags must differ
    from the other kinds' flags too: one flag in two kinds would let a gold chest unlock a normal chest's quest)"""
    new = normalise(pools)
    for kind, flags in new.items():
        for other, have in acc.items():
            if other != kind and set(have) & set(flags):
                clash = sorted(set(have) & set(flags))
                raise ValueError(f"chest quests: {where} puts flag(s) {clash} in the {KIND_NAMES[kind]} pool, "
                                 f"already in the {KIND_NAMES[other]} pool")
        acc[kind] = sorted(set(acc.get(kind, [])) | set(flags))
    return acc


def layout(acc):
    """(table, flags): table = (count, start) per kind 0..2, flags = every flag in kind order"""
    table, flags = [], []
    for kind in KINDS:
        pool = list(acc.get(kind, []))
        table.append((len(pool), len(flags)))
        flags += pool
    return table, flags


# ------------------------------------------------------------------------------------------ the code
def _src(obj, orig_asm, ret, table, flags):
    """one chest-opening hook.  obj = the register holding the chest object (rsi / rdi).  Entered by `jmp` right after
    `call game_rng_draw(100)` returned: eax = that draw (kept), rsp 16-aligned."""
    t = ", ".join(str(v) for c in table for v in c)
    return "\n".join([
        "push rax", "push rcx", "push rdx", "push r8", "push r9", "push r10", "push r11",
        "mov rax, rsp",
        "and rsp, -16",
        "sub rsp, 0x30",
        "mov qword ptr [rsp + 0x28], rax",
        f"mov r10, qword ptr [{obj} + 0x240]",
        "test r10, r10",
        "je cq_alt",
        "mov ecx, dword ptr [r10 + 0x2e04]",
        "jmp cq_have",
        "cq_alt:",
        f"mov ecx, dword ptr [{obj} + 0x258]",
        "cq_have:",
        f"sub ecx, {CLASS_BASE}",
        "cmp ecx, 2",
        "ja cq_done",                                      # not a Treasure row 5000..5002 (unsigned: below 5000 too)
        "lea r10, [rip + cq_kinds]",
        "mov r8d, dword ptr [r10 + rcx*8]",                # pool size
        "test r8d, r8d",
        "je cq_done",
        "mov r9d, dword ptr [r10 + rcx*8 + 4]",            # pool start
        "mov dword ptr [rsp + 0x20], r9d",
        "mov ecx, r8d",
        f"mov rax, {RNG_DRAW}",                            # decimal: already this build's address
        "call rax",                                        # eax = 0..size-1
        "add eax, dword ptr [rsp + 0x20]",
        "lea r10, [rip + cq_flags]",
        "mov ecx, dword ptr [r10 + rax*4]",                # the flag id
        "mov edx, ecx",
        "shr edx, 3",
        "and ecx, 7",
        "mov r8d, 1",
        "shl r8d, cl",
        "mov r10, 0x144FFA9AE",                            # known-build name; exemap translates it
        "or byte ptr [r10 + rdx], r8b",
        "cq_done:",
        "mov rsp, qword ptr [rsp + 0x28]",
        "pop r11", "pop r10", "pop r9", "pop r8", "pop rdx", "pop rcx", "pop rax",
        orig_asm,
        f"jmp {ret}",                                      # decimal: this build's address
        ".align 4",
        "cq_kinds:",
        f".long {t}",
        "cq_flags:",
        ".long " + ", ".join(str(f) for f in flags),
    ])


def _native_hooks(acc):
    table, flags = layout(acc)
    return [(FIELD_SITE, FIELD_ORIG, _src("rsi", "mov rbx, qword ptr [rsi + 0x240]", FIELD_RET, table, flags), 0xE9),
            (BATTLE_SITE, BATTLE_ORIG, _src("rdi", "mov rsi, qword ptr [rdi + 0x240]", BATTLE_RET, table, flags),
             0xE9)]


def build_patch(exe: bytes, acc) -> bytes:
    """the exe with section .d5cq (both chest hooks, each carrying its own copy of the pools); unchanged when no
    kind has a pool"""
    acc = {k: list(v) for k, v in acc.items() if v}
    if not acc:
        return exe
    return exepatch.add_hook_section(exe, SECTION_NAME, [], native_hooks=_native_hooks(acc),
                                     digest={"pools": {str(k): v for k, v in sorted(acc.items())}})


def is_hooked(exe: bytes) -> bool:
    return exepatch.has_feature(exe, SECTION_NAME)


# ------------------------------------------------------------------------------------------ install
def load(mod):
    return mod.load_patch(FOLDER, DATA_FILE) or {"pools": {}}


def save(mod, d):
    mod.save_patch(FOLDER, DATA_FILE, d)


def _handler(ctx, mod, patch_dir):
    pools = load(mod).get("pools") or {}
    if pools:
        acc = getattr(ctx, "_chest_quests", {})
        merge(acc, pools, f"mod {getattr(mod, 'name', '?')}")
        ctx._chest_quests = acc
        ctx.log("  chest quests: " + ", ".join(f"{KIND_NAMES[k]} x{len(v)}" for k, v in sorted(normalise(pools).items())))


def quests_without_pool_flag(acc, quest_rows):
    """flags in a pool that no quest row lists as req_flag1..4: a chest would set them for nothing (a warning)"""
    used = set()
    for r in quest_rows:
        for i in range(1, 5):
            used.add(r.get(f"req_flag{i}"))
    return sorted({f for v in acc.values() for f in v} - used)


def _finalize(ctx):
    from .gamefs import EXE_FILE
    acc = getattr(ctx, "_chest_quests", {})
    if not acc:
        return
    ctx.put(EXE_FILE, build_patch(ctx.get(EXE_FILE), acc))
    ctx.log("  chest quests: hooks at the field and battle chest openings; " +
            ", ".join(f"{KIND_NAMES[k]} pool {v[0]}..{v[-1]}" for k, v in sorted(acc.items())))


register_patch_handler(FOLDER, _handler, order=50)
register_finalizer(_finalize)
