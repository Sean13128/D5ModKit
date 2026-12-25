"""D1CBACK1: the scene commands 23 (release a helper), 79 (shadow byte) and 1b (backdrop gradient), carried behind
`open_cmds` (off by default).

Most tests run a small synthetic script (no private source needed); the last group replays real installed attacks
when the D1C source is present. Each assertion states the relation to the source operand, so a wrong byte order, a
missing clamp or a hide that outlives a reused helper slot fails on its own."""
import os
import struct
from pathlib import Path

import pytest

from d5lib import d1cscene as C

HELPER_VALUE = 10101            # 6e value >= 10000: a copy of actor (value - 10000) = 101 = the caster
H0 = C.HELPER_D5


def make_script(events):
    """events: {event id: [(op, args bytes), ...]} -> d1c script.dat bytes (count, offsets, ids, then the commands)"""
    bodies = []
    for eid, cmds in events.items():
        bodies.append(b"".join(bytes([op, len(a)]) + a for op, a in cmds))
    base = 0
    offs = []
    for b in bodies:
        offs.append(base)
        base += len(b)
    n = len(events)
    return struct.pack(f"<I{n}I{n}I", n, *offs, *events.keys()) + b"".join(bodies)


def wait(t):
    return (0x01, struct.pack("<H", t))


def end():
    return (0x02, b"")


def helper(i, value=HELPER_VALUE):
    return (0x6E, struct.pack("<Hh", i, value))


def release(a):
    return (0x23, struct.pack("<H", a))


def shadow(a, v):
    return (0x79, struct.pack("<HB", a, v))


def back(ticks, *slots):
    """slots: four (R, G, B) triples, TL, TR, BL, BR"""
    return (0x1B, struct.pack("<H", ticks) + bytes(c for s in slots for c in s))


def lower(events, open_cmds=True, skill=5):
    ev = {2000000 + skill: events}
    sc = C.Script(make_script(ev))
    run = C.Run(sc, 2000000 + skill, quadrant=0)
    return C.Lowering({}, {}, open_cmds=open_cmds).run(run)


def cmds(low, cid):
    return [(t, a) for t, c, a, _w in low.out if c == cid]


Z = (0, 0, 0)
IDLE = (64, 64, 128)


# ---------------------------------------------------------------- 23
def test_23_hides_the_helper():
    body = [helper(0x40), wait(5), release(0x40), end()]
    low = lower(body)
    assert cmds(low, 0x6488) == [(6, [H0, 0])]
    assert cmds(low, 0x6410)[0][1][0] == H0           # the same D5 actor the 6e made


def test_23_off_by_default():
    low = lower([helper(0x40), release(0x40), end()], open_cmds=False)
    assert not cmds(low, 0x6488)
    assert any(r["op"].startswith("23") for r in low.ledger())     # still listed as not carried


def test_23_on_a_main_unit_is_not_carried():
    low = lower([release(0x65), end()])
    assert not cmds(low, 0x6488)
    assert any(r["op"].startswith("23") and "not a scene helper" in r["why"] for r in low.ledger())


def test_23_on_a_helper_the_task_never_made_is_listed():
    low = lower([release(0x41), end()])
    assert not cmds(low, 0x6488)
    assert any(r["op"].startswith("23") and "no such helper" in r["why"] for r in low.ledger())


def test_6e_after_23_on_a_reused_slot_is_visible_again():
    """the helper table of a task ends with its task: the D5 actor the first task hid is the lowest free one for the
    helper a later task makes, and that 6e has to show it (a 6410 alone does not undo a 6488 hide)"""
    first = [helper(0x40), release(0x40), end()]
    root = [(0x12, (2000006).to_bytes(3, "little")), wait(3), helper(0x40), wait(2), end()]
    ev = {2000005: root, 2000006: first}
    sc = C.Script(make_script(ev))
    low = C.Lowering({}, {}, open_cmds=True).run(C.Run(sc, 2000005, quadrant=0))
    h = [a for _t, a in cmds(low, 0x6410)]
    assert [x[0] for x in h] == [H0, H0], "the second helper must take the first one's slot for this test to mean anything"
    hide = cmds(low, 0x6488)
    assert hide[0] == (0, [H0, 0])
    assert hide[1][1] == [H0, 1] and hide[1][0] == cmds(low, 0x6410)[1][0]    # shown again at the second 6e's tick
    # order at that tick: the look first, then visible
    at = [c for t, c, a, _w in low.out if t == hide[1][0] and a[:1] == [H0] and c in (0x6410, 0x6488)]
    assert at == [0x6410, 0x6488]


def test_6e_of_a_never_hidden_slot_writes_no_show():
    low = lower([helper(0x40), wait(2), helper(0x41), end()])
    assert not cmds(low, 0x6488)


def test_same_helper_id_made_again_after_23_is_visible():
    """the same D1C id 0x40 made again by the same task is a new helper (the old slot stays busy until the task ends):
    it gets its own D5 actor, which was never hidden"""
    low = lower([helper(0x40), release(0x40), wait(1), helper(0x40), end()])
    made = [a[0] for _t, a in cmds(low, 0x6410)]
    hidden = [a[0] for _t, a in cmds(low, 0x6488) if a[1] == 0]
    assert len(made) == 2 and made[0] != made[1] and hidden == [made[0]]


# ---------------------------------------------------------------- 79
def test_79_values_on_a_helper():
    low = lower([helper(0x40), wait(1), shadow(0x40, 1), wait(1), shadow(0x40, 0), end()])
    assert cmds(low, 0x6470) == [(0, [H0, 0]), (2, [H0, 1]), (4, [H0, 0])]


def test_79_zero_at_the_creation_tick_leaves_one_6470():
    low = lower([helper(0x40), shadow(0x40, 0), end()])
    assert cmds(low, 0x6470) == [(0, [H0, 0])]
    assert any(r["op"].startswith("79") for r in low.ledger())


def test_79_one_at_the_creation_tick_wins():
    low = lower([helper(0x40), shadow(0x40, 1), end()])
    assert cmds(low, 0x6470) == [(0, [H0, 0]), (0, [H0, 1])]       # emitted in the source order: the last one stands


def test_79_other_values_are_listed_not_guessed():
    low = lower([helper(0x40), wait(1), shadow(0x40, 3), end()])
    assert cmds(low, 0x6470) == [(0, [H0, 0])]
    assert any(r["op"].startswith("79") and "only 0 and 1" in r["why"] for r in low.ledger())


def test_79_on_the_caster_is_put_back_at_the_end():
    low = lower([shadow(0x65, 0), wait(10), end()])
    got = cmds(low, 0x6470)
    assert got[0] == (0, [C.D5_CASTER, 0])
    assert got[-1][1] == [C.D5_CASTER, 1] and got[-1][0] >= 10


def test_79_on_the_caster_left_on_needs_no_restore():
    low = lower([shadow(0x65, 0), shadow(0x65, 1), end()])
    assert cmds(low, 0x6470)[-1][1] == [C.D5_CASTER, 1] and len(cmds(low, 0x6470)) == 2


def test_79_off_by_default():
    low = lower([shadow(0x65, 0), end()], open_cmds=False)
    assert not cmds(low, 0x6470)


# ---------------------------------------------------------------- 1b
def test_1b_byte_order_is_r_g_b_in_tl_tr_bl_br_slots():
    """Fiery Burst's 1e0000 / 320000 on the bottom slots is dark red: R first"""
    low = lower([back(7, Z, Z, (0x1E, 0, 0), (0x32, 0, 0)), end()])
    assert cmds(low, 0x2830)[0] == (0, [7, 0, 0, 0, 0, 0, 0, 30, 0, 0, 50, 0, 0])


def test_1b_slots_are_not_permuted():
    low = lower([back(1, (1, 2, 3), (4, 5, 6), (7, 8, 9), (10, 11, 12)), end()])
    assert cmds(low, 0x2830)[0][1] == [1, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]


def test_1b_bytes_are_cut_to_127():
    low = lower([back(1, (200, 128, 127), Z, (255, 0, 126), (129, 1, 0)), end()])
    assert cmds(low, 0x2830)[0][1] == [1, 127, 127, 127, 0, 0, 0, 127, 0, 126, 127, 1, 0]


def test_1b_zero_top_slots_stay_black():
    low = lower([back(1, Z, Z, (16, 96, 0), (16, 96, 0)), end()])      # Red Nova 100, 60, 0 in hex
    assert cmds(low, 0x2830)[0][1][1:7] == [0] * 6


def test_1b_idle_sky_is_the_maps_own_backdrop():
    low = lower([back(12, Z, Z, IDLE, IDLE), end()])
    assert cmds(low, 0x2835) == [(0, [12])] and not cmds(low, 0x2830)


def test_1b_idle_sky_is_compared_before_the_clamp():
    """(64, 64, 128) is the idle sky; (64, 64, 127) is a colour of its own"""
    low = lower([back(12, Z, Z, (64, 64, 127), (64, 64, 127)), end()])
    assert cmds(low, 0x2830) and cmds(low, 0x2830)[0][1][-6:] == [64, 64, 127, 64, 64, 127]


def test_1b_all_zero_is_the_maps_own_backdrop():
    low = lower([back(5, Z, Z, Z, Z), end()])
    assert cmds(low, 0x2835) == [(0, [5])] and not cmds(low, 0x2830)


def test_1b_scene_ends_with_the_maps_own_backdrop():
    low = lower([back(10, Z, Z, (30, 0, 0), (30, 0, 0)), wait(20), end()])
    bd = [(t, c) for t, c, _a, _w in low.out if c in (0x2830, 0x2835)]
    assert [c for _t, c in bd] == [0x2830, 0x2835] and bd[-1][0] >= 20


def test_1b_no_end_restore_when_the_source_restored_it():
    low = lower([back(10, Z, Z, (30, 0, 0), (30, 0, 0)), wait(20), back(5, Z, Z, IDLE, IDLE), end()])
    assert [c for _t, c, _a, _w in low.out if c in (0x2830, 0x2835)] == [0x2830, 0x2835]


def test_1b_no_end_restore_without_a_gradient():
    low = lower([wait(3), end()])
    assert not cmds(low, 0x2835)


def test_1b_off_by_default_is_dropped_with_its_reason():
    low = lower([back(10, Z, Z, (30, 0, 0), (30, 0, 0)), end()], open_cmds=False)
    assert not cmds(low, 0x2830) and not cmds(low, 0x2835)
    assert any(r["op"].startswith("1b") for r in low.ledger())


# ---------------------------------------------------------------- real installed attacks
def _romfs():
    sub = "Disgaea 1 Complete Switch (01004B100AF18000)/extracted/romfs/data"
    near = [str(p / "D5/Disgaea Source") for p in Path(__file__).resolve().parents]    # the job lab: lab/D5/Disgaea Source
    for base in (os.environ.get("D5_D1C_SOURCE"), "/Volumes/Data/Projects/D5/Disgaea Source", *near,
                 *[str(p / "lab/D5/Disgaea Source") for p in Path(__file__).resolve().parents]):
        if base and (Path(base) / sub / "script.dat").is_file():
            return Path(base) / sub
    return None


ROMFS = _romfs()
real = pytest.mark.skipif(ROMFS is None, reason="private D1C source not present")
FX = {i: dict(d5=5000 + i, frames=60, offset=None) for i in range(400)}
# Dark Conjuration, Judgment, Gordon Blitz, Golem Dunk, Red Nova, Fiery Burst
RECORD = {3011: "Dark Conjuration", 2581: "Judgment", 1033: "Gordon Blitz", 2021: "Golem Dunk", 3723: "Red Nova",
          3804: "Fiery Burst"}


@pytest.fixture(scope="module")
def sc():
    return C.Script((ROMFS / "script.dat").read_bytes())


def real_ops(run, op):
    return [e for e in run.ops() if e.op == op and e.event not in (C.D1C_SETUP, C.D1C_CLEANUP)]


@real
@pytest.mark.parametrize("skill", sorted(RECORD))
def test_real_attack_counts_and_operands(sc, skill):
    run = C.Run(sc, sc.resolve(skill, 0), quadrant=0, ready_poll=4, vars={C.SLOT_PRESENT: 1})
    low = C.Lowering({}, {}, effects=FX, open_cmds=True).run(run)
    # 1b: every execution is a 2830 / 2835 whose operands follow the source bytes
    srcs = real_ops(run, 0x1B)
    got = [(t, c, a) for t, c, a, w in low.out if c in (0x2830, 0x2835) and " backdrop:" in w]
    assert len(got) == len(srcs)
    for e, (t, c, a) in zip(srcs, got):
        s = e.fields["slots"]
        if not any(any(x) for x in s) or (s[2] == s[3] == IDLE):
            assert (c, a) == (0x2835, [e.fields["ticks"]])
        else:
            assert (c, a) == (0x2830, [e.fields["ticks"], *[min(127, b) for x in s for b in x]])
    if any(c == 0x2830 for _t, c, _a in got):
        assert [c for _t, c, _a, _w in low.out if c in (0x2830, 0x2835)][-1] == 0x2835
    # 23 / 79: the executions are either carried or listed
    for op, name in ((0x23, "23"), (0x79, "79")):
        listed = sum(r["count"] for r in low.ledger() if r["op"].startswith(name) and r["event"] not in (C.D1C_SETUP, C.D1C_CLEANUP))
        carried = sum(1 for _t, c, _a, w in low.out if " op" + name + ":" in w and c in (0x6488, 0x6470))
        assert carried + listed == len(real_ops(run, op))


def _real_2830(sc, skill):
    run = C.Run(sc, sc.resolve(skill, 0), quadrant=0, ready_poll=4, vars={C.SLOT_PRESENT: 1})
    low = C.Lowering({}, {}, effects=FX, open_cmds=True).run(run)
    return [a for _t, c, a, _w in low.out if c == 0x2830]


@real
def test_real_fiery_burst_is_dark_red(sc):
    """source frames: 1e0000 over 320000 shows dark red, so byte 0 is R"""
    assert _real_2830(sc, 3804) == [[90, 30, 0, 0, 30, 0, 0, 50, 0, 0, 50, 0, 0]]


@real
def test_real_red_nova_is_brown_orange_on_a_black_top(sc):
    """source frames: 100, 60, 0 on both bottom slots is brown-orange; the zero top slots stay black"""
    assert _real_2830(sc, 3723) == [[60, 0, 0, 0, 0, 0, 0, 100, 60, 0, 100, 60, 0]]
