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
    if op == 0x65:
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
    if op == 0x2A:
        return {"ticks": u16(a, 0), "x": s16(a, 2), "y": s16(a, 4), "z": s16(a, 6)}
    if op == 0x1B:
        return {"ticks": u16(a, 0), "raw": a[2:].hex()}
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


class Lowering:
    """D1C executed commands -> D5 commands at the same tick, with a ledger of everything not carried.

    se_map: D1C SE id -> (D5 se id, label); voice_map: D1C voice record -> (D5 voice operand, label);
    shake_scale: D1C shake amplitude -> D5 `cmd_32a0` up-down amount."""

    def __init__(self, se_map, voice_map, shake_scale=20, volume_scale=80 / 128, effects=None, fx_slots=range(100, 128),
                 poses=None, caster_char=None, helpers=True, family_map=None, open_cmds=False, spawn_tints=None,
                 weapon=0, body_cmds=False):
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
        self.slots_used = []
        self.slot_end = {}
        self.open_cmds = bool(open_cmds)
        # D1CTRIAL3: R1-R4 body commands (67 full state table, c8 sub 4 / 5 freeze, 65 mode 1 jump, 2d gravity).
        # body_cmds=False is the d1ccmd1 behaviour; weapon = the caster's D1C weapon type for the state table
        self.body_cmds = bool(body_cmds)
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
        return lay if lay < 12 else 0

    def _baked_tint(self, effect, group):
        """the tint (percent R, G, B, A) the builder put into this effect's model: a per-effect override, else the
        group's colour at spawn time (the bake the converter has always done), else normal"""
        ov = self.spawn_tints.get(effect)
        t = ov if ov is not None else self.group_tint.get(group, (1.0, 1.0, 1.0, 1.0))
        return tuple(round(c * 100) for c in t)

    def _spawn_group_state(self, e, slot, effect, group):
        """D1CCMD1: an instance spawned into a group whose 24 already ran starts at that group's state. The colour is
        already in the model the builder made, so only a leftover multiplier from a previous occupant of the slot is
        reset; the rotation has no model form and is set on the slot (3c64, snap)."""
        self.slot_baked[slot] = self._baked_tint(effect, group)
        rot, _colour = self.group_state.get(group, ((0, 0, 0), (100, 100, 100, 100)))
        if self.slot_rot.get(slot, (0, 0, 0)) != rot:
            self.emit(e, 0x3C64, [slot, 0, *rot],
                      f"group {group} already turned to {rot} when this instance spawns: D5 3c64 snaps it (the group "
                      f"state of an earlier 24)")
        self.slot_rot[slot] = rot
        if self.slot_colour.get(slot, (100, 100, 100, 100)) != (100, 100, 100, 100):
            self.emit(e, 0x3C80, [slot, 0, 100, 100, 100, 100],
                      "slot reused from a group with a live colour multiplier: back to as drawn (its own model carries "
                      "the group colour)")
        self.slot_colour[slot] = (100, 100, 100, 100)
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
        self.group_state[group] = (rot, colour)
        self.state(e, f"group {group} colour {colour} % / rotation {rot}: kept as group state for the instances "
                      f"spawned into the group from now on (the 24 tables are global and permanent)")
        live = [s for s, g in self.slot_group.items() if g == group and self.slot_end.get(s, -1) > e.tick]
        for slot in sorted(live):
            if self.slot_rot.get(slot, (0, 0, 0)) != rot:
                self.emit(e, 0x3C64, [slot, ticks, *rot],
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
        bounded = op in (0x72, 0xCE)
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
        anchor = self.actor(e.actor())
        if anchor == D5_ALL:
            anchor = D5_TARGET            # an effect is shown once, on the main target
        off = fx.get("offset")
        if off is None:           # the spawn's own offset: D1C tenths of world units = D5 script units, y down
            off = [f["x"], -f["y"], f["z"]]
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
            self.emit(e, 0x3C18, [slot, anchor, *off, round(spawn["scale"] * 1000), round(step / 100.0 * 1000), 1,
                                  f["start"], f["end"], 0, 0],      # p11 / p12: no D1C source
                      f"show at actor {anchor} + {off} from frame {f['start']} to {f['end'] or 'the model end'}: size "
                      f"{spawn['scale']}, {step / 100.0} frames a tick (the spawn's own window, FUN_710005726c)")
        self.emit(e, 0x3CD8, [slot, 2], "upright billboard (D1C part flag bit 1, FUN_71000c8480)")
        self.out.append((e.tick + life, 0x3C02, [slot], f"{e.event}@{e.offset:#x} effect end: the D1C instance ends "
                         f"after frame {fx['frames']} at speed {spawn['speed']} ({life - 1} ticks, FUN_7100056ee4)"))
        if self.open_cmds:
            self._spawn_group_state(e, slot, f["effect"], self.group_of(f, op))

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
        if op in (0x71, 0xCD) and self.open_cmds and f.get("actor", 0) >= 10000:
            self.drop(e, f"aimed 71: anchor word {f['actor']} aims the effect at the first target; no D5 operand "
                         f"relation established (0 installed executions)")
            return
        # D1CBULK1: a command on a scene actor this converter has no D5 counterpart for is listed, never guessed.
        # D1CHELP1: helpers (6e) and the loop register / self are resolved by the replay (Exec.actor)
        for k in ("actor", "relative_to"):
            if op not in (0x6A, 0x67, 0x66, 0x2C, 0x65, 0x6F, 0x7A, 0xCC, 0x71, 0xCD, 0x72, 0xCE, 0x2D) or k not in f:
                continue
            a = e.actor(k)
            if a is None:
                self.drop(e, f"{k} {f[k]:#x}: no such helper in this task (the VM skips the command)")
                return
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
            self.emit(e, 0x6610, [d5, 0], "no gravity: a D5 scene-made actor falls unless told (SCENECONV5); D1C "
                      "helpers stay where the script puts them")
            self.emit(e, 0x6470, [d5, 0], "no shadow (D5 scene helpers' usual setup)")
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
            self.drop(e, "follow mode kept as state; mode 2 lowers the next caster moves to camera aims")
        elif op == 0x29:
            self.emit(e, 0x3230, [f["ticks"], f["distance"]],
                      "camera distance, same units assumed (0 = battle default in both)")
        elif op == 0x2C:
            self.last_aim = (self.actor(e.actor()), f["y"])
            self.emit(e, 0x3210, [self.actor(e.actor()), f["x"], -f["y"], f["z"], f["ticks"]],
                      "camera aim at actor + offset (D1C y down -> D5 y up)")
        elif op == 0x2A and self.open_cmds:
            # case '*': ticks u16, then x, y, z s16 degrees. FUN_71000d23a8 divides the deltas by the tick count (or
            # by 1 when it is 0) and FUN_71000d1360 adds that step once per tick: a linear turn of the camera state.
            # D5 3260 is the same linear relative turn (camera_rotate_by_delta_rad 0x14043ca80, tween if frames > 0,
            # snap if not) and subtracts the supplied angles (Sorrow scene_camera.md:425), hence the negation.
            ticks = f["ticks"]
            self.emit(e, 0x3260, [ticks if ticks else 1, -f["x"], -f["y"], -f["z"]],
                      f"camera turn by ({f['x']}, {f['y']}, {f['z']}) degrees over {ticks or 1} frames: D5 3260 turns BY "
                      f"and subtracts, so the operands are negated (divide-by-1 when ticks is 0, FUN_71000d23a8)")
        elif op == 0x0C:
            self.emit(e, 0x32A0, [0, f["amplitude"] * self.shake_scale, f["ticks"]],
                      f"shake amplitude {f['amplitude']} x{self.shake_scale} (scale not traced)")
        elif op == 0x65:
            who, rel = self.actor(e.actor()), self.actor(e.actor("relative_to"))
            # D1C script positions are tenths of world units and a D1C panel is 12 world units (unit placement
            # rounds to 12 k + 6); D5 script units are tenths of map units, 12 map units a panel: 1:1.
            args = [who, rel, f["x"], -f["y"], f["z"], f["ticks"], 0]
            if self.body_cmds and f["mode"] == 1:
                # D1CTRIAL3 R3: D1C mode 1 is a jump (FUN_7100047bf4: lands at the map height under x / z, the y operand
                # is the peak); D5 6642 mode 1 is the same arc (target Y = map surface height, apex = the offset's
                # height, up). The y operand is the apex, not a displacement: it is not negated.
                args = [who, rel, f["x"], f["y"], f["z"], f["ticks"], 1]
                self.emit(e, 0x6642, args, f"jump (D1C mode 1): lands at the map height, apex {f['y']} up")
            else:
                self.emit(e, 0x6642, args, "move relative to the actor's base place")
            if self.follow == 2 and who == D5_CASTER:
                self.emit(e, 0x3210, [D5_CASTER, f["x"], 0, f["z"], f["ticks"]],
                          "camera follow (D1C 28 mode 2) as an aim tween along the caster's move")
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
        elif op == 0x6F or (self.open_cmds and op in (0xCC, 0x71, 0xCD, 0x72, 0xCE)):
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
            self.group_tint[g] = tuple(c / 100.0 for c in colour)
            if self.open_cmds:
                self.group_24(e, g, f["ticks"], colour, rot)
            elif self.effects:
                self.drop(e, "effect-group tint: its colour at the spawn (read from the game's table under Unicorn) is in the D5 model's vertex colour")
            else:
                self.drop(e, "effect-group tint for the effect bursts (follows the effect)")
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
