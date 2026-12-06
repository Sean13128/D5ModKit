"""D1CTRIAL3: converter rules R1-R4 for D1C scenes, on real script bytes (private D1C source; skipped elsewhere).

Each test replays an installed attack through d5lib.d1cscene and checks the emitted D5 operand against the relation
derived from the source operand (not a recorded constant). `body_cmds` does not exist on d1ccmd1 (TypeError), which is
the negative control; with it False the output is what d1ccmd1 wrote."""
from pathlib import Path

import pytest

from d5lib import d1cscene as C

ROMFS = Path("/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 1 Complete Switch (01004B100AF18000)/extracted/romfs/data")
pytestmark = pytest.mark.skipif(not (ROMFS / "script.dat").is_file(), reason="private D1C source not present")

FX = {i: dict(d5=5000 + i, frames=60, offset=None) for i in range(400)}
MEGATON, DUNK, SMASH, ARIGATO = 2134, 2021, 2024, 2204


@pytest.fixture(scope="module")
def sc():
    return C.Script((ROMFS / "script.dat").read_bytes())


def replay(sc, skill, quadrant=0):
    return C.Run(sc, sc.resolve(skill, 0), quadrant=quadrant, ready_poll=4, vars={C.SLOT_PRESENT: 1})


def lower(sc, skill, body, quadrant=0):
    run = replay(sc, skill, quadrant)
    kw = {"body_cmds": body} if body else {}
    return run, C.Lowering({}, {}, effects=FX, **kw).run(run)


def src(run, op, **match):
    return [e for e in run.ops() if e.op == op and e.event not in (C.D1C_SETUP, C.D1C_CLEANUP)
            and all(e.fields.get(k) == v for k, v in match.items())]


def rows(low, e):
    head = f"{e.event}@{e.offset:#x} "
    return [(t, c, a) for t, c, a, w in low.out if w.startswith(head)]


def test_negative_control_old_code_has_no_option(sc):
    """the option is new: without it the four commands are dropped as in d1ccmd1"""
    run, low = lower(sc, MEGATON, False)
    assert not [c for _t, c, _a, _w in low.out if c == 0x6560]
    for e in src(run, 0x67, state=6):
        assert not rows(low, e)
    assert any(r["op"].startswith("67") for r in low.ledger())


def test_r1_state_table():
    """every state of the base table (FUN_71000463ac) -> base / 10; weapon term only for states != 8, 12"""
    base = [1000, 1010, 1020, 1030, 1500, 1060, 1070, 1080, 1090, 1050, 1610, 1620, 2670]
    for s, b in enumerate(base):
        assert C.state_motion(s) == b // 10
    assert C.state_motion(13) is None
    assert C.state_motion(3, weapon=2) == (1030 + 1000) // 10
    assert C.state_motion(8, weapon=2) == 1090 // 10 and C.state_motion(12, weapon=2) == 2670 // 10
    assert C.state_motion(4, weapon=2) == (1500 + 1000 + 20) // 10
    assert C.STATE_MOTION == {0: 100, 5: 106}          # the states d1ccmd1 carried are unchanged


def test_r1_megaton_crush_raises_the_hand(sc):
    """Megaton Crush t32 `67 caster state 6` -> motion 1071 on the caster (it was dropped)"""
    run, low = lower(sc, MEGATON, True)
    es = src(run, 0x67, state=6)
    assert es
    for e in es:
        a = e.actor()
        assert (e.tick, 0x6510, [low.actor(a), C.state_motion(6), 20]) in rows(low, e)
        assert C.state_motion(6) == 107


def test_r4_golem_dunk_freezes_and_resumes(sc):
    """Golem Dunk: c8 sub 4 value 101 (= caster) -> 6560 [caster, 0]; c8 sub 5 -> 6560 [actor, 1] for all"""
    run, low = lower(sc, DUNK, True)
    freezes = src(run, 0xC8, sub=4)
    resumes = src(run, 0xC8, sub=5)
    assert freezes and resumes
    for e in freezes:
        assert e.fields["value"] == 101 and (e.tick, 0x6560, [C.D5_CASTER, 0]) in rows(low, e)
    for e in resumes:
        assert (e.tick, 0x6560, [C.D5_CASTER, 1]) in rows(low, e)
    assert not [r for r in low.ledger() if r["op"].startswith("c8 system sub 0x4")]


def test_r4_frozen_actor_thaws_before_a_new_motion(sc):
    """D1C 66 / 6a set the speed back to 100 %: a 6560 [a, 1] precedes the motion on a frozen actor"""
    for skill in (DUNK, 1033):
        run, low = lower(sc, skill, True)
        stopped, seen = set(), 0
        for t, c, a, _w in low.out:
            if c == 0x6560:
                (stopped.add if a[1] == 0 else stopped.discard)(a[0])
            elif c in (0x6510, 0x6500) and a[0] in stopped:
                raise AssertionError(f"{skill}: motion {c:#x} on frozen actor {a[0]} at {t}")
            seen += c == 0x6560
        assert seen


def test_r3_golem_smash_jump_is_not_negated(sc):
    """65 mode 1: D5 6642 mode 1, y operand = the apex as given (the straight move negated it: 60 units down)"""
    run, low = lower(sc, SMASH, True)
    jumps = src(run, 0x65, mode=1)
    assert jumps
    for e in jumps:
        f = e.fields
        who, rel = low.actor(e.actor()), low.actor(e.actor("relative_to"))
        assert (e.tick, 0x6642, [who, rel, f["x"], f["y"], f["z"], f["ticks"], 1]) in rows(low, e)
    for e in src(run, 0x65, mode=0):
        f = e.fields
        who, rel = low.actor(e.actor()), low.actor(e.actor("relative_to"))
        assert (e.tick, 0x6642, [who, rel, f["x"], -f["y"], f["z"], f["ticks"], 0]) in rows(low, e)


def test_r2_gravity_reaches_6610(sc):
    """2d actor v -> 6610 [actor, v] (same field, same negative = 0.163 rule)"""
    for skill in (SMASH, ARIGATO):
        run, low = lower(sc, skill, True)
        es = src(run, 0x2D)
        assert es
        for e in es:
            assert (e.tick, 0x6610, [low.actor(e.actor()), e.fields["value"]]) in rows(low, e)


def test_r2_scene_end_restores_default_gravity(sc):
    """Spinning Slash ends its caster at gravity 0: a final 6610 [caster, -100] puts the default back"""
    run, low = lower(sc, 2131, True)
    last = [(t, a) for t, c, a, _w in low.out if c == 0x6610 and a[0] == C.D5_CASTER]
    assert any(a[1] == 0 for _t, a in last)
    assert last[-1][1] == [C.D5_CASTER, -100]
    assert last[-1][0] >= run.length - 1


def test_d1cfollow1_golem_dunk_reaims_floor_after_mode_change(sc):
    """D1CFOLLOW1: Golem Dunk `28 mode 3` at t425 after the t333 high aim -> a 3210 with y 0 between t425 and t444"""
    run, low = lower(sc, DUNK, True)
    aims = [(t, a) for t, c, a, _w in low.out if c == 0x3210 and 425 <= t <= 444]
    assert aims and all(a[2] == 0 for _t, a in aims)
    assert aims[0][1][0] == next(a[0] for t, c, a, _w in low.out if c == 0x3210 and t == 333)
