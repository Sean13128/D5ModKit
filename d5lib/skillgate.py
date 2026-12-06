"""OUTFITSKILL1: skills an outfit owns are usable only while that outfit is worn (exe section .d5sg).

An outfit with its own learned skills (outfits.json `own_fields` group "skills") has its own char.dat learnset.  The
game grants a unit the learnset of the class row it CURRENTLY wears (skills::refresh, Steam 0x1401D4F30, step 2: kind
1 entries, never removed again), so a unit that once wore the outfit keeps those skills in every outfit.  The skill
list entry holds the skill's level and EXP (unit +0xCC0 + 16 i: +0 EXP, +4 id, +8 kind, +9 level; count +0x2CC0), so
the entry must stay: this patch HIDES it instead, the way the game already hides its own story-form skills (skill_slots
lets ids 0x2926, 0x294B.., 0x2A27.. through only for class 0x30C, 0x23A, 0x316 ...).

Two call sites, both a 5-byte `call` redirected to a stub that answers "hidden" first and otherwise jumps on to the
function it replaced (so every other rule of the game still applies):

  skill_slots   cmdmenu_env_stat_row_skill_slots (Steam 0x1401D68A0): the battle command menu's Skill list, the
                quick commands and the command controller all list a unit's usable skills through it.  Its last test
                is `call 0x1401CB080(unit, magic row)` (nonzero = leave the skill out): the stub returns 1 for a
                hidden skill.
  list_skills   (Steam 0x1402D0820): the AI's skill list.  It asks `call 0x140155280(actor, magic row, cost)`
                (can_use_skill, 0 = no) before it adds a skill: the stub returns 0 for a hidden skill (the actor's
                unit record is actor +0x240).

Hidden = the pair (unit class id at +0x2E04, skill id) is in the table built at install (`hidden_pairs`): a skill
some outfit of the character owns, that the class worn does not learn.  The entry itself is never written, so its
level and EXP come back exactly when the outfit is worn again.  The Skills screen of the status menu still lists it
(with its level); its show/hide toggle (entry +14, 0x1402A0930) is the player's and is left alone.

Install order: d5lib.outfits makes the table (ctx._skill_gate) where the final char.dat rows are; this module's
finalizer patches the exe after d5lib.evility (HANDLER_MODULES), whose D4SIG10 wrapper redirects the same
can_use_skill call in list_skills and refuses a site that no longer calls the game's function.  The site is found by
the code around the call, so the stub jumps on to whatever the call reached before (the evility wrapper when there
is one, else can_use_skill).

Never gated: skills the character learns itself (its own learnset), spells and weapon skills (magic.dat skill_type
1/2, or learned by mastery: learn_level != 0), Magichange skills (skill_group 10) and anything that is not a
character/class skill (skill_type != 0).
"""
import re

from . import exepatch
from .gamefs import EXE_FILE
from .modsys import register_finalizer

SECTION = b".d5sg"
LEARN_SLOTS = 16

# skill_slots: "mov rdx, rsi; mov rcx, rdi; call 0x1401CB080; test al, al; jne" (the call is the group)
_SLOTS_RE = re.compile(re.escape(bytes.fromhex("488bd6488bcf")) + b"(\xe8....)" + re.escape(bytes.fromhex("84c075")),
                       re.S)
# list_skills: "mov rdx, rbx; mov rcx, r15; mov r14, rax; call can_use_skill; test eax, eax; je (rel32)"
_LIST_RE = re.compile(re.escape(bytes.fromhex("488bd3498bcf4c8bf0")) + b"(\xe8....)" + re.escape(bytes.fromhex("85c00f84")),
                      re.S)


def learnset(row):
    """the skill ids a char.dat row learns (learn1..learn_count, non-zero)"""
    n = max(0, min(LEARN_SLOTS, int(row["learn_count"])))
    return {int(row[f"learn{k}_skill"]) for k in range(1, n + 1) if int(row[f"learn{k}_skill"])}


def gateable(m):
    """a magic.dat row the gate may hide: a character/class skill that no other route teaches"""
    return (m is not None and int(m["skill_type"]) == 0 and int(m["skill_group"]) != 10
            and int(m["learn_level"]) == 0)


def hidden_pairs(records, bases, rows, own_fields, magic):
    """[(class id, skill id)] the gate hides, sorted.

    records/bases: outfits._groups (menu records [(group, class, label)], [base class per group]); rows: {id: char.dat
    row} AFTER outfits._follow_base (an outfit's own learnset is in its row); own_fields: {slot: {group: ...}};
    magic: {id: magic.dat row}.  Per character: owned = the learnsets of its outfits that own "skills", minus the
    character's own learnset, minus what `gateable` refuses; each class of the group (the character, every outfit and
    legacy row) hides the owned skills its own row does not learn."""
    own = {int(k) for k, g in (own_fields or {}).items() if "skills" in (g or {})}
    if not own:
        return []
    groups = {}
    for g, cls, _label in records:
        groups.setdefault(int(g), []).append(int(cls))
    out = set()
    for g, members in groups.items():
        base = int(bases[g])
        if base not in rows or not own & set(members):
            continue
        mine = learnset(rows[base])
        owned = set()
        for c in members:
            if c in own and c in rows:
                owned |= {s for s in learnset(rows[c]) - mine if gateable(magic.get(s))}
        if not owned:
            continue
        for c in {base, *members}:
            have = learnset(rows[c]) if c in rows else mine
            out |= {(c, s) for s in owned - have}
    return sorted(out)


def _find(exe, pe, rx):
    hits = []
    for sec in pe.sections:
        if sec.Name.startswith(exepatch.KIT_SECTION_PREFIX) or not sec.Characteristics & 0x20000000:
            continue
        raw = exe[sec.PointerToRawData:sec.PointerToRawData + sec.SizeOfRawData]
        hits += [(exepatch.IMAGE_BASE + sec.VirtualAddress + m.start(1), m.group(1)) for m in rx.finditer(raw)]
    return hits[0] if len(hits) == 1 else None


def sites(exe: bytes, pe=None):
    """{"skill_slots"|"list_skills": (va of the call, its 5 bytes, va it calls)} found in this exe"""
    import pefile
    pe = pe or pefile.PE(data=exe, fast_load=True)
    out = {}
    for name, rx in (("skill_slots", _SLOTS_RE), ("list_skills", _LIST_RE)):
        hit = _find(exe, pe, rx)
        if hit:
            va, orig = hit
            out[name] = (va, orig, va + 5 + int.from_bytes(orig[1:], "little", signed=True))
    return out


def _shared(pairs):
    """sg_hidden: ecx = class id, edx = skill id -> eax = 1 when the pair is in the table (r8, r9 clobbered)"""
    src = ["lea r8, [rip + sg_table]", f"mov r9d, {len(pairs)}", "xor eax, eax",
           "sg_loop:", "test r9d, r9d", "je sg_done", "cmp ecx, dword ptr [r8]", "jne sg_next",
           "cmp edx, dword ptr [r8 + 4]", "jne sg_next", "mov eax, 1", "ret",
           "sg_next:", "add r8, 8", "dec r9d", "jmp sg_loop", "sg_done:", "ret", ".align 4", "sg_table:"]
    src += [f".long {c}, {s}" for c, s in pairs]
    return "\n".join(src)


def _slots_src(target):
    # FUN_1401CB080(rcx unit, rdx magic row) -> al nonzero = leave out.  Branch targets in decimal: native addresses.
    return "\n".join(["test rdx, rdx", "je sl_orig", "push rcx", "push rdx", "sub rsp, 0x28",
                      "mov edx, dword ptr [rdx]", "mov ecx, dword ptr [rcx + 0x2e04]", "call {shared}",
                      "add rsp, 0x28", "pop rdx", "pop rcx", "test eax, eax", "je sl_orig", "mov eax, 1", "ret",
                      f"sl_orig:", f"jmp {target}"])


def _list_src(target):
    # can_use_skill(rcx actor, rdx magic row, r8 cost) -> eax 0 = no; the unit record is actor +0x240
    return "\n".join(["test rdx, rdx", "je ls_orig", "mov rax, qword ptr [rcx + 0x240]", "test rax, rax",
                      "je ls_orig", "push rcx", "push rdx", "push r8", "sub rsp, 0x20",
                      "mov edx, dword ptr [rdx]", "mov ecx, dword ptr [rax + 0x2e04]", "call {shared}",
                      "add rsp, 0x20", "pop r8", "pop rdx", "pop rcx", "test eax, eax", "je ls_orig",
                      "xor eax, eax", "ret", "ls_orig:", f"jmp {target}"])


def patch(exe: bytes, pairs, log=print) -> bytes:
    """exe with the skill gate (only when some outfit owns a skill: otherwise the exe is returned unchanged)"""
    if not pairs:
        return exe
    from . import exemap
    found = sites(exe)
    hooks = []
    for name, make in (("skill_slots", _slots_src), ("list_skills", _list_src)):
        if name not in found:
            log(f"  skill gate: {name} call not found in this exe: outfit skills stay usable there")
            continue
        va, orig, target = found[name]
        hooks.append((exemap.Native(va), orig, make(target), 0xE8))     # claimed in the site ledger like .d5id's
    if not hooks:
        return exe
    # OUTFITSET1: list_skills' call may already be redirected by the evility extension (another ledger owner).  The gate
    # chains to that redirect, so it takes over the 5 bytes: drop the other owner's claim of exactly these sites, or
    # the real install (owners differ) raises SiteClash and leaves the whole gate out.
    for h in hooks:
        va = int(h[0])
        exemap.LEDGER[:] = [e for e in exemap.LEDGER if not (e["start"] == va and e["end"] == va + 5)]
    log(f"  skill gate: {len({s for _, s in pairs})} outfit skill(s) usable only in their outfit "
        f"({len(pairs)} class/skill pairs hidden over {len({c for c, _ in pairs})} classes)")
    return exepatch.add_hook_section(exe, SECTION, hooks, _shared(pairs))


def _finalize(ctx):
    pairs = getattr(ctx, "_skill_gate", None)
    if pairs:
        ctx.put(EXE_FILE, patch(ctx.get(EXE_FILE), pairs, log=ctx.log))


register_finalizer(_finalize)
