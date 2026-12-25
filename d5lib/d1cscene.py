"""Disgaea 1 Complete special-attack scenes (Switch `script.dat`): reader, scheduler and cue list (D1CSCENE1).

Source of truth is the D1C Switch NSO (SCENERE1, Codex): battle step 0x7100020794 starts event
2,000,000 + skill + 10,000 * quadrant (falling back to the base id), the VM 0x7100098370 dispatches one byte opcode
through the table at 0x71001edcc4. This module reads the same bytes statically and replays the VM's task timing so
a scene can be converted without running the game.

Framing: u32 n, n u32 body offsets, n u32 event ids, bodies. A command is `op, len u8, len bytes`, except op 07
(conditional block) which is `07, len u16, conditions, nested commands..., 09 00`: the u16 is the number of bytes
after itself, and when the condition is false the VM skips them (the nested commands are executed in place when
it is true; 09 is the end-of-block no-op). SCENERE1 notes op d0 (not used by any scene here) consumes fewer
bytes than its length byte says; `framing_exceptions` keeps that rule visible.

Timing (each rule checked tick for tick against Codex's Unicorn trace, `tests/test_d1cscene.py`):
  * 01 n  waits n+1 ticks (the next command runs n+1 ticks later; a 15-tick wait at tick 0 resumes at 16);
  * 02    ends the task;
  * 12 id starts another event immediately: the child runs until its first yield before the parent continues;
  * 68 a  polls actor a's animation-ready flag once per tick (the fixture said "ready" at the 4th poll);
  * 78 a p reaches the damage sink and yields one tick (p 0x65 = show the number, 0x1e = apply HP);
  * 03 / 04 loop from..to inclusive over the loop register 0x3f21; 07 evaluates its conditions on context
    variables (0xeb29 = relative facing quadrant, 0xeb8c + i = target slot i present);
  * every other opcode runs without yielding.
Tasks run in creation order each tick; a task started during a tick is first stepped in that same call only.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import struct

# actor operands (SCENERE1, handler 0x65 / 0x6a / 0x78): VM state +0x60 work record
CASTER = 0x65          # first caster, work +0x88 (0x66..0x6c: casters 2..8)
TARGET = 0x97          # first target, work +0x98
ALL_TARGETS = 0xCA     # every target, count work +0x15a
SLOT_TARGETS = range(0xA0, 0xC0)    # mapped target slots, work +0xd8
SELF = 0xC8            # the task's own actor (VM state +8)
ACTOR_NAMES = {CASTER: "caster", TARGET: "target", ALL_TARGETS: "all targets", SELF: "self"}

HELPER = 0x10000       # resolved helper actor = HELPER + uid (D1CHELP1; not a script operand)
LOOP_VAR = 0x3F21      # the current loop value (same marker as D5's $16161 / 0x3F21)
FACING_VAR = 0xEB29    # relative facing quadrant (SCENERE1: 0xeb29 selects relative facing)
SLOT_PRESENT = 0xEB8C  # + i: target slot i present (event 2000817)

# D1CREBUILD1: ops 64 (= 65), 74 and cf (= 74 with a leading u16) are NOT in this table on purpose: a name here would change the
# ledger of the options-off build (its `unknown` list and the "unknown" text); they are carried only with `new_cmds`.
# opcode -> (name, what it does on screen). "proven" rows cite SCENERE1's handler table; "read" rows were read
# from the decomp of the VM (0x7100098370) in this lane; "unidentified" rows are named by their handler only.
OPCODES = {
    0x01: ("wait", "wait n+1 ticks", "proven"),
    0x02: ("end", "end of event", "proven"),
    0x03: ("loop", "loop from..to over 0x3f21", "proven"),
    0x04: ("loop_end", "loop back edge", "proven"),
    0x05: ("scene_begin", "handler 0x71000a11c8: sets a scene flag (no picture)", "read"),
    0x06: ("scene_wait_flag", "handler 0x71000a11dc: tests flag 0xd48, no yield seen", "read"),
    0x07: ("if", "conditional block", "proven"),
    0x09: ("endif", "end of conditional block (no-op)", "proven"),
    0x0C: ("camera_shake", "camera shake: amplitude, ticks", "proven"),
    0x0E: ("ui_restore", "handler 0x71000a141c: three bytes to a global, then 0x7100097e30 (no picture seen)", "read"),
    0x12: ("start_event", "start another event now", "proven"),
    0x1B: ("backdrop", "four-corner backdrop gradient: 12 unsigned channel bytes (B, G, R per corner) over a "
                       "duration (case 0x1b, D1CCMD1)", "read"),
    0x24: ("fx_group_tint", "effect-group colour/rotation tween", "proven"),
    0x27: ("actor_place", "handler 0x7100098f40: actor, x, y, z -> 0x71000b5304 / 0x7100047cec: put the actor on "
                          "its place (end of scene)", "read"),
    0x28: ("camera_follow", "camera follow selection", "proven"),
    0x29: ("camera_distance", "camera distance tween: ticks, distance (0 = battle default)", "proven"),
    0x2A: ("camera_turn", "relative camera turn: ticks, then x, y, z degrees (case 0x2a, D1CCMD1)", "read"),
    0x2C: ("camera_position", "camera position tween relative to an actor: actor, x, y, z, ticks", "proven"),
    0x2D: ("actor_float", "handler 0x71000995d8: actor, signed value -> actor sprite +0x1cc (float), +0x188 = 0; "
                          "-100 at every scene end (unidentified display field)", "read"),
    0x61: ("actor_event", "start an actor-bound event", "proven"),
    0x65: ("move", "move an actor relative to an actor: x, y, z, ticks, mode", "proven"),
    0x66: ("motion", "set a literal motion", "proven"),
    0x67: ("motion_state", "select a motion by state (5 = hurt)", "proven"),
    0x68: ("wait_anim", "wait until the actor's animation is ready", "proven"),
    0x6A: ("motion_family", "directional motion family (pose = family*10 + direction)", "proven"),
    0x6E: ("helper", "create scene helper actor a (0x40..0x5f, per task) as a copy of an actor (value >= 10000: actor "
                     "value - 10000, e.g. 10101 = the caster) or with a character's look (value < 10000: D1C character "
                     "id, FUN_7100045730); the helper lives until its task ends (FUN_71000951b0 frees the task's "
                     "helpers)", "read"),
    0x6F: ("effect", "spawn an effect: id, anchor actor, x, y, z, size %, speed % (frames a tick), layer", "proven"),
    0x71: ("effect_attached", "spawn an effect attached to an actor: same 16-byte layout as 6f (case 'q'; D1CCMD1)",
            "read"),
    0x72: ("effect_bounded", "spawn an effect playing a frame window: the 16 bytes of 6f, then start, end (0 = the "
                             "model's end; case 'r'; D1CCMD1)", "read"),
    0x7A: ("actor_tint", "handler case 'z': actor, r, g, b, a (percent, s16), ticks -> colour tween on actor +0x138 and "
                         "the sprite colour (FUN_71000e6314, bytes r<<24 | g<<16 | b<<8 | a)", "read"),
    0x78: ("damage", "damage: 0x65 show the number, 0x1e apply the HP result", "proven"),
    0x87: ("voice_slot", "voice selector slot", "proven"),
    0x88: ("voice", "explicit voice record, volume", "proven"),
    0x8C: ("se", "sound effect id, volume, parameter", "proven"),
    0xC8: ("system", "u16 sub-command, value (sub 0x14 global 0x71003fb500; 0x15 / 0x16 actor flag +0x240 off / on, "
                     "20000 = all actors; 0x1e effect parameter 0x7100461814; 0x07 clears flags 0x3c..0x59; "
                     "0x0e screen colour back to default over n ticks)", "read"),
    0xCB: ("actor_colour", "handler 0x710009f240: actor, u32 -> actor sprite +0x1e8 (colour value; 0xffffffb0 during "
                           "the hit, 0 after)", "read"),
    # D1CCMD1: the extended spawn opcodes (same VM cases as 6f / 71 / 72, reached through the negative case table,
    # with one extra leading u16 that the init stores as param_2 / param_8; no reader was found for it).
    0xCC: ("effect_ext", "6f with one extra leading u16 (case -0x34; D1CCMD1)", "read"),
    0xCD: ("effect_attached_ext", "71 with one extra leading u16 (case -0x33; D1CCMD1)", "read"),
    0xCE: ("effect_bounded_ext", "72 with one extra leading u16 (case -0x32; D1CCMD1)", "read"),
}


@dataclass
class Cmd:
    offset: int            # file offset of the opcode byte
    op: int
    args: bytes            # bytes after the length field (07: condition + nested commands)
    size: int              # total bytes including op and length


@dataclass
class Event:
    id: int
    offset: int
    data: bytes            # the whole body


class Script:
    def __init__(self, data: bytes):
        self.data = data
        n, = struct.unpack_from("<I", data)
        self.count = n
        base = 4 + 8 * n
        offs = struct.unpack_from(f"<{n}I", data, 4) + (len(data) - base,)
        ids = struct.unpack_from(f"<{n}I", data, 4 + 4 * n)
        self.events = {e: Event(e, base + s, data[base + s: base + t]) for e, s, t in zip(ids, offs, offs[1:])}

    def resolve(self, skill: int, quadrant: int = 0):
        """the event the battle step starts for a skill (0x7100022168: 2,000,000 + skill + 10,000 * quadrant, then
        the base id, then 2100000)"""
        for eid in (2000000 + skill + 10000 * quadrant, 2000000 + skill, 2100000):
            if eid in self.events:
                return eid
        return None

    def command(self, offset: int) -> Cmd:
        d = self.data
        op = d[offset]
        if op == 0x07:
            n, = struct.unpack_from("<H", d, offset + 1)
            return Cmd(offset, op, d[offset + 3: offset + 3 + n], 3 + n)
        if op == 0xD0:
            # VM case -0x30 (0x7100098370, line 5173): u16 actor, u8 value, then the next command; its byte after the
            # opcode is not a length (the 10 events that hold it, e.g. Megaton Crush and Armageddon, mis-framed to an
            # op 00 with it). With this size no event of script.dat breaks (3,822 scanned).
            return Cmd(offset, op, d[offset + 2: offset + 5], 5)
        n = d[offset + 1]
        return Cmd(offset, op, d[offset + 2: offset + 2 + n], 2 + n)

    def commands(self, eid: int):
        """flat framing of one event (07 blocks as one command)"""
        ev = self.events[eid]
        q, end, out = ev.offset, ev.offset + len(ev.data), []
        while q < end:
            c = self.command(q)
            out.append(c)
            q += c.size
        return out


def s16(b, i):
    return struct.unpack_from("<h", b, i)[0]


def u16(b, i):
    return struct.unpack_from("<H", b, i)[0]


def condition(args: bytes):
    """07 condition: count, then count terms `type, u16 lhs, compare, type, u16 rhs` (types: 1 = variable, 0 =
    literal) with one connective byte between two terms (0x14 and, 0x15 or; VM 0x7100098370 case 7, D1CBULK1);
    returns (terms, offset of the first nested command inside args, connectives)"""
    count = args[0]
    terms, conns, i = [], [], 1
    for k in range(count):
        lt, lhs, cmp, rt, rhs = args[i], u16(args, i + 1), args[i + 3], args[i + 4], u16(args, i + 5)
        terms.append((lt, lhs, cmp, rt, rhs))
        i += 7
        if k < count - 1:
            conns.append(args[i])
            i += 1
    return terms, i, conns


def condition_true(results, conns):
    """the VM's verdict (0x7100098370 case 7): one term: its result; two: 0x14 both, 0x15 either, any other
    connective true; three or more terms: the VM evaluates them but never skips (true)"""
    if len(results) == 1:
        return results[0]
    if len(results) == 2:
        if conns and conns[0] == 0x14:
            return results[0] and results[1]
        if conns and conns[0] == 0x15:
            return results[0] or results[1]
    return True


OWN_ANIMATION = "Animation: Disgaea 1's own."


def own_animation_text(desc):
    """D1CLIVE1: the description of an attack whose own Disgaea 1 scene was converted says so. The planner wrote
    "Animation: D5's <stand-in>." for the stand-in's borrowed animation; once the scene is the source's own, that sentence is
    wrong (Angelic Gospel read "Animation: D5's Evil Healing." while it plays Disgaea 1's own light). Other text is kept."""
    import re
    return re.sub(r"Animation: D5's [^.]*\.", OWN_ANIMATION, desc) if isinstance(desc, str) else desc


def effect_reversed(f: dict) -> bool:
    """op 6f: the spawn's speed operand is a negative s16 (the instance plays backwards from its last frame)"""
    return 0x8000 <= f.get("speed", 0) < 0x10000


def fields(cmd: Cmd) -> dict:
    """named operands of a command (the widths the handlers read)"""
    a, op = cmd.args, cmd.op
    if op == 0x01:
        return {"ticks": u16(a, 0)}
    if op in (0x12,):
        return {"event": int.from_bytes(a[:3], "little")}
    if op == 0x03:
        return {"from": u16(a, 0), "to": u16(a, 2)}
    if op == 0x6A:
        return {"actor": u16(a, 0), "family": u16(a, 2), "mode": a[4]}
    if op == 0x67:
        return {"actor": u16(a, 0), "state": u16(a, 2), "arg": a[4] if len(a) > 4 else None}
    if op == 0x66:
        return {"actor": u16(a, 0), "motion": s16(a, 2)}
    if op == 0x6E:
        return {"actor": u16(a, 0), "value": s16(a, 2)}
    if op == 0x7A:
        return {"actor": u16(a, 0), "r": s16(a, 2), "g": s16(a, 4), "b": s16(a, 6), "a": s16(a, 8), "ticks": u16(a, 10)}
    if op == 0x61:
        return {"event": int.from_bytes(a[:3], "little"), "actor": u16(a, 3)}
    if op == 0x68:
        return {"actor": a[0]}
    if op == 0x88:
        return {"record": u16(a, 0), "volume": a[2]}
    if op == 0x8C:
        return {"se": u16(a, 0), "volume": a[2], "param": u16(a, 3)}
    if op == 0x28:
        return {"mode": a[0]}
    if op == 0x29:
        return {"ticks": u16(a, 0), "distance": u16(a, 2)}
    if op == 0x2C:
        return {"actor": u16(a, 0), "x": s16(a, 2), "y": s16(a, 4), "z": s16(a, 6), "ticks": u16(a, 8)}
    if op in (0x64, 0x65):
        return {"actor": u16(a, 0), "relative_to": u16(a, 2), "x": s16(a, 4), "y": s16(a, 6), "z": s16(a, 8),
                "ticks": u16(a, 10), "mode": a[12]}
    if op == 0x0C:
        return {"mode": a[0], "amplitude": a[1], "ticks": u16(a, 2)}
    if op in (0x6F, 0xCC):
        # D1CCMD1: cc is 6f reached through the negative case table with one extra word the init stores as param_2
        i = 2 if op == 0xCC else 0
        out = {"effect": u16(a, 0 + i), "actor": u16(a, 2 + i), "x": s16(a, 4 + i), "y": s16(a, 6 + i),
               "z": s16(a, 8 + i), "size": u16(a, 10 + i), "speed": u16(a, 12 + i), "layer": u16(a, 14 + i)}
        if op == 0xCC:
            out["ext"] = u16(a, 0)
        return out
    if op in (0x71, 0xCD):
        # same 16 bytes as 6f; the anchor word (offset 2), not the effect id, carries the >= 10000 aimed form
        i = 2 if op == 0xCD else 0
        out = {"effect": u16(a, 0 + i), "actor": u16(a, 2 + i), "x": s16(a, 4 + i), "y": s16(a, 6 + i),
               "z": s16(a, 8 + i), "size": u16(a, 10 + i), "speed": u16(a, 12 + i), "layer": u16(a, 14 + i)}
        if op == 0xCD:
            out["ext"] = u16(a, 0)
        return out
    if op in (0x72, 0xCE):
        # 6f's 16 bytes, then start, end (0 = the model's own end)
        i = 2 if op == 0xCE else 0
        out = {"effect": u16(a, 0 + i), "actor": u16(a, 2 + i), "x": s16(a, 4 + i), "y": s16(a, 6 + i),
               "z": s16(a, 8 + i), "size": u16(a, 10 + i), "speed": u16(a, 12 + i), "layer": u16(a, 14 + i),
               "start": u16(a, 16 + i), "end": u16(a, 18 + i)}
        if op == 0xCE:
            out["ext"] = u16(a, 0)
        return out
    if op in (0x74, 0xCF):
        # D1CREBUILD1: 19 bytes (cf: 21): effect, anchor, x, y, z, size, speed, then the layer is ONE byte, start, end
        i = 2 if op == 0xCF else 0
        out = {"effect": u16(a, 0 + i), "actor": u16(a, 2 + i), "x": s16(a, 4 + i), "y": s16(a, 6 + i),
               "z": s16(a, 8 + i), "size": u16(a, 10 + i), "speed": u16(a, 12 + i), "layer": a[14 + i],
               "start": u16(a, 15 + i), "end": u16(a, 17 + i)}
        if op == 0xCF:
            out["ext"] = u16(a, 0)
        return out
    if op == 0x77:
        # D1CREBUILD4: case 'w' (0x7100098370): actor, ticks, centre unit, then x, z, end radius (tenths) and the sweep in degrees
        return {"actor": u16(a, 0), "ticks": u16(a, 2), "centre": u16(a, 4), "x": s16(a, 6), "z": s16(a, 8),
                "radius": s16(a, 10), "sweep": s16(a, 12)}
    if op == 0x78:
        return {"actor": a[0], "action": a[1]}
    if op == 0xC8:
        return {"sub": u16(a, 0), "value": int.from_bytes(a[2:5], "little")}
    if op == 0xCB:
        return {"actor": u16(a, 0), "value": struct.unpack_from("<I", a, 2)[0]}
    if op == 0x2D:
        return {"actor": u16(a, 0), "value": s16(a, 2)}
    if op == 0x24:
        return {"group": u16(a, 0), "ticks": u16(a, 2), "r": a[4], "g": a[5], "b": a[6], "alpha": a[7],
                "x": s16(a, 8), "y": s16(a, 10), "z": s16(a, 12), "raw": a[2:].hex()}
    if op in (0x2A, 0x2E):
        return {"ticks": u16(a, 0), "x": s16(a, 2), "y": s16(a, 4), "z": s16(a, 6)}
    if op == 0x2B:                       # case '+': u16 ticks, u16 value (value / 16, 0 = 320)
        return {"ticks": u16(a, 0), "value": u16(a, 2)}
    if op == 0x1B:
        # D1CBACK1: four colour slots of three bytes each, TL, TR, BL, BR (the draw 71000b20ec), bytes R, G, B inside a slot
        return {"ticks": u16(a, 0), "raw": a[2:].hex(),
                "slots": [tuple(a[2 + 3 * k: 5 + 3 * k]) for k in range(4)] if len(a) >= 14 else None}
    if op == 0x23:
        return {"actor": u16(a, 0), "raw": a.hex()}
    if op == 0x79:
        return {"actor": u16(a, 0), "value": a[2] if len(a) > 2 else None, "raw": a.hex()}
    if op == 0x27:
        return {"actor": u16(a, 0), "raw": a[2:].hex()}
    if op == 0x07:
        terms, _, conns = condition(a)
        return {"terms": terms, "conns": conns}
    return {"raw": a.hex()} if a else {}


@dataclass
class Exec:
    tick: int
    event: int
    offset: int
    op: int
    fields: dict = field(default_factory=dict)
    task: int = 0
    res: dict = field(default_factory=dict)     # actor operand -> resolved actor (loop register, helpers, self)

    def actor(self, key="actor"):
        """the resolved actor of an operand (D1CHELP1): the loop register read, a helper id mapped through the task's
        helper table (HELPER + uid, or None when the task has no such helper: the VM skips the command), self (0xc8)
        as the actor the task is bound to (op 61)"""
        return self.res.get(key, self.fields.get(key))

    @property
    def name(self):
        return OPCODES.get(self.op, (f"op{self.op:02x}",))[0]


@dataclass
class Task:
    event: int
    pc: int
    end: int
    wake: int = 0
    loops: list = field(default_factory=list)
    done: bool = False
    self_actor: int | None = None                 # op 61: the actor the task is bound to (resolved)
    helpers: dict = field(default_factory=dict)   # helper id 0x40..0x5f -> uid (+0x68 table, 0xff = none)
    id: int = 0
    orphans: list = field(default_factory=list)   # helpers whose id was created again (their slot stays busy)


class Run:
    """replay of the VM's task timing for one cast (static: no game state other than `vars`)"""

    def __init__(self, sc: Script, root: int, *, quadrant: int = 0, ready_poll: int = 4, vars=None, limit=3000,
                 anim=None, follow_61=True):
        """anim: optional callable (actor operand, pose id) -> [(time, command)] control keys of that pose (e.g. from
        the built bank). With it, `68 actor` polls the actor's animation clock like the game (D1CBULK1): the VM's
        readiness check (HD FUN_71000e62c0, classic FUN_71000c6d50) returns the command of the control key the clock
        stands on (the last key at or before its time); 3 / 4 set the release flag (+0x39) and count as ready, 2 / 5
        are ready, anything else waits a tick. The clock is anm.control_clock (D1C-ANM-09 = D5 anm_actor_advance).
        Without it (or for a pose it does not know) the fixture rule `ready_poll` (the n-th poll succeeds) is used.

        D1CHELP1: helpers (op 6e) are tracked per task (each task has its own 0x40..0x5f table, reset at its start by
        FUN_7100094f54 / FUN_71000953f4, freed at its end by FUN_71000951b0); op 61 starts an actor-bound task now
        (FUN_71000953f4 steps it at once, like 12) whose self (0xc8) is that actor (follow_61=False: not followed)."""
        self.sc = sc
        self.vars = {FACING_VAR: quadrant, **(vars or {})}
        self.ready_poll = ready_poll
        self.polls = 0
        self.anim = anim
        self.pose = {}                 # actor operand -> [pose id, start tick, [release ticks]]
        self.releases = []             # (tick, actor operand, pose id, how)
        self.log: list[Exec] = []
        self.tasks: list[Task] = []
        self.task_end = {}             # task id -> tick it ended (D1CREBUILD6: its group slots are freed then, FUN_71000951b0)
        self.tick = 0
        self.unknown = set()
        self.helpers = {}              # uid -> dict(id, value, source, char, task, event, tick, end) (D1CHELP1)
        self.follow_61 = follow_61
        self.start(root)
        while any(not t.done for t in self.tasks) and self.tick < limit:
            self.tick += 1
            for t in list(self.tasks):
                if not t.done and t.wake <= self.tick:
                    self.step(t)
        self.length = self.tick

    def start(self, eid, self_actor=None):
        self.log.append(Exec(self.tick, eid, -1, -1, {"launch": eid}, len(self.tasks)))
        ev = self.sc.events[eid]
        t = Task(eid, ev.offset, ev.offset + len(ev.data), self.tick, self_actor=self_actor, id=len(self.tasks))
        self.tasks.append(t)
        self.step(t)

    def end_task(self, t: Task):
        t.done = True
        self.task_end.setdefault(t.id, self.tick)
        for uid in t.helpers.values():
            self.helpers[uid]["end"] = self.tick
        for uid in t.orphans:
            self.helpers[uid]["end"] = self.tick

    def resolve(self, t: Task, a, loop=True):
        """an actor operand as the VM selects it (cases 'a', 'n', 'z' ...): 0x3f21 = the loop value; 0x40..0x5f the
        task's helper (HELPER + uid; None when unset: the VM skips); 0xc8 the bound actor; 0xc9 none"""
        if a is None:
            return None
        if loop and a == LOOP_VAR:
            a = self.loop_value
        if 0x40 <= a <= 0x5F:
            uid = t.helpers.get(a)
            return None if uid is None else HELPER + uid
        if a == SELF:
            return SELF if t.self_actor is None else t.self_actor
        if a == 0xC9:
            return None
        return a

    def create_helper(self, t: Task, f, res):
        a = f["actor"] if f["actor"] != LOOP_VAR else self.loop_value
        if not 0x40 <= a <= 0x5F:
            res["actor"] = a          # a main-table unit re-looked (not a helper)
            return
        v = abs(f["value"])
        uid = len(self.helpers)
        if a in t.helpers:            # the old pool slot stays busy until the task ends (case 'n' allocates anew)
            t.orphans.append(t.helpers[a])
        source = self.resolve(t, v - 10000, loop=False) if v >= 10000 else None
        self.helpers[uid] = dict(id=a, value=f["value"], source=source, char=None if v >= 10000 else v,
                                 task=t.id, event=t.event, tick=self.tick, end=None)
        t.helpers[a] = uid
        res["actor"] = HELPER + uid

    def helper_of(self, token):
        return self.helpers.get(token - HELPER) if isinstance(token, int) and token >= HELPER else None

    def value(self, kind, v):
        if kind == 0:
            return v
        if v == LOOP_VAR:
            return self.loop_value
        return self.vars.get(v, 0)

    def step(self, t: Task):
        sc = self.sc
        while True:
            if t.pc >= t.end:
                self.end_task(t)
                return
            c = sc.command(t.pc)
            if c.op not in OPCODES:
                self.unknown.add(c.op)
            self.loop_value = t.loops[-1][1] if t.loops else 0
            f = fields(c)
            res = {}
            op = c.op
            if op == 0x6E:
                self.create_helper(t, f, res)
            else:
                for k in ("actor", "relative_to"):
                    if k in f and op not in (0x78, 0x24, 0x27, 0xC8, 0x07):
                        res[k] = self.resolve(t, f[k])
            if op == 0xC8 and f["sub"] == 4:
                # D1CTRIAL3 R4: sub 4 value = the actor to freeze (< 10000) or 10000 + the actor to leave running
                v = f["value"]
                res["frozen"] = self.resolve(t, v - 10000 if v >= 10000 else v, loop=False)
            if op == 0x77:
                res["centre"] = self.resolve(t, f["centre"], loop=False)
            if op == 0xC8 and f["sub"] == 0x21:
                res["home_actor"] = self.resolve(t, f["value"], loop=False)    # D1CREBUILD4: value = the actor
            if op == 0x24 and f.get("group") == LOOP_VAR:
                res["group"] = self.loop_value       # case '$': FUN_7100049400 then the 0x3f21 loop read
            ex = Exec(self.tick, t.event, c.offset, c.op, f, t.id, res)
            self.log.append(ex)
            nxt = t.pc + c.size
            if op == 0x01:
                t.pc, t.wake = nxt, self.tick + f["ticks"] + 1
                return
            if op == 0x02:
                self.end_task(t)
                return
            if op == 0x61 and self.follow_61:
                t.pc = nxt
                if res.get("actor") is not None and f["event"] in self.sc.events:
                    self.start(f["event"], self_actor=res["actor"])
                continue
            if op == 0x12:
                t.pc = nxt
                self.start(f["event"])
                continue
            if op in (0x6A, 0x66, 0x67):
                self.note_pose(f, ex.actor())
            if op == 0x68:
                ready = self.ready(ex.actor())
                if ready is None:            # no clock for this pose: the fixture rule
                    self.polls += 1
                    ready = self.polls >= self.ready_poll
                if ready:
                    t.pc = nxt
                    continue
                t.wake = self.tick + 1
                return
            if op == 0x78:
                t.pc, t.wake = nxt, self.tick + 1
                return
            if op == 0x03:
                t.loops.append([nxt, f["from"], f["to"]])
                t.pc = nxt
                continue
            if op == 0x04:
                top = t.loops[-1]
                if top[1] < top[2]:
                    top[1] += 1
                    t.pc = top[0]
                else:
                    t.loops.pop()
                    t.pc = nxt
                continue
            if op == 0x07:
                terms, inner, conns = condition(c.args)
                ok = condition_true([self.compare(self.value(lt, lhs), cmp, self.value(rt, rhs))
                                     for lt, lhs, cmp, rt, rhs in terms], conns)
                t.pc = c.offset + 3 + inner if ok else nxt
                continue
            t.pc = nxt

    def note_pose(self, f, a=None):
        """the pose an actor shows from now (6a family f: pose 10 f + 1 for the front; 67 state: STATE_POSE; 66 a
        literal motion number, taken as the pose id; minus = mirrored)"""
        a = f.get("actor") if a is None else a
        if "family" in f:
            pose = f["family"] * 10 + 1
        elif "state" in f:
            pose = STATE_POSE.get(f["state"])
        else:
            pose = abs(f.get("motion"))
        self.pose[a] = [pose, self.tick, []]

    def ready(self, a):
        """the readiness poll of actor a under the clock model, or None when it is not modelled"""
        if self.anim is None:
            return None
        cur = self.pose.get(a)
        if cur is None and a in (CASTER, SELF):
            cur = self.pose.get(CASTER if a == SELF else SELF)
        if cur is None or cur[0] is None:
            return None
        h = self.helper_of(a)
        who = a
        if h is not None:             # a copy of the caster plays the caster's bank
            if h["source"] not in (CASTER, SELF):
                return None
            who = CASTER
        ctl = self.anim(who, cur[0])
        if not ctl:
            return None
        from . import anm
        el = self.tick - cur[1]
        tm, _ = anm.control_clock(ctl, el, [r - cur[1] for r in cur[2]])
        on = [c for k, c in sorted(ctl) if k <= tm]
        c = on[-1] if on else 0
        if c in (3, 4):
            cur[2].append(self.tick)
            self.releases.append((self.tick, a, cur[0], c))
            return True
        return c in (2, 5)

    @staticmethod
    def compare(a, cmp, b):
        # VM 0x7100098370 case 7 (D1CBULK1; D5's `if` uses the same codes, script.py): 0a ==, 0b <, 0c >, 0d <=,
        # 0e >=, 0f !=; any other code is false
        return {0x0A: a == b, 0x0B: a < b, 0x0C: a > b, 0x0D: a <= b, 0x0E: a >= b, 0x0F: a != b}.get(cmp, False)

    def ops(self):
        return [e for e in self.log if e.op >= 0]

    def cues(self):
        """the executed commands that have an effect (no waits, flow or markers), in order"""
        skip = {0x01, 0x02, 0x03, 0x04, 0x07, 0x09, 0x12}
        return [e for e in self.ops() if e.op not in skip]


def read_trace(text: str):
    """Codex's Unicorn trace (SCENERE1 proof_d1.py output): [(tick, event, offset, op)] of VM dispatches"""
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[3].startswith("op:"):
            out.append((int(parts[0]), int(parts[1]), int(parts[2], 16), int(parts[3][3:], 16)))
    return out


# ---------------------------------------------------------------- conversion to a D5 scene event (D1CSCENE1)
# D5 actors (kit choreo / SKILL_EDITOR.md): 1256 caster, 3600 main target, 3603 every target (selector commands),
# 1xxxx = where actor xxxx is now. D5 builtin setup / teardown events as the D4 and DD2 routes use them.
D5_CASTER, D5_TARGET, D5_ALL = 1256, 3600, 3603
D5_START, D5_END = 12000010, 12000011
CAST_PLACE = 0xD2     # D1CREBUILD13: operand 0xd2 of op 64 / 65 (FUN_7100098370 case 'e': work +0x16c / +0x170 = x, z of the attack area's first cell, FUN_71000af784)
D5_ACTOR = {CASTER: D5_CASTER, TARGET: D5_TARGET, ALL_TARGETS: D5_ALL,
            # D1CBULK1: mapped target slot 0 (work +0xd8; present when 0xeb8c is set, 2000817) acts on the target(s);
            # one D5 body serves every target count, so it is D5's every-target selector (an effect anchors on 3600)
            SLOT_TARGETS[0]: D5_ALL}
# D1C action state -> base motion number (D1C-ANM-03 / -07: state 0 base 1000, state 5 base 1060); D5 `cmd_6510 a, m`
# plays pose m*10+1 / m*10+7, the same numbering the D1C humanoid / monster atlas carries (D1C-ANM-03).
STATE_MOTION = {0: 100, 5: 106}
STATE_POSE = {k: v * 10 + 1 for k, v in STATE_MOTION.items()}
# D1CTRIAL3 R1: the whole base table (FUN_71000463ac, table 0x71001eb8b0, D1C-ANM-03; the D1CTRIAL2 report's read)
STATE_BASE = [1000, 1010, 1020, 1030, 1500, 1060, 1070, 1080, 1090, 1050, 1610, 1620, 2670]


def state_motion(state, weapon=0):
    """D1C action state -> the D5 motion family (base motion number / 10), or None for a state outside the table.
    weapon = the caster's D1C weapon type: > 0 adds 1000 (states 8 and 12 excepted) and state 4 adds 10 x weapon."""
    if not 0 <= state < len(STATE_BASE):
        return None
    base = STATE_BASE[state]
    if weapon > 0 and state not in (8, 12):
        base += 1000
    if state == 4:
        base += 10 * weapon
    return base // 10
# setup / cleanup events every D1C skill scene starts; D5's builtins take their place
D1C_SETUP, D1C_CLEANUP = 2000000, 2000001
HELPER_D5 = 1000       # D5 scene-made actors 1000..1511 (D4 / D5 6402 / 6410); a D1C helper takes 1000 + k
HELPER_SLOTS = 64      # the D1C helper pool (DAT_710044dff8, 64 records of 0x48c)
INVISIBLE = 59100 - 65536   # D5 6410 source u16 59100 = mode 5 sprite 9100, the empty sprite (invisible helper); written signed as stock does (-6436)


HIGH_AIM = 1000     # D1CFOLLOW1: a camera aim offset this high (tenths) is a sky aim that a follow change takes back


STAGE_FIELD, STAGE_BACKDROP = 900001, 900002      # model ids the builder answers for the separate stage's field and forest backdrop (d5lib.d1cstage)
STAGE_LENS = 5590            # D1CREBUILD8: Disgaea 1's own lens during the stone stage, 4.83 degrees (the research: projection [1][1] 23.70), D5 3250 value 27008 / fov
STOCK_STAGE_HIDE, STOCK_STAGE_BACK1, STOCK_STAGE_BACK2 = 12000041, 12000042, 12000040    # Disgaea 5's own helper events for a scene with a stage of its own


class Lowering:
    """D1C executed commands -> D5 commands at the same tick, with a ledger of everything not carried.

    se_map: D1C SE id -> (D5 se id, label); voice_map: D1C voice record -> (D5 voice operand, label);
    shake_scale: D1C shake amplitude -> D5 `cmd_32a0` up-down amount."""

    def __init__(self, se_map, voice_map, shake_scale=20, volume_scale=80 / 128, effects=None, fx_slots=range(100, 128),
                 poses=None, caster_char=None, helpers=True, family_map=None, open_cmds=False, spawn_tints=None,
                 weapon=0, body_cmds=False, new_cmds=False, round6=False, round7=False, flat_attached=False, follow_height=False, facing_quadrant=False, light_rule=False, follow_target=False, cast_place=False, group_tween=False, black_sky=False, raw_node=False, slot_overflow=False, cast_spawn=False):
        """effects: D1C effect id -> dict(d5=D5 effect id, frames=last frame of the record, offset=(x, y, z) D5
        script units relative to the caster, speed/scale from the spawn) -- see d5lib.d1ceffects; None: not carried

        open_cmds (D1CCMD1): carry the six open scene commands (6f layer/group bank and its cc form, 24 live group
        colour/rotation, 71/cd attached spawn, 2a camera turn, 72/ce bounded spawn). Off by default: the output is
        then exactly what it was before this option. spawn_tints: D1C effect id -> (r, g, b, a) the builder bakes
        into that effect's model regardless of group (build_d1c's per-skill Unicorn overrides), so a live 3c80 can
        compensate for the bake it already holds."""
        self.se_map, self.voice_map = se_map, voice_map
        self.effects = effects or {}
        self.fx_slots = list(fx_slots)
        # round 15: every D5 effect-slot command (3c00 / 3c02 / 3c10 / 3c18 / 3c64 / 3c80) accepts slots 0..255 (each handler tests < 0x100, e.g. script_cmd_effect_create 0x140179830);
        # the pool 100..127 ran dry in Fiery Column (28 live at tick 158) and the pillar's spawns were left out. With the option the spawns that find no free slot in 100..127 take 128..159.
        if slot_overflow:
            self.fx_slots += list(range(128, 160))
        # round 15: a spawn anchored on actor 0xd2 (the attack area's first cell, as in op 65) is anchored on the first target (Quadra Nosedive's four explosions)
        self.cast_spawn = bool(cast_spawn)
        self.slots_used = []
        self.slot_end = {}
        self.open_cmds = bool(open_cmds)
        # D1CTRIAL3: R1-R4 body commands (67 full state table, c8 sub 4 / 5 freeze, 65 mode 1 jump, 2d gravity).
        # body_cmds=False is the d1ccmd1 behaviour; weapon = the caster's D1C weapon type for the state table
        self.body_cmds = bool(body_cmds)
        self.floor_cmds = self.body_cmds       # D1CREBUILD1: enrol a unit under gravity
        # D1CREBUILD1 new_cmds (needs open_cmds): ops 64, 74, cf and the current-place reference of a move; off = round 1
        self.new_cmds = bool(new_cmds) and self.open_cmds
        # D1CREBUILD4: D1C keeps a HOME place (+0x178 / +0x1d0 / +0x180) apart from the CURRENT place (+0x16c..). Camera aims (2c),
        # moves (64, 65) and placed effects with a layer below 100 use the HOME of the unit they name. HOME changes only when a
        # scene helper is moved in 0 ticks (shared end of 64 / 65) or by c8 sub 0x21 (home = current place).
        # hpos: D5 actor -> (anchor actor, (dx, dy, dz)) = the anchor's START place + offset (D5 axes, y up); an actor not in
        # hpos has its home at its own start place. cpos: the same for the place the last move leads to, with its end tick.
        self.home_cmds = self.new_cmds and self.body_cmds
        # D1CREBUILD6: effect groups belong to ONE TASK (task + 0x88 + n holds a slot of a global pool of 31, FUN_7100098370 case '$' and
        # 'r'; every new task starts with 0xff = none, FUN_71000953f4; the slots are freed when the task ends, FUN_71000951b0). Group state
        # and tints are keyed by that global slot: a task that never ran a 24 for group n reads slot 0 (defaults); a slot freed by an ended
        # task is taken again by the lowest free index and then overwritten by that task's 24.
        self.round6 = bool(round6) and self.new_cmds
        self.round7 = bool(round7) and self.round6      # D1CREBUILD7: the separate stage hides the map the way stock scenes do (events 12000041 / 12000042 / 12000040)
        # D1CREBUILD8 (needs round7): the instance turn (3c64 and its kin) is written with the D1C angles as they are. Round 5 mirrored x and z
        # like the model's nodes, but D5 builds the instance matrix from the raw angles in its own y-down frame AFTER it has negated every
        # vertex y (0x1402fa0a0) and node place y (0x1402fd7b0), exactly the frame D1C turns in (FUN_71000c7b04 adds the group turn to part 0's
        # angles, FUN_71000c8480 builds the matrix): a mirrored z stands a flat ring up (Armageddon's circles, group turn 0 / 135 / 300).
        self.flat_attached = bool(flat_attached) and self.round7
        # D1CREBUILD11: the camera that follows a unit (op 28 mode 2) follows its live height too (default off: every byte as before)
        self.follow_height = bool(follow_height)
        # D1CREBUILD12: the quadrant given to run() is the D5 facing itself (not 4 - facing): the quarter turn the converter adds to an absolute camera yaw (2e) then
        # runs the other way round (D5 az = 45 + 3268 yaw rises 90 per facing; live: Holy Lightning)
        self.facing_quadrant = bool(facing_quadrant)
        self.cast_place = bool(cast_place)            # round 13: op 64 / 65 relative_to 0xd2 (the cast's target place) is the first target's place
        self.follow_target = bool(follow_target)      # round 13: a followed caster that moves relative to ANOTHER unit takes the camera there (see the 0x65 branch)
        self.light_rule = bool(light_rule) and self.round7      # D1CLIVE1 / round 13: a group alpha of 0 at the spawn is baked as 100 % and faded in (see floor_alpha)
        # round 14: a 24 turn that is still tweening when an instance spawns into the group gives the instance the group's CURRENT angle and the rest of the
        # tween (round 13 and before gave it the target at once: a ring turning to 1440 degrees = four whole turns spawned flat, Hero Slash)
        self.group_tween = bool(group_tween)
        self.raw_node = bool(raw_node)    # round 14 (experiment): the effect model's node x / z turns are written unchanged (d1ceffects.to_d5 raw_node)
        self.rot_tween = {}           # group -> (start (x, y, z), tick, ticks, target (x, y, z)) of the latest turn
        # round 14: a 1b whose four corners are all zero while backdrop 5 / 6 is on draws nothing over it (the sky stays black); round 13 took it for "the map's own sky"
        self.black_sky = bool(black_sky)
        self.quadrant = 0
        self.units_hidden = False     # c8 sub 0x19 hid every unit but the caster and the targets (sub 0x1a shows them again)
        self.stage_slots = []         # D1CREBUILD7: effect slots holding the stage's field / backdrop models
        self.stage_all = []           # D1CREBUILD8: every slot a stage model was ever loaded into (all get a 3c02 at the end, whatever the scene reached)
        self.stage_plan = []          # D1CREBUILD8: [(tick of a c8 sub 0x0d, model key)] the scene will show after the flat field (read ahead from op 70)
        self.stage_shown = None       # slot of the field model on show
        self.stage_next = None        # (slot, entry) of the field model loaded ahead for the next c8 0d
        self.stage_step = 0           # c8 0d calls seen
        self.stage_used = False       # c8 sub 0x09 1 (the stone field) ran: the end block restores the lens, the models, the map and the units whatever came before
        self.map_hidden = False       # c8 sub 0x0a switched the battle map off (0x0b gives it back)
        self.made_helpers = set()     # D5 helper actors created so far
        self.task_slots = {}          # (task id, group) -> global group slot (1..31)
        self.slot_owner = {}          # global group slot -> task id that holds it
        self.run_ends = {}            # task id -> end tick (from the Run)
        self.hpos = {}
        self.cpos = {}
        self.weapon = int(weapon or 0)
        self.gravity = {}             # D5 caster / target actor -> its last 2d value (restored to default at the end)
        self.stopped = set()          # D5 actors frozen by c8 sub 4 (a new motion thaws them, D1C 66 / D5 6560)
        self.spawn_tints = {int(k): tuple(v) for k, v in (spawn_tints or {}).items()}
        self.slot_group = {}          # D5 effect slot -> the D1C group its current instance was spawned under
        self.slot_baked = {}          # D5 effect slot -> the colour the model was built with (percent R, G, B, A)
        self.slot_rot = {}            # D5 effect slot -> the rotation (degrees) last set on it
        self.slot_colour = {}         # D5 effect slot -> the colour multiplier (percent) last set on it
        self.group_state = {}         # D1C group -> ((x, y, z), (r, g, b, a)) of its latest 24
        self.carried_state = {}       # (event, op name) -> [count, why]: commands carried as state for later ones
        self.group_tint = {}          # D1C effect group -> (r, g, b, a) of its latest 24 (bytes B, G, R, A in percent)
        self.shake_scale, self.volume_scale = shake_scale, volume_scale
        self.out = []                 # (tick, cid, args, source label)
        self.dropped = {}             # (event, op name) -> [count, what it does on screen, why]
        self.follow = 0               # current D1C camera follow mode (op 28)
        self.last_aim = None          # (D5 actor, y offset) of the last emitted 3210 aim (D1CFOLLOW1)
        self.hits, self.applies = [], []
        self.releases, self._released_at = {}, {}   # (tick, D1C actor) -> key command released by a 68 poll
        # D1CHELP1: scene helpers (op 6e) become D5 scene actors 1000.. (6410 copy / invisible stand-in); poses: the
        # animation ids of the caster's bank (a pose is only played when the bank has it); caster_char: the pack's D1C
        # character id (a helper with that look is a copy of the caster)
        self.poses, self.caster_char, self.carry_helpers = poses, caster_char, helpers
        # D1CPOSES1: family_map {D1C family: D5 family} of a rig bank (mod.json d1c_rig.scene_family_map): a D1C pose
        # whose own id the bank uses for another D5 motion is played through its D5 twin or its remapped copy
        self.family_map = {int(k): int(v) for k, v in (family_map or {}).items()}
        self.helper_d5, self.helper_info, self.helper_max = {}, {}, 0
        self.follow_61 = False
        # D1CBACK1 (open_cmds only): D5 scene actors hidden by a 23 (a later 6e on the same D5 id shows them again),
        # and whether the last backdrop command left a changed backdrop (the scene ends with 2835 then)
        self.hidden = set()
        self.backdrop_changed = False
        self.shadow_last = {}         # D5 caster / target selector -> the last 6470 mode a 79 wrote (open_cmds)

    def drop(self, e: Exec, why):
        key = (e.event, f"{e.op:02x} {e.name}" + (f" sub {e.fields['sub']:#x}" if e.op == 0xC8 else ""))
        row = self.dropped.setdefault(key, [0, OPCODES.get(e.op, ("", "unknown"))[1], why])
        row[0] += 1

    def emit(self, e: Exec, cid, args, label):
        self.out.append((e.tick, cid, list(args), f"{e.event}@{e.offset:#x} {e.name}: {label}"))

    def actor(self, a):
        if a in self.helper_d5:
            return self.helper_d5[a]
        if a not in D5_ACTOR:
            raise ValueError(f"D1C actor {a:#x} has no D5 counterpart in this converter")
        return D5_ACTOR[a]

    def known(self, a):
        return a in self.helper_d5 or a in D5_ACTOR

    def thaw(self, e, d5):
        """D1C 66 / 6a / 67 set the actor's speed back to 100 % (case 'f'); a D5 6560-stopped actor needs the same"""
        if d5 in self.stopped:
            self.stopped.discard(d5)
            self.emit(e, 0x6560, [d5, 1], "a new motion on a frozen actor plays at 100 % (D1C case 'f' sets the speed 0x10000)")

    def scene_actors(self, e):
        """every D5 scene actor D1C c8 sub 4 / 5 'all' reaches at this tick: the caster, every target, live helpers"""
        out = [D5_CASTER, D5_ALL]
        for tok, d5 in self.helper_d5.items():
            h = self.helper_info.get(tok - HELPER)
            if h and h["tick"] <= e.tick and (h["end"] is None or e.tick <= h["end"]):
                out.append(d5)
        return out

    def emit_once(self, e, cid, args, label):
        """a command the scene's tasks repeat at one tick (several c8 sub 4 / 5 from parallel tasks) is emitted once"""
        if not any(t == e.tick and c == cid and a == list(args) for t, c, a, _w in self.out):
            self.emit(e, cid, args, label)

    def system_freeze(self, e, f):
        """D1CTRIAL3 R4: c8 sub 4 / 5 (D1C 0x7100098370 sub-switch: sub 4 value < 10000 = actor +0x28 = 0 and
        d5_anm_actor_set_speed_tree(actor, 0); value >= 10000 = freeze all, resume actor value - 10000; sub 5 =
        speed 0x10000 for all) -> D5 6560 [actor, 0 stop / 1 play at 100 %] (0x14016d530)"""
        if f["sub"] == 5:
            for d5 in self.scene_actors(e):
                self.emit_once(e, 0x6560, [d5, 1], "c8 sub 5: resume every actor's animation at 100 %")
            self.stopped.clear()
        elif f["value"] >= 10000:
            for d5 in self.scene_actors(e):
                self.emit_once(e, 0x6560, [d5, 0], "c8 sub 4 (value >= 10000): freeze every actor's animation")
                self.stopped.add(d5)
            keep = e.res.get("frozen")
            if keep is not None and self.known(keep):
                self.emit_once(e, 0x6560, [self.actor(keep), 1], f"c8 sub 4: actor {f['value'] - 10000:#x} keeps running")
                self.stopped.discard(self.actor(keep))
            else:
                self.drop(e, "c8 sub 4 'all but' actor has no D5 counterpart: every actor stays frozen")
        else:
            a = e.res.get("frozen")
            if a is None or not self.known(a):
                self.drop(e, f"c8 sub 4 actor {f['value']:#x}: no D5 counterpart in this converter")
                return
            self.emit_once(e, 0x6560, [self.actor(a), 0], f"c8 sub 4: freeze actor {f['value']:#x}'s animation")
            self.stopped.add(self.actor(a))

    def plan_helpers(self, run):
        """D5 actor per D1C helper: 1000 + the lowest id free at its creation (an id whose helper ended earlier is
        used again, as the VM's 64-slot pool does); the most alive at once is helper_max"""
        self.helper_info = dict(getattr(run, "helpers", {}))
        if not self.carry_helpers:
            return
        busy = {}                     # D5 id -> end tick
        for uid, h in sorted(self.helper_info.items(), key=lambda kv: (kv[1]["tick"], kv[0])):
            end = h["end"] if h["end"] is not None else run.length
            k = next(i for i in range(HELPER_SLOTS + 1) if i == HELPER_SLOTS or busy.get(i, -1) < h["tick"])
            if k == HELPER_SLOTS:
                continue              # listed when its commands come (no D5 actor)
            busy[k] = end
            self.helper_d5[HELPER + uid] = HELPER_D5 + k
            self.helper_max = max(self.helper_max, sum(1 for v in busy.values() if v >= h["tick"]))

    def helper_look(self, h):
        """(D5 6410 source, label) for a helper"""
        src = h["source"]
        if h["char"] is not None:
            if self.caster_char is not None and h["char"] == self.caster_char:
                return D5_CASTER, f"D1C character {h['char']} = the pack's own character: copy of the caster"
            return INVISIBLE, f"look of D1C character {h['char']} not carried: invisible stand-in"
        if src in (CASTER, 0xCC):
            return D5_CASTER, "copy of the caster (6e value 10101)"
        if src in (TARGET, SLOT_TARGETS[0]):
            return D5_TARGET, "copy of the target"
        if src in self.helper_d5:
            return self.helper_d5[src], "copy of another helper"
        return INVISIBLE, f"copy of actor {src!r}: no D5 counterpart, invisible stand-in"

    def copies_caster(self, token):
        h = self.helper_of(token)
        return h is not None and self.helper_look(h)[0] == D5_CASTER

    def helper_of(self, token):
        return self.helper_info.get(token - HELPER) if isinstance(token, int) and token >= HELPER else None

    def fam(self, f):
        """the D5 family that shows D1C family f in this pack's bank"""
        return self.family_map.get(f, f)

    def motion(self, m):
        """a literal D1C motion number (10 f + direction, minus = mirrored) -> the D5 animation id"""
        a = abs(m)
        d5 = self.fam(a // 10) * 10 + a % 10
        return -d5 if m < 0 else d5

    def pose_ok(self, token, pose):
        """a pose can be played on the actor: the caster or a copy of it, and the caster's bank has it"""
        if token != CASTER and not self.copies_caster(token):
            return False, "not the caster or a copy of it"
        if self.poses is not None and pose not in self.poses:
            return False, f"pose {pose} not in the pack's bank"
        return True, ""

    def run(self, run: Run):
        self.releases = {(t, a): c for t, a, _p, c in getattr(run, "releases", [])}
        self._released_at = {}
        self.follow_61 = getattr(run, "follow_61", False)
        self.plan_helpers(run)
        self.run_length = run.length
        self.run_ends = dict(getattr(run, "task_end", {}))
        self.quadrant = run.vars.get(FACING_VAR, 0)
        if self.round7:
            self.plan_stage(run)
        for e in run.ops():
            self.lower(e)
        self.finish()
        for token, d5 in self.helper_d5.items():
            h = self.helper_of(token)
            if h["end"] is not None:
                self.out.append((h["end"], 0x6480, [d5, 100, 100, 100, 0, 0],
                                 f"{h['event']} helper {h['id']:#x} ends with its task (FUN_71000951b0 frees it): hidden"))
        return self

    def finish(self):
        """damage: the source's number displays become 7220 shares on every target (running total capped at 100 %,
        D4 0x140126070 / D5 the same; any rest goes to the last share), then one 7228 finalizer at the last HP apply
        after the last share (or one tick after it when the source applies before or never)"""
        # D1CTRIAL3 R2: a D1C unit's gravity is rebuilt at the next cast; D5's 6610 field is the unit's own, so a
        # caster / target left at 0 (or 16.29) by the scene would stay that way: put the default (-100 = 0.163) back
        end = max([t for t, *_ in self.out] + [getattr(self, 'run_length', 1) - 1])
        for who, v in sorted(self.gravity.items()):
            if v != -100:
                self.out.append((end, 0x6610, [who, -100], "end of scene: the D1C 2d gravity is back to the default "
                                 "(0.163) so the D5 unit does not keep the scene's value"))
                if self.floor_cmds:
                    self.out.append((end, 0x6600, [who, 1], "end of scene: enrol the unit again so the ground stops "
                                     "the fall (world_obj_pre_step clamps to the ground only for an enrolled object)"))
        if self.open_cmds:
            # a unit's shadow byte is set to 1 again whenever D1C initialises the unit (0x7100045ce0); D5 keeps the 6470
            # mode a scene wrote, so a caster / target a 79 left at 0 gets mode 1 back (a scene-made helper is hidden
            # at its end and needs nothing)
            for who, v in sorted(self.shadow_last.items()):
                if v == 0:
                    self.out.append((end, 0x6470, [who, 1], "end of scene: the shadow a 79 switched off is back "
                                     "(D1C sets the unit's shadow byte to 1 when it is initialised)"))
        if self.round7 and self.stage_used:
            # D1CREBUILD8: the end block of a scene with the stone field puts everything back whatever point the scene was left at (a skip runs this block):
            # every model slot of the stage freed, the battle lens and distance, the units and the map. Repeating what the scene already did is harmless.
            fake = Exec(end, 0, -1, -1, {}, 0)
            self._stage_models_end(fake, "end of scene")
            for slot in self.stage_all:
                if any(t == end and c == 0x3C02 and a == [slot] for t, c, a, _w in self.out):
                    continue                  # already freed on this tick
                self.out.append((end, 0x3C02, [slot], "end of scene: every slot the stage ever used is freed (a skip may come before the scene's own end of the stage)"))
            self.emit(fake, 0x3250, [0, 0], "end of scene: the battle lens again (3250 value 0)")
            self.emit(fake, 0x3230, [0, 0], "end of scene: the battle camera distance again (3230 value 0)")
            self._units_back(fake, "end of scene")
            self._stage_back(fake, "end of scene")
            self.map_hidden = False
        if self.round6 and self.units_hidden:
            fake = Exec(end, 0, -1, -1, {}, 0)
            self._units_back(fake, "end of scene (a c8 sub 0x19 was not undone)")
        if self.round6 and self.map_hidden:
            if self.round7:
                self._stage_models_end(Exec(end, 0, -1, -1, {}, 0), "end of scene")
                self._stage_back(Exec(end, 0, -1, -1, {}, 0), "end of scene (a c8 sub 0x0b was not reached)")
            else:
                self.out.append((end, 0x2820, [100, 100, 100, 100, 0], "end of scene: the battle map a c8 sub 0x0a switched off is back"))
            self.map_hidden = False
        if self.open_cmds and self.backdrop_changed:
            self.out.append((end, 0x2835, [0], "end of scene: the backdrop a 1b changed goes back to the map's own "
                             "(D5 has no backdrop of its own to restore to at the end)"))
            self.backdrop_changed = False
        total, rows = 0, []
        for k, (tick, n, e, a) in enumerate(self.hits):
            # the VM's split of total / n: display k (counter +0x44) gets one more when n - (total mod n) <= k
            share = min(100 // n + (1 if n - 100 % n <= k else 0), 100 - total)
            rows.append([tick, share, e, a, n])
            total += share
        if rows and total < 100:
            rows[-1][1] += 100 - total
        for tick, share, e, a, n in rows:
            if share <= 0:
                self.drop(e, f"damage number 1/{n}: D5's running share is already 100 %")
                continue
            who = "every target" if a == ALL_TARGETS else f"target {a:#x} (D5 hits every target)"
            self.emit(e, 0x7220, [D5_ALL, D5_ALL, share], f"damage number 1/{n} on {who}: D5 share {share} %")
        last = max((r[0] for r in rows if r[1] > 0), default=None)
        if last is None:
            for e in self.applies:
                self.drop(e, "HP apply without a damage number before it")
            return
        late = [e for e in self.applies if e.tick > last]
        for e in self.applies:
            if late and e is late[-1]:
                self.emit(e, 0x7228, [D5_ALL, 30], "HP result on every target: D5 finalizer (the last apply)")
            else:
                self.drop(e, "HP apply: D5 has one finalizer, after the last share")
        if not late:
            self.out.append((last + 1, 0x7228, [D5_ALL, 30], "finalizer added one tick after the last damage number: "
                             "D5 needs exactly one after the last share (the source applied HP before it or never)"))

    @staticmethod
    def group_of(f, op):
        """the D1C effect group of a spawn (D1CCMD1 A1): 6f / 72 (and their cc / ce forms) take the layer, or
        layer - 100 when it is 100 or more; 71 / cd take the layer with no -100 bank and clamp 12 and above to 0.
        Every instance draws with the colour and rotation of its group's table."""
        lay = f["layer"]
        if op in (0x6F, 0x72, 0xCC, 0xCE):
            return lay - 100 if lay >= 100 else lay
        return lay if lay < 12 else 0          # 71 / cd / 74 / cf

    def gkey(self, e, group, create=False):
        """the key of a group's state: the group number itself (before round 6) or the global slot the event's task holds for it"""
        if not self.round6:
            return group
        if group <= 0 or group >= 12:
            return 0
        k = (e.task, group)
        if k in self.task_slots:
            return self.task_slots[k]
        if not create:
            return 0
        for slot in range(1, 32):                  # the pool scan takes the lowest free index (case '$' 0x7100098370)
            owner = self.slot_owner.get(slot)
            if owner is None or self.run_ends.get(owner, 1 << 30) <= e.tick:
                if owner is not None:
                    self.task_slots = {kk: v for kk, v in self.task_slots.items() if v != slot}
                self.slot_owner[slot] = e.task
                self.task_slots[k] = slot
                return slot
        return None                                # pool full: the 24 does nothing

    def tint_for(self, e, group):
        """the group tint (r, g, b, a) the spawn's model is built with, None when its group has no 24 yet"""
        return self.floor_alpha(self.group_tint.get(self.gkey(e, group)))

    def floor_alpha(self, tint):
        """D1CLIVE1 (Angelic Gospel showed no light at all): D5 3c80 only MULTIPLIES the model's vertex colour (0x14017cd20: the
        slot colour times the vertex colour, x2 range), so a model baked with alpha 0 can never be faded in: a D1C scene spawns its
        light with the group's alpha at 0 and a later 24 tweens it up, and 3c80 100 -> 199 % of 0 stays 0. A group alpha of 0 at the
        spawn is therefore baked as 100 % and the slot starts at 0 % through a 3c80 at the spawn (_spawn_group_state); the later 24
        then takes it up by ratio(want, 100). The picture is the same until a 24 raises it; from then on it can be seen."""
        if tint is None or not self.light_rule or len(tint) < 4 or tint[3] > 0:
            return tint
        return (tint[0], tint[1], tint[2], 1.0)

    def _baked_tint(self, effect, group):
        """the tint (percent R, G, B, A) the builder put into this effect's model: a per-effect override, else the
        group's colour at spawn time (the bake the converter has always done), else normal"""
        ov = self.spawn_tints.get(effect)
        t = ov if ov is not None else self.floor_alpha(self.group_tint.get(group, (1.0, 1.0, 1.0, 1.0)))
        return tuple(round(c * 100) for c in t)

    def _turn(self, rot):
        """D1CREBUILD5: the D5 operands of a group turn. The builder stores every model with y negated (D1C y points down) and negates the
        x and z angles of every node for it; the instance turn (3c64) is built by the same matrix code, so it needs the same mirror: x and z
        negated, y kept (a turn conjugated by the y mirror). The D1C turn is added to part 0's animated angle (FUN_71000c7b04 / c8480).
        Without the new carries the angles pass unchanged, as before. D1CREBUILD8 flat_attached: they pass unchanged here too (see __init__)."""
        if not getattr(self, "new_cmds", False) or getattr(self, "flat_attached", False):
            return list(rot)
        return [0 - rot[0] if rot[0] else 0, rot[1], 0 - rot[2] if rot[2] else 0]

    def _spawn_group_state(self, e, slot, effect, group):
        """D1CCMD1: an instance spawned into a group whose 24 already ran starts at that group's state. The colour is
        already in the model the builder made, so only a leftover multiplier from a previous occupant of the slot is
        reset; the rotation has no model form and is set on the slot (3c64, snap)."""
        group = self.gkey(e, group)                # D1CREBUILD6: the task's own group slot (the group itself before)
        self.slot_baked[slot] = self._baked_tint(effect, group)
        rot, _colour = self.group_state.get(group, ((0, 0, 0), (100, 100, 100, 100)))
        if self.group_tween and group in self.rot_tween:
            cur, left = self._rot_now(group, e.tick)
            if cur == tuple(rot):
                left = 0                      # already at the target (a 24 that only changes the colour): nothing to turn on
            if left > 0 and self.slot_rot.get(slot, (0, 0, 0)) != cur:
                self.emit(e, 0x3C64, [slot, 0, *self._turn(cur)],
                          f"group {group} is still turning to {rot} when this instance spawns: it starts at the group's angle now, {cur}")
            if left > 0:
                self.emit(e, 0x3C64, [slot, left, *self._turn(rot)],
                          f"... and turns on to {rot} over the {left} ticks the group's 24 has left")
                self.slot_rot[slot] = rot
                cur = rot
            rot_snap = cur
            rot = rot_snap if left <= 0 else rot
        if self.slot_rot.get(slot, (0, 0, 0)) != rot:
            self.emit(e, 0x3C64, [slot, 0, *self._turn(rot)],
                      f"group {group} already turned to {rot} when this instance spawns: D5 3c64 snaps it (the group "
                      f"state of an earlier 24)")
        self.slot_rot[slot] = rot
        if self.slot_colour.get(slot, (100, 100, 100, 100)) != (100, 100, 100, 100):
            self.emit(e, 0x3C80, [slot, 0, 100, 100, 100, 100],
                      "slot reused from a group with a live colour multiplier: back to as drawn (its own model carries "
                      "the group colour)")
        self.slot_colour[slot] = (100, 100, 100, 100)
        raw = self.group_tint.get(group)
        if self.light_rule and raw is not None and len(raw) >= 4 and raw[3] <= 0 and self.spawn_tints.get(effect) is None:
            # the model was baked at alpha 100 % (floor_alpha): start the slot at the group's real colour so it is invisible until a 24 raises it
            want = tuple(round(c * 100) for c in raw)
            ratio = tuple(self.ratio(c, b) for c, b in zip(want, self.slot_baked[slot]))
            self.emit(e, 0x3C80, [slot, 0, *ratio],
                      f"group {group} alpha is 0 when this instance spawns: the model carries 100 %, the slot starts at {ratio} % "
                      f"so a later 24 can fade it in (3c80 only multiplies the vertex colour)")
            self.slot_colour[slot] = ratio
        self.slot_group[slot] = group

    def group_24(self, e: Exec, group, ticks, colour, rot):
        """D1CCMD1: a 24 tweens its group's colour (percent, 100 = as drawn) and rotation (absolute target degrees,
        both linear over the tick count) for every instance of the group that is on screen and for every instance
        spawned into the group later (the tables are global and stepped once a frame, FUN_7100061978 /
        FUN_7100056ee4). D5 state is per effect slot: 3c64 (turn TO) and 3c80 (colour percent)."""
        if group == 0 or group >= 12:
            self.drop(e, f"group {group}: the handler returns without doing anything (group 0 and 12 or more are a "
                         f"no-op, case '$' 0x7100098370:806)")
            return
        shown = group
        group = self.gkey(e, group, create=True)
        if group is None:
            self.drop(e, f"group {shown}: all 31 group slots are taken, the 24 does nothing (case '$' 0x7100098370)")
            return
        if self.group_tween:
            now, _left = self._rot_now(group, e.tick) if group in self.rot_tween else (tuple(self.group_state.get(group, ((0, 0, 0),))[0]), 0)
            self.rot_tween[group] = (tuple(now), e.tick, ticks, tuple(rot))
        self.group_state[group] = (rot, colour)
        self.state(e, f"group {shown} colour {colour} % / rotation {rot}: kept as group state for the instances "
                      f"spawned into the group from now on (the 24 tables are global and permanent)")
        live = [s for s, g in self.slot_group.items() if g == group and self.slot_end.get(s, -1) > e.tick]
        for slot in sorted(live):
            if self.slot_rot.get(slot, (0, 0, 0)) != rot:
                self.emit(e, 0x3C64, [slot, ticks, *self._turn(rot)],
                          f"group {group} turned to {rot} over {ticks} frames: D5 3c64 (turn TO, the absolute target "
                          f"the 24 stores, 0x71000497e8)")
                self.slot_rot[slot] = rot
            baked = self.slot_baked.get(slot, (100, 100, 100, 100))
            ratio = tuple(self.ratio(c, b) for c, b in zip(colour, baked))
            if self.slot_colour.get(slot, (100, 100, 100, 100)) != ratio:
                self.emit(e, 0x3C80, [slot, ticks, *ratio],
                          f"group {group} colour {colour} % over {ticks} frames: D5 3c80 {ratio} % (the model's "
                          f"vertex colour already carries {baked} %)")
                self.slot_colour[slot] = ratio

    def _rot_now(self, group, tick):
        """(angles now, ticks left) of the group's latest 24 turn: linear from where the turn started to its target"""
        start, t0, ticks, target = self.rot_tween[group]
        if ticks <= 0 or tick - t0 >= ticks:
            return tuple(target), 0
        k = (tick - t0) / ticks
        return tuple(round(a + (b - a) * k) for a, b in zip(start, target)), ticks - (tick - t0)

    @staticmethod
    def ratio(want, baked):
        """the D5 3c80 multiplier (percent) that takes a model already coloured `baked` percent to `want` percent;
        D5 3c80 saturates at 199 % (0x14017cd20: (v / 100) * 128 capped at 255)"""
        if baked <= 0:
            return 199 if want > 0 else 0          # a black model cannot be brightened past D5's cap
        return max(0, min(199, round(100 * want / baked)))

    def state(self, e: Exec, why):
        """a command carried as state (it changes what later commands emit) rather than as its own D5 command"""
        key = (e.event, f"{e.op:02x} {e.name}")
        row = self.carried_state.setdefault(key, [0, why])
        row[0] += 1

    def state_ledger(self):
        return [dict(event=k[0], op=k[1], count=v[0], why=v[1]) for k, v in sorted(self.carried_state.items())]

    def spawn(self, e: Exec):
        """a spawn command: 6f / cc place an effect once, 71 / cd attach it to an actor, 72 / ce play a frame window
        (D1CCMD1). The 6f path is the D1CBULK1 lowering unchanged; only the option adds the group registry."""
        f, op = e.fields, e.op
        fx = self.effects.get(f["effect"])
        if callable(fx):          # D1CBULK1: a model per (effect, spawn tint), made on demand by the builder
            fx = fx(e, self)
        if fx is None or fx.get("fail"):
            why = fx.get("fail") if fx else "no D5 model converted yet"
            self.drop(e, f"effect {f['effect']} (D1C member-33 track effect): {why}")
            return
        # operands +10 / +12 are the instance's size and speed in percent (the SCENERE1 VM run with the
        # spawn's arguments captured: 80/120 -> size 0.8, 1.2 frames a tick)
        # D1CSPECFX1: size and speed are s16 (handler 'o': FUN_7100049478). A speed <= 0 starts the instance at its
        # last frame (FUN_7100053884: frame = max when speed <= 0) and FUN_7100056ee4 adds the speed each tick, so a
        # negative speed plays the effect backwards until the frame passes 0; the builder bakes such a model
        # reversed (d1ceffects.to_d5 reverse=True) and D5 plays it forward at |speed|. Speed 0 holds the last frame
        # forever and a negative size mirrors the scale: both stay unconverted.
        size = f["size"] - 0x10000 if f["size"] >= 0x8000 else f["size"]
        speed = f["speed"] - 0x10000 if f["speed"] >= 0x8000 else f["speed"]
        if size <= 0:
            self.drop(e, f"effect {f['effect']}: size operand {size} (negative / zero scale: mirror not converted)")
            return
        if speed == 0:
            self.drop(e, f"effect {f['effect']} spawned with speed 0 (never ends): not carried")
            return
        bounded = op in (0x72, 0xCE, 0x74, 0xCF)
        attached = op in (0x74, 0xCF)
        # 72 keeps the sign of its rate: D5 3c18 starts a negative rate at the window's end (0x140179b00), the same
        # rule as FUN_710005726c; the model is then played forward (the builder is asked for the forward model).
        step = speed if bounded else abs(speed)
        spawn = dict(scale=size / 100.0, speed=abs(speed) / 100.0)
        if bounded:
            window = (f["end"] - f["start"] + 1) if f["end"] else (fx["frames"] - f["start"] + 1)
            window = max(1, window)
            life = math.ceil(window / spawn["speed"]) + 1
        else:
            life = math.ceil(fx["frames"] / spawn["speed"]) + 1
        # D1CBULK1: a slot is reused once its instance has ended (3c02 at tick + life), so long scenes fit 28 slots
        free = [s for s in self.fx_slots if self.slot_end.get(s, -1) < e.tick]
        if not free:
            self.drop(e, f"effect {f['effect']}: all {len(self.fx_slots)} D5 effect slots busy")
            return
        slot = free[0]
        self.slot_end[slot] = e.tick + life
        if slot not in [s for s, _ in self.slots_used]:
            self.slots_used.append((slot, f["effect"]))
        anchor = D5_TARGET if (self.cast_spawn and e.actor() == CAST_PLACE) else self.actor(e.actor())
        if anchor == D5_ALL:
            anchor = D5_TARGET            # an effect is shown once, on the main target
        off = fx.get("offset")
        if off is None:           # the spawn's own offset: D1C tenths of world units = D5 script units, y down
            off = [f["x"], -f["y"], f["z"]]
        if self.home_cmds and not attached and op not in (0x71, 0xCD) and anchor not in (D5_ALL, D5_TARGET):
            # D1CREBUILD4 (VM 6f / 72 at 0x7100098370:3074): layer below 100 = the unit's HOME place, 100 or more = where it is now
            if f["layer"] < 100:
                anchor, off = self.home_ref(anchor, off)
            elif anchor in self.cpos:
                anchor = 10000 + anchor
        self.emit(e, 0x3C00, [slot, fx["d5"]], f"load D5 effect {fx['d5']} (D1C effect {f['effect']}, d5lib.d1ceffects)")
        if not bounded and op in (0x6F, 0xCC):
            self.emit(e, 0x3C10, [slot, anchor, *off, round(spawn["scale"] * 1000), round(spawn["speed"] * 1000), 1],
                      f"show at actor {anchor} + {off}: size {spawn['scale']}, {spawn['speed']} frames a tick (the spawn's "
                      f"scale and speed, FUN_7100053884), once")
        elif not bounded:
            # 71: the anchor record is the instance's parent (FUN_7100053884 param 7), so D5 3c20 follows the actor
            self.emit(e, 0x3C20, [slot, anchor, *off, round(spawn["scale"] * 1000), round(spawn["speed"] * 1000), 1],
                      f"show attached to actor {anchor} + {off}: size {spawn['scale']}, {spawn['speed']} frames a tick "
                      f"(D1C 71 passes the anchor as the instance's parent), once")
        else:
            self.emit(e, 0x3C22 if attached else 0x3C18,
                      [slot, anchor, *off, round(spawn["scale"] * 1000), round(step / 100.0 * 1000), 1,
                       f["start"], f["end"], 0, 0],      # p11 / p12: no D1C source
                      f"show at actor {anchor} + {off} from frame {f['start']} to {f['end'] or 'the model end'}: size "
                      f"{spawn['scale']}, {step / 100.0} frames a tick (the spawn's own window, FUN_710005726c)"
                      + (", following the anchor (74 passes it as the parent)" if attached else ""))
        if not self.new_cmds:
            self.emit(e, 0x3CD8, [slot, 2], "upright billboard (D1C part flag bit 1, FUN_71000c8480)")
        self.out.append((e.tick + life, 0x3C02, [slot], f"{e.event}@{e.offset:#x} effect end: the D1C instance ends "
                         f"after frame {fx['frames']} at speed {spawn['speed']} ({life - 1} ticks, FUN_7100056ee4)"))
        if self.new_cmds:
            # D1CREBUILD4: D5 3c00 / the show start the slot over (kit stage._h_load / _h_show: rotation 0, colour as drawn), so a
            # turn or colour set on an earlier occupant of the slot is gone; the group state must be written again
            self.slot_rot[slot] = (0, 0, 0)
            self.slot_colour[slot] = (100, 100, 100, 100)
        if self.open_cmds:
            self._spawn_group_state(e, slot, f["effect"], self.group_of(f, op))

    def home_ref(self, d5, off):
        """D1CREBUILD4: (anchor, offset) that D5 reads as the D1C HOME place of actor d5 plus off. A plain D5 id is the unit's
        start place, so a home that is not the start place is written as another unit's start place plus the difference."""
        if not self.home_cmds or d5 not in self.hpos:
            return d5, list(off)
        b, o = self.hpos[d5]
        return b, [off[0] + o[0], off[1] + o[1], off[2] + o[2]]

    def moved_to(self, e, who, dest, ticks, is_helper):
        """record where a move leads (current place) and, for a scene helper moved in 0 ticks, its new HOME"""
        self.cpos[who] = (dest, e.tick + ticks)
        if is_helper and ticks == 0:
            self.hpos[who] = dest

    def circle(self, e: Exec):
        """D1CREBUILD4, op 77 (case 'w', 0x7100098370; walker 0x7100047924): the unit A runs round a centre. Every tick the angle
        gains sweep / T and the radius is (start * left + end * (T - left)) / T (left read before it counts down),
        x = Cx - sin(angle) * radius, z = Cz + cos(angle) * radius; the height is not touched. The centre is B's place at the
        command (B is followed in D1C; here it is fixed at the command) plus (x, z); when B is A it is A's own place then.
        Carried as a chain of short 6642 moves (corners on the true circle); the ledger line says the step and the largest
        distance from the circle."""
        f = e.fields
        a, b = e.actor(), e.res.get("centre")
        who = self.actor(a) if a is not None and self.known(a) else None
        if who is None or who == D5_ALL:
            self.drop(e, f"77 on {f['actor']:#x}: no D5 counterpart"); return
        cp = self.cpos.get(who)
        if cp is not None and cp[1] > e.tick:
            self.drop(e, "77: the unit is still in a move; its place at the command is not known"); return
        (anchor, (ax, ay, az)) = cp[0] if cp else (who, (0, 0, 0))
        if f["centre"] == 0xC8 or b == a:
            cx, cz = ax + f["x"], az + f["z"]
        elif b is not None and self.known(b) and self.actor(b) != D5_ALL:
            bb = self.actor(b)
            cb = self.cpos.get(bb)
            if cb is not None and cb[1] > e.tick:
                self.drop(e, "77: the centre unit is still in a move"); return
            (b_anchor, (bx, _by, bz)) = cb[0] if cb else (bb, (0, 0, 0))
            if b_anchor != anchor:
                self.drop(e, f"77: the centre unit's start place ({b_anchor}) and the unit's ({anchor}) are not related by anything the "
                             f"converter knows: the start radius cannot be written"); return
            cx, cz = bx + f["x"], bz + f["z"]
        else:
            self.drop(e, f"77: centre {f['centre']:#x} (none / scene point / camera) has no D5 place operand"); return
        T, sweep, end_r = f["ticks"], f["sweep"], float(f["radius"])
        r0 = math.hypot(ax - cx, az - cz)
        a0 = math.degrees(math.atan2(ax - cx, az - cz)) * -1.0
        if T == 0:
            ang, rad = a0 + sweep, end_r
            pts = [(0, 0, cx - math.sin(math.radians(ang)) * rad, cz + math.cos(math.radians(ang)) * rad)]
            step, dev = 0, 0.0
        else:
            step = max(1, int(15 * T / abs(sweep))) if sweep else T
            step = min(step, T)
            pts = []
            for m0 in range(0, T, step):
                m = min(m0 + step, T)
                ang = a0 + sweep * m / T
                rad = (r0 * (T - m + 1) + end_r * (m - 1)) / T if m > 0 else r0
                pts.append((e.tick + m0 - e.tick, m - m0, cx - math.sin(math.radians(ang)) * rad, cz + math.cos(math.radians(ang)) * rad))
            dth = abs(sweep) * step / T
            dev = max(r0, end_r) * (1 - math.cos(math.radians(min(dth, 180) / 2)))
        for off_t, dur, x, z in pts:
            self.out.append((e.tick + off_t, 0x6642, [who, anchor, round(x), ay, round(z), dur, 0],
                             f"{e.event}@{e.offset:#x} circle (D1C 77): a move to the circle's point ({len(pts)} steps of {step} ticks, "
                             f"sweep {sweep} deg in {T} ticks, radius {r0:.0f} -> {end_r:.0f}; the corners lie on the circle, the chord "
                             f"leaves it by at most {dev:.1f} units)"))
        self.cpos[who] = ((anchor, (round(pts[-1][2]), ay, round(pts[-1][3]))), e.tick + T)

    def enrol(self, e: Exec, who):
        """D1CREBUILD1: with gravity on, D5 stops a fall at the ground only for an enrolled object (world_obj_pre_step
        0x1402e62c0 clamps y to +0x6c when +0x60 is set); a unit in a scene is not enrolled, so a unit under gravity
        sank through the floor. D5's own scene end (event 12000011) does 6610 then 6600 [unit, 1] the same way."""
        self.emit(e, 0x6600, [who, 1], "enrol: gravity is on, so the ground must stop the fall (world_obj_pre_step "
                  "clamps to the ground only for an enrolled object)")

    def release(self, e: Exec):
        """D1CBACK1, op 23 (case '#', 0x7100098370:750): the scene actor is released (its active flag, attached
        record and handle go). On a scene helper D5 6488 [actor, 0] hides the unit (0x14016be00: the draw flag); the
        D5 actor is not given back to the allocator (a later 6e on it shows it again, see lower)."""
        a = e.actor()
        if a is None:
            self.drop(e, f"23 on {e.fields['actor']:#x}: no such helper in this task (the VM skips the command)")
            return
        if self.helper_of(a) is None:
            self.drop(e, f"23 on {a:#x}: not a scene helper (the loop value reads a main-table unit): a caster or "
                         f"target is not released")
            return
        if a not in self.helper_d5:
            self.drop(e, f"23 on a helper beyond the D5 actors (more than {HELPER_SLOTS} alive at once)")
            return
        d5 = self.helper_d5[a]
        self.hidden.add(d5)
        self.emit(e, 0x6488, [d5, 0], f"helper released (D1C 23): hidden, D5 6488 [actor, 0]")

    def shadow(self, e: Exec):
        """D1CBACK1, op 79 (case 'y', 0x7100098370:4619): the unit's shadow byte (+0x285), drawn when non-zero.
        D5 6470 [actor, mode] (0 none, 1 on the ground). Only 0 and 1 are read: other non-zero values are the same
        flat quad at the unit's own height, which no D5 mode is known for."""
        f = e.fields
        a = e.actor()
        if a is None:
            self.drop(e, f"79 on {f['actor']:#x}: no such helper in this task (the VM skips the command)")
            return
        if not self.known(a):
            self.drop(e, f"79 on {a:#x}: a scene actor with no D5 counterpart in this converter")
            return
        if f["value"] not in (0, 1):
            self.drop(e, f"79 value {f['value']}: only 0 and 1 are read")
            return
        d5 = self.actor(a)
        if any(t == e.tick and c == 0x6470 and x == [d5, f["value"]] for t, c, x, _w in self.out):
            self.drop(e, f"79 value {f['value']}: the same 6470 [{d5}, {f['value']}] is already written at this tick "
                         f"(the 6e setup or a parallel task)")
            return
        self.emit(e, 0x6470, [d5, f["value"]], f"shadow byte {f['value']} (D1C 79): D5 6470 mode {f['value']}")
        if self.helper_of(a) is None:
            self.shadow_last[d5] = f["value"]

    BACK_IDLE = (64, 64, 128)     # Disgaea 1's own idle sky: both bottom slots (R, G, B)

    # ---- D1CREBUILD6: camera, and the separate stage of Terminus Omega
    def camera_turn_to(self, e, f):
        """2e (case '.', FUN_71000d228c): the camera turns TO absolute angles x, y, z (degrees). D1C's eye is target + (-sin(y) r, sin(x) d,
        -cos(y) r) with r = cos(x) d (FUN_71000d1360 with FUN_71000c9e80): it looks along (cos x sin y, -sin x, cos x cos y); D5's GameView looks
        along (cos p sin(-yaw), sin p, cos p cos(-yaw)). Equal for p = -x and yaw = -y: D1C's battle view (-30, 45) is D5's (30, -45).
        D5 3268 takes (30 - pitch, view yaw - yaw, -roll) (stage._h_cam_turn_to). The script's quarter turns (q = quadrant) turn every D5 offset
        by q x 90 degrees, so the camera's absolute yaw is turned the same way: yaw = -y + 90 q. The roll is carried with the pitch's rule
        (sign not proven; no attack here uses it)."""
        x, y, z = f["x"], f["y"], f["z"]
        qturn = (-90 if self.facing_quadrant else 90) * self.quadrant
        pitch, yaw = -x, -y + qturn
        operand = round(-45 - yaw)
        if self.facing_quadrant:
            operand = (operand + 180) % 360 - 180          # the same view, written in [-180, 180) like the exchanged bodies of rounds 4 to 9
        self.emit(e, 0x3268, [f["ticks"], round(30 - pitch), operand, z],
                  f"camera turn TO ({x}, {y}, {z}) degrees over {f['ticks']} frames: D5 pitch {pitch}, yaw {yaw} (D1C and D5 look along the same "
                  f"vector for pitch = -x, yaw = -y; {qturn:+d} for quadrant {self.quadrant}); 3268 operands are 30 - pitch, "
                  f"-45 - yaw, roll")

    LENS_P11 = 21.708          # D5's battle lens (value 5120): projection [1][1] (SKILL_EDITOR.md, Camera)

    def camera_lens(self, e, f):
        """2b (case '+'): u16 ticks, u16 value; stored v = value / 16 (0 = 320, the default) and the projection scale is 0.074074 v
        (FUN_71000d1fd8: atan(v 0.074074)). D5 3250 sets the lens with field of view 27008 / value degrees. D1C's default (v = 320) gives 23.70 and
        D5's battle lens 21.708, so the scale is carried relative to each game's default: p = 21.708 v / 320, fov = 2 atan(1 / p)."""
        import math
        raw = f["value"]
        v = 320 if raw == 0 else int(raw * 0.0625)
        if v == 320:
            self.emit(e, 0x3250, [f["ticks"], 0], f"lens {raw} (default {v}): D5 3250 value 0 = the battle lens")
            return
        p = self.LENS_P11 * v / 320.0
        fov = math.degrees(2 * math.atan(1.0 / p))
        if not 1.0 <= fov <= 120.0:
            self.drop(e, f"2b value {raw}: v = {v} gives a field of view of {fov:.1f} degrees, not a sensible lens")
            return
        value = round(27008.0 / fov)
        self.emit(e, 0x3250, [f["ticks"], value], f"lens {raw}: v = {v}, projection scale {p:.3f}, field of view {fov:.1f} degrees: "
                  f"D5 3250 value {value} (27008 / fov)")

    def _show_helpers(self, e):
        for d5 in sorted(self.made_helpers - self.hidden):
            self.emit(e, 0x6488, [d5, 1], "scene helper stays as it was while the other units are hidden")

    def _units_back(self, e, why):
        self.emit(e, 0x6488, [10000, 1], f"{why}: every unit visible again (D5 selector 10000 = every unit)")
        for d5 in sorted(self.hidden):
            self.emit(e, 0x6488, [d5, 0], "a helper a 23 hid stays hidden")
        self.units_hidden = False

    def own_stage(self, e, f):
        """step A of the separate stage (c8 sub 0x0a / 0x0b put the new map in and out, 0x0c = backdrop, 0x19 / 0x1a hide / show the units except
        the casters and targets, case -0x38 of 0x7100098370): the battle map is hidden between 0a and 0b (D5 2820 alpha 0, as Macrocosm), the
        units except the caster and the targets between 19 and 1a (6488 [10000, 0] then the caster, the targets and the scene helpers shown
        again), the backdrop 5 is a dark backdrop (2834 black). Everything is back when the scene ends (finish)."""
        sub = f["sub"]
        if sub == 0x0A and self.round7:
            self.map_hidden = True
            self.emit(e, 0x0104, [STOCK_STAGE_HIDE, 0], "c8 sub 0x0a: the stock event 12000041 (called by Disgaea 5's own scenes, e.g. 15082400, 15016900 for a stage of "
                      "their own): the units are tinted black and hidden, the world colour goes to black and back, the map colour and opacity go to 0 "
                      "(2820 0, 0, 0, 0), the backdrop to black (2830). D5 2820 alone with the colour left at 100 did not hide the map in the game")
        elif sub == 0x0B and self.round7:
            self.map_hidden = False
            self._stage_models_end(e, "c8 sub 0x0b")
            if self.stage_used:
                self.emit(e, 0x3250, [0, 0], "c8 sub 0x0b: the stage's lens (4.83 degrees) is the battle lens again (3250 value 0)")
            self._stage_back(e, "c8 sub 0x0b")
        elif sub == 0x0A:
            self.map_hidden = True
            self.emit(e, 0x2820, [100, 100, 100, 0, 0], "c8 sub 0x0a: the battle map's display is switched off for the separate stage -> D5 2820 alpha 0")
        elif sub == 0x0B:
            self.map_hidden = False
            self.emit(e, 0x2820, [100, 100, 100, 100, 0], "c8 sub 0x0b: the battle map is given back -> D5 2820 alpha 100")
        elif sub == 0x0C and self.round7 and f["value"] == 5 and self.stage_slots:
            self.backdrop_changed = True
            self.emit(e, 0x2834, [0, 0, 0, 0], "c8 sub 0x0c 5: backdrop 5 under the stage: black behind the forest picture")
            from . import d1cstage
            fkey = d1cstage.forest_key(self.quadrant)
            self._stage_model(e, fkey if fkey in self.effects else STAGE_BACKDROP, f"the forest picture of backdrop 5 (start.dat member 27), turned for facing quadrant {self.quadrant}")
        elif sub == 0x0C:
            if f["value"] in (5, 6):
                self.backdrop_changed = True
                self.emit(e, 0x2834, [0, 0, 0, 0], f"c8 sub 0x0c {f['value']}: backdrop {'5, a dark forest picture' if f['value'] == 5 else '6, none'} "
                          f"-> a black backdrop (the picture itself is not carried)")
            else:
                self.backdrop_off(e, 0, f"c8 sub 0x0c {f['value']}: the normal backdrop")
        elif sub == 0x19:
            self.units_hidden = True
            self.emit(e, 0x6488, [10000, 0], "c8 sub 0x19: every unit hidden ...")
            self.emit(e, 0x6488, [D5_CASTER, 1], "... except the caster")
            self.emit(e, 0x6488, [D5_ALL, 1], "... and the targets")
            self._show_helpers(e)
        elif sub == 0x1A:
            self._units_back(e, "c8 sub 0x1a")

    def _stage_entry(self, e, kind):
        fx = self.effects.get(kind)
        if callable(fx):
            fx = fx(e, self)
        if fx is None or fx.get("fail"):
            self.drop(e, f"stage model {kind if not isinstance(kind, tuple) else 'wall / field'}: {fx.get('fail') if fx else 'no model'}")
            return None
        return fx

    def _stage_load(self, e, kind, what):
        """load one of the stage's models (made by the builder, d5lib.d1cstage) into a slot of its own, held until the stage ends: (slot, entry) or None"""
        fx = self._stage_entry(e, kind)
        if fx is None:
            return None
        free = [s for s in self.fx_slots if self.slot_end.get(s, -1) < e.tick]
        if not free:
            self.drop(e, f"stage model: all {len(self.fx_slots)} D5 effect slots busy")
            return None
        slot = free[0]
        self.slot_end[slot] = 10 ** 9
        self.slots_used.append((slot, kind))
        self.stage_slots.append(slot)
        self.stage_all.append(slot)
        self.emit(e, 0x3C00, [slot, fx["d5"]], f"load D5 effect {fx['d5']}: {what}")
        return slot, fx

    def _stage_show(self, e, slot, what):
        self.emit(e, 0x3C10, [slot, D5_TARGET, 0, 0, 0, 1000, 1000, 1], f"show {what} at the main target's ground (the stage is centred on the target, c8 0a)")

    def _stage_model(self, e, kind, what):
        """show one of the stage's models on the main target until the stage ends"""
        got = self._stage_load(e, kind, what)
        if got:
            self._stage_show(e, got[0], what)

    def _stage_open(self, e):
        """c8 sub 0x09 1 (FUN_71000bc958): the flat stone field and Disgaea 1's own lens (4.83 degrees). The model the next c8 sub 0x0d shows is loaded
        at the same time, not shown (the walls are read ahead from op 70, plan_stage)."""
        from . import d1cstage
        self.stage_used = True
        self.stage_step = 0
        self.emit(e, 0x3250, [0, STAGE_LENS], f"c8 sub 0x09 1: the stage's lens, 4.83 degrees: D5 3250 value {STAGE_LENS} (27008 / fov)")
        flat = d1cstage.model_key(d1cstage.wall_heights([]), False, self.quadrant)
        kind = flat if flat in self.effects else STAGE_FIELD
        got = self._stage_load(e, kind, "the stone field (11 x 11 blocks, c8 sub 0x09 1 = FUN_71000bc958 slot 1 page 1)")
        if got:
            self.stage_shown = got[0]
            self._stage_show(e, got[0], "the stone field")
        self._stage_preload(e)

    def _stage_preload(self, e):
        self.stage_next = None
        if self.stage_step < len(self.stage_plan):
            self.stage_next = self._stage_load(e, self.stage_plan[self.stage_step][1], f"the stage's model for c8 sub 0x0d number {self.stage_step + 1}, loaded ahead")

    def _stage_swap(self, e):
        """c8 sub 0x0d (FUN_71000b416c, the field mesh is rebuilt from the block heights op 70 set, every UV halved): the next model is shown and the old one ends on the same tick"""
        if not self.stage_used or self.stage_step >= len(self.stage_plan):
            self.drop(e, "c8 sub 0x0d outside the stone field stage (or more calls than planned): not carried")
            return
        got, self.stage_next = self.stage_next, None
        self.stage_step += 1
        if got is None:
            self.drop(e, "c8 sub 0x0d: the next stage model could not be loaded; the old one stays")
        else:
            old, self.stage_shown = self.stage_shown, got[0]
            self._stage_show(e, got[0], f"the stage's wall model {self.stage_step}")
            if old is not None:
                self.emit(e, 0x3C02, [old], "the model it replaces ends on the same tick")
                self.slot_end[old] = e.tick
                if old in self.stage_slots:
                    self.stage_slots.remove(old)
        self._stage_preload(e)

    def plan_stage(self, run):
        """read ahead: the model each c8 sub 0x0d of the scene will show, from the op 70 calls before it (cumulative, code 12 only); every model after the first is halved"""
        from . import d1cstage
        calls, plan = [], []
        for e in run.ops():
            if e.op == 0x70:
                b = bytes.fromhex(e.fields.get("raw", ""))
                if len(b) >= 8:
                    _actor, x, z, code, change = struct.unpack("<BhhBh", b[:8])
                    if code == 12:
                        calls.append((x, z, change))
            elif e.op == 0xC8 and e.fields.get("sub") == 0x0D:
                plan.append((e.tick, d1cstage.model_key(d1cstage.wall_heights(calls), True, self.quadrant)))
        self.stage_plan = plan

    def _stage_models_end(self, e, why):
        for slot in self.stage_slots:
            self.emit(e, 0x3C02, [slot], f"{why}: the stage's model ends")
            self.slot_end[slot] = e.tick
        self.stage_slots = []
        self.stage_shown = self.stage_next = None

    def _stage_back(self, e, why):
        """the stock scenes' way back (15082400 calls 12000042, then 12000040): units, world colour, map colour and backdrop as before"""
        self.emit(e, 0x0104, [STOCK_STAGE_BACK1, 0], f"{why}: the stock event 12000042 (units 80 % then normal, map colour 60 and opacity 100, backdrop back)")
        self.emit(e, 0x0104, [STOCK_STAGE_BACK2, 0], f"{why}: the stock event 12000040 (the same again, world colour back, display state 3)")

    def backdrop(self, e: Exec):
        """D1CBACK1, op 1b (case 0x1b, draw 0x71000b20ec): four slots TL, TR, BL, BR of R, G, B bytes (settled from
        Disgaea 1 frames), over `ticks`. D5 2830 [frames, 12 values] takes the same order; each byte is cut to 127
        (2830 clears a byte's top bit, 0x140177cb0). All four slots zero draw nothing, and both bottom slots at the
        D1C idle sky (64, 64, 128) are D1C's own backdrop, which a D5 map does not have: both are 2835, the map's
        own. A zero top slot stays black in 2830 (the accepted look)."""
        f = e.fields
        s = f.get("slots")
        if s is None:
            self.drop(e, "1b with a short operand: not read")
            return
        if not any(any(c) for c in s) and self.black_sky and self.backdrop_changed:
            self.state(e, "1b with four zero corners while backdrop 5 / 6 is on: draws nothing over it, the black sky stays")
        elif not any(any(c) for c in s):
            self.backdrop_off(e, f["ticks"], "all four slots zero: D1C draws nothing")
        elif tuple(s[2]) == self.BACK_IDLE and tuple(s[3]) == self.BACK_IDLE:
            self.backdrop_off(e, f["ticks"], "both bottom slots are D1C's idle sky (64, 64, 128): the map's own backdrop")
        else:
            vals = [min(127, b) for slot in s for b in slot]
            self.backdrop_changed = True
            self.emit(e, 0x2830, [f["ticks"], *vals], f"backdrop gradient over {f['ticks']} frames, TL/TR/BL/BR as R, G, B "
                      f"bytes cut to 127: {s}")

    def backdrop_off(self, e, ticks, why):
        self.backdrop_changed = False
        self.emit(e, 0x2835, [ticks], f"backdrop back to the map's own over {ticks} frames: {why}")

    def lower(self, e: Exec):
        f, op = e.fields, e.op
        if op in (0x01, 0x02, 0x03, 0x04, 0x07, 0x09, 0x12) or (op == 0x61 and self.follow_61):
            return                    # flow: the tick of every carried command already holds its effect
        if e.event in (D1C_SETUP, D1C_CLEANUP):
            self.drop(e, f"setup / cleanup event replaced by D5's {D5_START} / {D5_END}")
            return
        # D1C 71 with an anchor word of 10000 or more is the aimed form (the anchor is the word - 10000 and the
        # instance is turned toward the first target). No installed attack uses it and D5's 3c24 placement rule was
        # not established, so it stays listed rather than guessed (D1CCMD1).
        if op in (0x71, 0xCD, 0x74, 0xCF) and self.new_cmds and f.get("actor", 0) >= 10000:
            self.drop(e, f"aimed 71: anchor word {f['actor']} aims the effect at the first target; no D5 operand "
                         f"relation established (0 installed executions)")
            return
        # D1CBULK1: a command on a scene actor this converter has no D5 counterpart for is listed, never guessed.
        # D1CHELP1: helpers (6e) and the loop register / self are resolved by the replay (Exec.actor)
        for k in ("actor", "relative_to"):
            if op not in (0x6A, 0x67, 0x66, 0x2C, 0x65, 0x6F, 0x7A, 0xCC, 0x71, 0xCD, 0x72, 0xCE, 0x2D, 0x64, 0x74, 0xCF) \
                    or k not in f or (op in (0x64, 0x74, 0xCF) and not self.new_cmds):
                continue
            a = e.actor(k)
            if a is None:
                self.drop(e, f"{k} {f[k]:#x}: no such helper in this task (the VM skips the command)")
                return
            if k == "relative_to" and a == CAST_PLACE and self.cast_place and op in (0x64, 0x65):
                continue
            if k == "actor" and a == CAST_PLACE and self.cast_spawn and op in (0x6F, 0xCC, 0x71, 0xCD, 0x72, 0xCE, 0x74, 0xCF):
                continue
            if not self.known(a):
                what = "a helper beyond the D5 actors" if a >= HELPER else f"{a:#x}"
                self.drop(e, f"{k} {what} is a scene actor with no D5 counterpart in this converter")
                return
        if op == 0x6E:
            a = e.actor()
            h = self.helper_of(a)
            if h is None:
                self.drop(e, f"main-table unit {a:#x} re-looked (not a scene helper)")
                return
            if a not in self.helper_d5:
                self.drop(e, f"helper {h['id']:#x}: more than {HELPER_SLOTS} helpers alive at once")
                return
            d5 = self.helper_d5[a]
            src, why = self.helper_look(h)
            self.emit(e, 0x6410, [d5, src], f"helper {h['id']:#x} (value {h['value']}) -> D5 scene actor {d5}: {why}")
            self.made_helpers.add(d5)
            self.emit(e, 0x6610, [d5, 0], "no gravity: a D5 scene-made actor falls unless told (SCENECONV5); D1C "
                      "helpers stay where the script puts them")
            self.emit(e, 0x6470, [d5, 0], "no shadow (D5 scene helpers' usual setup)")
            if self.open_cmds and d5 in self.hidden:
                self.hidden.discard(d5)
                self.emit(e, 0x6488, [d5, 1], f"helper {h['id']:#x} is created again on a D5 actor an earlier 23 hid: "
                          f"shown again")
        elif op == 0x7A:
            self.emit(e, 0x6480, [self.actor(e.actor()), f["r"], f["g"], f["b"], f["a"], f["ticks"]],
                      "actor colour / opacity tween in percent over ticks (case 'z') -> D5 6480 (same shape)")
        elif op == 0x66:
            m, a = f["motion"], e.actor()
            d5 = self.motion(m)
            ok, why = self.pose_ok(a, abs(d5))
            if not ok:
                self.drop(e, f"literal motion {m}: {why}")
                return
            if self.body_cmds:
                self.thaw(e, self.actor(a))
            self.emit(e, 0x6500, [self.actor(a), d5], f"literal motion {m} -> D5 animation {d5} (minus = mirrored)")
        elif op == 0x6A:
            a = e.actor()
            d5 = self.fam(f["family"])
            if a != CASTER:
                ok, why = self.pose_ok(a, d5 * 10 + 1)
                if not ok:
                    self.drop(e, f"motion family {f['family']} on a helper: {why}")
                    return
            if self.body_cmds:
                self.thaw(e, self.actor(a))
            self.emit(e, 0x6510, [self.actor(a), d5, 20],
                      f"motion family {f['family']} -> D5 motion {d5} (pose {d5}1/{d5}7)"
                      + ("" if d5 == f["family"] else f"; D1C pose {f['family']}1 is D5 {d5}1 in this bank"))
        elif op == 0x67:
            full = self.body_cmds and f["state"] not in STATE_MOTION
            m = state_motion(f["state"], self.weapon) if self.body_cmds else STATE_MOTION.get(f["state"])
            m = None if m is None else self.fam(m)
            if m is None:
                self.drop(e, f"state {f['state']} has no D5 motion here")
                return
            a = e.actor()
            if a not in D5_ACTOR or full:
                ok, why = self.pose_ok(a, m * 10 + 1)
                if not ok:
                    self.drop(e, f"state {f['state']} on a helper: {why}" if a not in D5_ACTOR else
                              f"state {f['state']} (D5 motion {m}): {why}")
                    return
            if self.body_cmds:
                self.thaw(e, self.actor(a))
            self.emit(e, 0x6510, [self.actor(a), m, 20], f"state {f['state']} -> D5 motion {m}")
        elif op == 0x88:
            v = self.voice_map.get(f["record"])
            if v is None:
                self.drop(e, f"voice record {f['record']} not routed in the pack")
                return
            self.emit(e, 0x4632, [v[0], 100], v[1])
        elif op == 0x8C:
            s = self.se_map.get(f["se"])
            if s is None:
                self.drop(e, f"SE {f['se']} has no D5 counterpart chosen")
                return
            self.emit(e, 0x4612, [s[0], min(240, round(f["volume"] * self.volume_scale)), 1000],
                      f"D1C SE {f['se']} vol {f['volume']} -> D5 SE {s[0]} ({s[1]})")
        elif op == 0x28:
            # D1CFOLLOW1: the D1C decompile (FUN_7100098370 case 0x28) only acts for mode 0 (FUN_710004ad3c zeroes the
            # per-actor follow vectors, FUN_71000b7e1c(10)); a non-zero mode is read elsewhere and is NOT proven. The
            # reference video shows the floor again after Golem Dunk's mode 3, so [inferred]: a follow-mode change after a
            # high aim returns the camera to the aimed actor with no offset (10 ticks, like the scene's own end reset).
            prev, self.follow = self.follow, f["mode"]
            if f["mode"] != 0 and f["mode"] != prev and self.last_aim and abs(self.last_aim[1]) >= HIGH_AIM:
                self.emit(e, 0x3210, [self.last_aim[0], 0, 0, 0, 10],
                          "camera re-aim at the aimed actor, no offset (D1C 28 follow mode change after a high aim; inferred)")
                self.last_aim = (self.last_aim[0], 0)       # one re-aim per high aim
            cp = self.cpos.get(D5_CASTER) if (self.follow_height and f["mode"] == 2 and prev != 2) else None
            if cp is not None and cp[0][0] == D5_CASTER and cp[0][1][1]:
                # D1CREBUILD11: a follow that starts while the unit is already up aims at it there (the game reads its live place from the first frame)
                self.emit(e, 0x3210, [D5_CASTER, *cp[0][1], 10], f"camera follow (D1C 28 mode 2) starts with the unit {cp[0][1][1]} up: aim at it")
            self.drop(e, "follow mode kept as state; mode 2 lowers the next caster moves to camera aims")
        elif op == 0x29:
            self.emit(e, 0x3230, [f["ticks"], f["distance"]],
                      "camera distance, same units assumed (0 = battle default in both)")
        elif op == 0x2C:
            who = self.actor(e.actor())
            self.last_aim = (who, f["y"])
            a, off = self.home_ref(who, [f["x"], -f["y"], f["z"]])
            self.emit(e, 0x3210, [a, *off, f["ticks"]],
                      "camera aim at actor + offset (D1C y down -> D5 y up)"
                      + (f"; the actor's HOME place is {a} + {off} (D1C 2c reads +0x178 / +0x1d0 / +0x180)" if a != who or off != [f["x"], -f["y"], f["z"]] else ""))
        elif op == 0x2A and self.open_cmds:
            # case '*': ticks u16, then x, y, z s16 degrees. FUN_71000d23a8 divides the deltas by the tick count (or
            # by 1 when it is 0) and FUN_71000d1360 adds that step once per tick: a linear turn of the camera state.
            # D5 3260 is the same linear relative turn (camera_rotate_by_delta_rad 0x14043ca80, tween if frames > 0,
            # snap if not) and subtracts the supplied angles (Sorrow scene_camera.md:425), hence the negation.
            ticks = f["ticks"]
            sg = 1 if self.round6 else -1      # D1CREBUILD6: the camera angles of the two games are opposite, see camera_turn_to
            self.emit(e, 0x3260, [ticks if ticks else 1, sg * f["x"], sg * f["y"], sg * f["z"]],
                      f"camera turn by ({f['x']}, {f['y']}, {f['z']}) degrees over {ticks or 1} frames: D5 3260 turns BY "
                      f"and subtracts, so the operands are negated (divide-by-1 when ticks is 0, FUN_71000d23a8)")
        elif op == 0x2E and self.round6:
            self.camera_turn_to(e, f)
        elif op == 0x2B and self.round6:
            self.camera_lens(e, f)
        elif op == 0xC8 and self.round6 and f["sub"] == 0x0F:
            self.emit(e, 0x3290, [f["value"]], f"c8 sub 0x0f ({f['value']} ticks): the camera goes back to pitch -30 and the task's yaw, roll 0 "
                      f"-> D5 3290, the battle view (the D1C yaw is taken as the battle view's: task +0x5c not traced)")
        elif op == 0xC8 and self.round6 and f["sub"] in (0x0A, 0x0B, 0x0C, 0x19, 0x1A):
            self.own_stage(e, f)
        elif op == 0xC8 and self.round7 and f["sub"] == 0x09 and f["value"] == 1:
            self._stage_open(e)
        elif op == 0xC8 and self.round7 and f["sub"] == 0x0D:
            self._stage_swap(e)
        elif op == 0xC8 and self.round6 and f["sub"] in (0x09, 0x0D):
            self.drop(e, f"c8 sub {f['sub']:#x}: the separate stage's block field (11 x 11 blocks, FUN_71000bc958): step B, not built (no texture file "
                         f"is read by the builder, the tops take the flat colour 0xc4c4c4c4)")
        elif op == 0x70 and self.round7:
            self.state(e, "op 70 (FUN_7100080a0c code 12): a block's four corners rise by the height change; the mesh is rebuilt at the next c8 sub 0x0d, "
                          "the scene's wall models are planned ahead from these calls (plan_stage)")
        elif op == 0x70 and self.round6:
            self.drop(e, "op 70: raises one block of the separate stage's field (FUN_7100080a0c): step B, not built")
        elif op == 0x0C:
            self.emit(e, 0x32A0, [0, f["amplitude"] * self.shake_scale, f["ticks"]],
                      f"shake amplitude {f['amplitude']} x{self.shake_scale} (scale not traced)")
        elif op == 0x65 or (op == 0x64 and self.new_cmds):
            who = self.actor(e.actor())
            rel = D5_TARGET if (self.cast_place and e.actor("relative_to") == CAST_PLACE) else self.actor(e.actor("relative_to"))
            # D1C script positions are tenths of world units and a D1C panel is 12 world units (unit placement
            # rounds to 12 k + 6); D5 script units are tenths of map units, 12 map units a panel: 1:1.
            rel0 = rel
            ox = oy = oz = 0
            if self.home_cmds and rel != D5_ALL:
                # D1CREBUILD4: 64 / 65 read the other unit's HOME x and z (+0x178 / +0x180), and its height only in mode 0
                rel, (ox, oy, oz) = self.home_ref(rel, [0, 0, 0])
                if f["mode"] != 0:
                    oy = 0
            args = [who, rel, f["x"] + ox, -f["y"] + oy, f["z"] + oz, f["ticks"], 0]
            if self.body_cmds and f["mode"] == 1:
                # D1CTRIAL3 R3: D1C mode 1 is a jump (FUN_7100047bf4: lands at the map height under x / z, the y operand
                # is the peak); D5 6642 mode 1 is the same arc (target Y = map surface height, apex = the offset's
                # height, up). The y operand is the apex, not a displacement: it is not negated.
                args = [who, rel, f["x"] + ox, f["y"], f["z"] + oz, f["ticks"], 1]
                self.emit(e, 0x6642, args, f"jump (D1C mode 1): lands at the map height, apex {f['y']} up")
            else:
                self.emit(e, 0x6642, args, "move relative to the actor's base place" + (
                    f" (the reference's HOME place: {rel} + [{ox}, {oy}, {oz}])" if rel != rel0 or ox or oy or oz else ""))
            if self.home_cmds:
                self.moved_to(e, who, (rel, [args[2], args[3] if f["mode"] != 1 else oy, args[4]]), f["ticks"],
                              self.helper_of(e.actor()) is not None)
            if self.follow == 2 and who == D5_CASTER and self.follow_target and rel != D5_CASTER and f["mode"] == 0:
                # D1CREBUILD13 (Ice Magic 29123): the game aims the camera at the followed unit's live place every frame (FUN_7100022a98, DAT_7100461828),
                # so a followed caster that moves relative to ANOTHER unit (op 65 relative_to 210 / 151: the target's place) takes the camera there.
                # The caster's own aim tween (below) is about a move relative to itself; here the aim is the same place the move goes to.
                self.emit(e, 0x3210, [rel, args[2], args[3], args[4], f["ticks"]],
                          f"camera follow (D1C 28 mode 2): the caster moves to {rel} + [{args[2]}, {args[3]}, {args[4]}], the game aims at the followed unit's live place "
                          f"every frame (FUN_7100022a98), so the camera goes there")
            elif self.follow == 2 and who == D5_CASTER:
                lift = args[3] if (self.follow_height and rel == D5_CASTER and not (self.body_cmds and f["mode"] == 1)) else 0
                self.emit(e, 0x3210, [D5_CASTER, f["x"], lift, f["z"], f["ticks"]],
                          "camera follow (D1C 28 mode 2) as an aim tween along the caster's move"
                          + (f", with its height {lift}: the game aims the camera at the followed unit's live x, y, z every frame (FUN_7100022a98 reads the unit's "
                             f"position through DAT_7100461828), D5 3210 on a plain id is the base place plus the offset" if lift else ""))
        elif op == 0x78:
            # VM case 0x78 (0x7100098370, D1CBULK1): action 0x65..0x96 = one damage number of total / n (n = action -
            # 100; the remainder goes to the last displays, counter +0x44) on the actor (0xca every target, 0x97 the
            # first one); 0x1e applies the HP result. D5 deals the skill's damage through 7220 shares adding up to
            # 100 % on every target (3603) and one finalizer 7228 after the last share (finish()).
            a = f["actor"]
            if a in (ALL_TARGETS, TARGET, SLOT_TARGETS[0]) and 0x65 <= f["action"] <= 0x96:
                n = f["action"] - 100
                self.hits.append([e.tick, n, e, a])
            elif a in (ALL_TARGETS, TARGET, SLOT_TARGETS[0]) and f["action"] == 0x1E:
                self.applies.append(e)
            else:
                self.drop(e, f"damage action {f['action']:#x} on {f['actor']:#x}")
        elif op == 0x6F or (self.open_cmds and op in (0xCC, 0x71, 0xCD, 0x72, 0xCE)) \
                or (self.new_cmds and op in (0x74, 0xCF)):
            self.spawn(e)
        elif op == 0x24:
            g = e.res.get("group", f["group"])
            colour = (f["r"], f["g"], f["b"], f["alpha"])
            rot = (f["x"], f["y"], f["z"])
            # D1CSPECFX1: the op's colour bytes are R, G, B, A in percent (SCENERE1 handler '$': operands 4..7 go
            # to the colour table in B, G, R, A order, f0 = byte 6; the effect draw FUN_71000cbc8c multiplies
            # group byte i by table float i and writes B, G, R, A memory order). D1CBULK1 read the table floats
            # f0..f2 as R, G, B, which turned Robo Attack's red-heavy 244, 100, 100 into blue.
            # D1CCMD1: decomp reading of the operands used here: off 0 group, off 2 duration ticks, off 4-7 R, G, B, A
            # percent, off 8/10/12 x, y, z absolute target degrees (case '$' 0x7100098370:787-844).
            k = self.gkey(e, g, create=True) if 0 < g < 12 else g
            if k is not None:
                self.group_tint[k] = tuple(c / 100.0 for c in colour)
            if self.open_cmds:
                self.group_24(e, g, f["ticks"], colour, rot)
            elif self.effects:
                self.drop(e, "effect-group tint: its colour at the spawn (read from the game's table under Unicorn) is in the D5 model's vertex colour")
            else:
                self.drop(e, "effect-group tint for the effect bursts (follows the effect)")
        elif op == 0x1B and self.open_cmds:
            self.backdrop(e)
        elif op == 0x23 and self.open_cmds:
            self.release(e)
        elif op == 0x79 and self.open_cmds:
            self.shadow(e)
        elif op == 0x1B:
            self.drop(e, "four-corner backdrop: the channel order is settled (B, G, R per corner) but the corner "
                         "order (which slot is top left) is not; D5 2830 takes TL, TR, BL, BR, so a naive copy could "
                         "turn the gradient over. Left out until a rendered frame or the vertex buffer settles it")
        elif op == 0xCB:
            self.drop(e, "target colour value during the hit (unidentified colour field)")
        elif op == 0x2D and self.body_cmds:
            # D1CTRIAL3 R2: D1C case '-' writes unit +0x1cc = v / 100 (v < 0: 0.163) and +0x188 = 0, added to the vertical
            # speed every tick (FUN_71000473bc); D5 6610 writes +44 = v / 100 (v < 0: 0.163) and +36 = 0: the same field
            if self.actor(e.actor()) in (D5_CASTER, D5_ALL):
                self.gravity[self.actor(e.actor())] = f["value"]
            self.emit(e, 0x6610, [self.actor(e.actor()), f["value"]], f"gravity {f['value']} (D1C 2d, +0x1cc = value / 100, "
                      f"negative = default 0.163) -> D5 6610 (+44, same rule)")
            if f["value"] != 0 and self.floor_cmds:
                self.enrol(e, self.actor(e.actor()))
        elif op == 0x2D:
            self.drop(e, "actor arc parameter +0x1cc/+0x188 (no visible motion without an arc)")
        elif op == 0x27:
            self.drop(e, f"caster back on its place: D5 `cmd_6630 {D5_CASTER}, {D5_CASTER}` at the end does it")
        elif op == 0x68:
            rel = self.releases.get((e.tick, e.actor()))
            who = self.actor(e.actor()) if self.known(e.actor()) else None
            if rel and who is not None and e.tick not in self._released_at.get(who, set()):
                self._released_at.setdefault(who, set()).add(e.tick)
                self.emit(e, 0x6540, [who], f"animation-ready poll succeeded on the pose's flag-{rel} key and "
                          f"released it (FUN_71000e62c0 sets +0x39) -> D5 cmd_6540 (unit_anim_end_wait 0x14016e040: "
                          f"releases a flag-3/4 key, the same switch); the poll's wait is in the ticks")
            else:
                self.drop(e, "animation-ready poll: its wait is baked into the ticks (no release at this poll)")
        elif op == 0xC8 and self.body_cmds and f["sub"] in (4, 5):
            self.system_freeze(e, f)
        elif op == 0x77 and self.home_cmds:
            self.circle(e)
        elif op == 0xC8 and f["sub"] == 0x21 and self.home_cmds:
            a = e.res.get("home_actor")
            d5 = self.actor(a) if a is not None and self.known(a) else None
            c = self.cpos.get(d5)
            if d5 is None:
                self.drop(e, f"c8 sub 0x21 on {f['value']:#x}: no D5 counterpart")
            elif c is None or c[1] > e.tick:
                self.drop(e, "c8 sub 0x21 (home := current place): the unit is mid-move or was never moved here; its home is unchanged")
            else:
                self.hpos[d5] = c[0]
                self.state(e, "c8 sub 0x21: the unit's HOME place becomes its current place (VM case 0x21, 0x7100098370:6005)")
        elif op == 0xC8 and f["sub"] == 0x1E and self.effects:
            self.drop(e, "effect parameter 0x7100461814: the next effect's depth-sort bias (FUN_7100053884 -> FUN_71000c7b04 param 3); D5 sorts its own")
        elif op == 0xC8:
            self.drop(e, f"system sub-command {f['sub']:#x} value {f['value']} (actor flag / global, no D5 match)")
        else:
            self.drop(e, "not carried")

    def ledger(self):
        return [dict(event=k[0], op=k[1], count=v[0], on_screen=v[1], why=v[2]) for k, v in sorted(self.dropped.items())]


def d5_body(event_id, lowered, length, script_mod, fx_slots=()):
    """the D5 event: builtin setup, the lowered commands at their D1C ticks, units back on their places, every effect
    slot freed (3c02, the DD2SCENEDIAG1 rule), teardown"""
    S = script_mod
    commands = [S.Ins(0x0104, [D5_START]), S.Ins(0x0120)]
    frame = 0
    for tick, cid, args, _label in sorted(lowered, key=lambda r: r[0]):
        if tick > frame:
            commands.append(S.Ins(WAIT_CID, [tick - frame]))
            frame = tick
        commands.append(S.Ins(cid, args))
    if length > frame:
        commands.append(S.Ins(WAIT_CID, [length - frame]))
    commands += [S.Ins(0x3C02, [s]) for s in fx_slots]
    commands += [S.Ins(0x6630, [D5_CASTER, D5_CASTER]), S.Ins(0x6630, [D5_ALL, D5_ALL]),
                 S.Ins(0x0104, [D5_END]), S.Ins(0x0120), S.Ins(0x0108)]
    return S.Event(event_id, commands)


from . import choreo as _choreo   # noqa: E402

WAIT_CID = _choreo.WAIT
