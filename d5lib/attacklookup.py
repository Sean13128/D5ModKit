"""A mod monster numbered 2000 or less plays its own normal attack (exe section .d5at).

The game starts a monster body's normal attack and counter as a script event (start_basic_attack, Steam 0x140544580):
12010000 + the sprite number of its char.dat row.  A character id up to 2000 is looked up another way: 12010000 +
id // 10 * 10 -- unless the id is one of the DLC guests in the table at Steam 0x140A0D968 (GUEST_IDS), which use the
sprite again.  With no such event the game plays the default 11000000 (pose 200, 18 ticks) and never the monster's own
attack 2071.  The effects-skipped event is the same number + 100000; an attack cut short restarts the running event's
own number + 200000 (script_frame_driver, Steam 0x14018F880), so neither needs a rule of its own.

That works for the game's own low-numbered monsters (id = sprite = a multiple of 10).  An imported unique has a low id
of its own and its art at a high sprite number: the 37 Disgaea RPG monsters 731-783 carry the events 12010000 + sprite,
the game asked for 12010730, 12010740 ... instead, and up to seven characters share one of those numbers.

Both places (attack, counter) ask `call listed(id)` last: nonzero = take the sprite.  The two calls are pointed at a
stub that answers yes for the ids in a table made at install and otherwise jumps on to the game's function, so nothing
changes for any other character.  The outfit identity check just before (.d5id, `cmp id, 0x8fc`) keeps its bytes.  The
sites are found by the code around the call.

The table (`ids`) needs nothing from a pack: a row a mod ADDED, monster body, id up to 2000, whose sprite number has an
attack event in the finished script.dat.  A row whose sprite has none keeps the game's lookup (Shark King, 931, plays the
clean game's 12010930).  Saves are not involved: a unit stores its character id, which stays what it was.
"""
import re
import struct

from . import exepatch
from .gamefs import EXE_FILE
from .modsys import register_finalizer
from .savegame import GUEST_FLAGS

SECTION = b".d5at"
CHAR = "Database/Database_0.dat/char.dat"
EVENT = 12010000
LOW = 2000                                  # the highest id the game looks up by id
DEFAULT_EVENT = 11000000                    # what plays when the event does not exist
GUEST_IDS = frozenset(GUEST_FLAGS)          # ids below 1000 of the table at 0x140A0D968

# "cmp id, 2000; jg by_sprite; movzx ecx, id; call listed; test al, al; je by_id; by_sprite: movsx rax, word [unit +
# 0x2e0a]; imul rcx, rax, 0x38c" -- id in r10d, unit in r9 (attack) / id in r9d, unit in r10 (counter)
_SITE_RE = re.compile(b"\x41\x81(?:\xfa\xd0\x07\x00\x00\x7f\x0d\x41\x0f\xb7\xca|\xf9\xd0\x07\x00\x00\x7f\x0d\x41\x0f\xb7\xc9)"
                      b"(\xe8....)\x84\xc0\x74\x26\x49\x0f\xbf[\x81\x82]\x0a\x2e\x00\x00\x48\x69\xc8\x8c\x03\x00\x00", re.S)
_STUB_RE = re.compile(b"\x0f\xb7\xc1\x48\x8d\x15(....)\x41\xb8(....)", re.S)       # the start of _shared, assembled


def event(char_id, sprite, own=()):
    """the event the game starts for this character's normal attack; own = the ids of the exe's table (`table`)"""
    char_id, sprite = int(char_id), int(sprite)
    if char_id > LOW or char_id in GUEST_IDS or char_id in own:
        return EVENT + sprite
    return EVENT + char_id // 10 * 10


def ids(rows, clean_ids, events):
    """the ids to look up by sprite.  rows = the finished char.dat rows, clean_ids = the ids the game itself has,
    events = the event numbers of the finished script.dat"""
    return sorted({int(r["id"]) for r in rows
                   if 0 < int(r["id"]) <= LOW and int(r["body_type"]) == 1 and int(r["id"]) not in clean_ids
                   and int(r["id"]) not in GUEST_IDS and EVENT + int(r["sprite_id"]) in events})


def sites(exe):
    """[(address of the call, its 5 bytes, where it goes)] for the attack and the counter, in this exe's own addresses"""
    import pefile
    pe = pefile.PE(data=exe, fast_load=True)
    out = []
    for sec in pe.sections:
        if sec.Name.startswith(exepatch.KIT_SECTION_PREFIX) or not sec.Characteristics & 0x20000000:      # game code only
            continue
        raw = exe[sec.PointerToRawData:sec.PointerToRawData + sec.SizeOfRawData]
        for m in _SITE_RE.finditer(raw):
            va = exepatch.IMAGE_BASE + sec.VirtualAddress + m.start(1)
            out.append((va, m.group(1), va + 5 + struct.unpack("<i", m.group(1)[1:])[0]))
    return out


def _shared(char_ids):
    """listed(cx = id) -> al: 1 for our ids.  Uses only what the game's function uses (rax, rdx, r8) and no stack: the
    callers keep the unit in r9 / r10 across the call."""
    return "\n".join(["at_listed:", "movzx eax, cx", "lea rdx, [rip + at_ids]", f"mov r8d, {len(char_ids)}",
                      "at_loop:", "cmp eax, dword ptr [rdx]", "je at_yes", "add rdx, 4", "dec r8d", "jne at_loop",
                      "jmp {target}",
                      "at_yes:", "mov al, 1", "ret", ".align 4", "at_ids:", ".long " + ", ".join(map(str, char_ids))])


def patch(exe: bytes, char_ids, log=print) -> bytes:
    """exe with the lookup for these character ids (unchanged when there are none)"""
    char_ids = sorted({int(x) for x in char_ids})
    if not char_ids:
        return exe
    found = sites(exe)
    if len(found) != 2 or len({t for _, _, t in found}) != 1:
        raise ValueError(f"unexpected exe version: {len(found)} normal-attack lookups found, not 2; monsters "
                         f"{', '.join(map(str, char_ids))} keep the default normal attack")
    from . import exemap
    # a target in decimal is an address of this exe (no translation), as in d5lib.skillgate
    hooks = [(exemap.Native(va), orig, "jmp {shared}", 0xE8) for va, orig, _ in found]
    exe = exepatch.add_hook_section(exe, SECTION, hooks, _shared(char_ids).replace("{target}", str(found[0][2])),
                                    digest=char_ids)
    log(f"  normal attacks: {len(char_ids)} monster(s) numbered {LOW} or less play the attack of their own sprite")
    return exe


def table(exe):
    """the ids an exe looks up by sprite, read back from the code both calls reach ([] = not patched)"""
    import pefile
    pe = pefile.PE(data=exe, fast_load=True)
    out = []
    for _, _, target in sites(exe):
        code = pe.get_data(target - exepatch.IMAGE_BASE, 5)
        if code[:1] == b"\xe9":                      # the hook's jump on to the shared stub, long or short form
            target += 5 + struct.unpack("<i", code[1:])[0]
        elif code[:1] == b"\xeb":
            target += 2 + struct.unpack("<b", code[1:2])[0]
        head = pe.get_data(target - exepatch.IMAGE_BASE, 16)
        m = _STUB_RE.match(head)
        if not m:
            return []
        at, n = target + 10 + struct.unpack("<i", m.group(1))[0], struct.unpack("<I", m.group(2))[0]
        out.append(list(struct.unpack(f"<{n}I", pe.get_data(at - exepatch.IMAGE_BASE, 4 * n))))
    return out[0] if len(out) == 2 and out[0] == out[1] else []


def lost(rows, exe, events):
    """[(id, sprite, event the game starts)] of the monster rows whose own attack this exe would never start"""
    own = table(exe)
    want = [(int(r["id"]), int(r["sprite_id"])) for r in rows if int(r["body_type"]) == 1]
    return [(i, s, event(i, s, own)) for i, s in want if event(i, s, own) != EVENT + s or EVENT + s not in events]


def _finalize(ctx):
    from . import database, script, skills
    clean = {int(r["id"]) for r in database.load_table("char.dat", ctx.fs.read(CHAR)).rows}
    low = [r for r in database.load_table("char.dat", ctx.get(CHAR)).rows
           if int(r["id"]) <= LOW and int(r["id"]) not in clean and int(r["body_type"]) == 1]
    if not low:
        return
    events = {e.id for e in ctx.parsed(skills.SCRIPT, script.ScriptFile.from_bytes).events}
    own = ids(low, clean, events)
    if own:
        ctx.put(EXE_FILE, patch(ctx.get(EXE_FILE), own, log=ctx.log))


register_finalizer(_finalize)
