"""D1CBULK1: the game's control-key clock (flag 3 = conditional loop) on real bytes, the D1C readiness poll that
releases it (lowered to cmd_6540), and the D1C condition / compare codes of VM case 7.

Needs the private D1C source and the staged Thursday pack; skipped elsewhere."""
from pathlib import Path

import pytest

from d5lib import anm, d1cscene

ROMFS = Path("/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 1 Complete Switch (01004B100AF18000)/extracted/romfs/data")
BANK = Path("/Volumes/Data/Projects/D5/Builds/QUESTNAMES1-20261127/mods/D1C_Unique_2200/files/Anime/ANM_HI_JP.dat/anm00853.lzs")
pytestmark = pytest.mark.skipif(not (ROMFS / "script.dat").is_file() or not BANK.is_file(),
                                reason="private D1C source / staged Thursday pack not present")


def controls(aid):
    for b in anm.load(str(BANK)).blocks:
        for a in b.animations:
            if a.id == aid:
                return anm.animation_info(b, a)["control"]


def test_thursday_1501_is_a_conditional_loop_on_real_bytes():
    ctl = controls(1501)
    assert ctl == [(15, 1), (24, 3), (35, 5)]
    # unreleased: 0..24, then 15..24 for good (anm_actor_advance 0x1402f4f70: key 3 and +0x39 == 0 seeks to key 1)
    times = [anm.control_clock(ctl, n)[0] for n in range(200)]
    assert times[:25] == list(range(25)) and set(times[25:]) == set(range(15, 25))
    assert times[25] == 15 and times[34] == 24 and times[35] == 15
    # released at step 160 (time 20): goes on at the next flag-3 key (time 24, step 164) and holds at the end (35)
    t, held = anm.control_clock(ctl, 180, releases=[160])
    assert t == 35 and held == 180 - 175


def test_negative_control_old_kit_rule_runs_out():
    """the kit's old reading (loop only on flag 2) leaves 1501 at its end: the new clock is what loops"""
    ctl = controls(1501)
    old = [(t, c if c != 3 else 0) for t, c in ctl]        # flag 3 ignored, as animation_info()['loop'] did
    assert anm.control_clock(old, 100)[0] == 35
    assert anm.control_clock(ctl, 100)[0] != 35


def test_flag2_idle_loops_with_period_end_plus_one():
    ctl = controls(1001)
    assert ctl == [(0, 1), (211, 2)]
    assert [anm.control_clock(ctl, n)[0] for n in (210, 211, 212, 213)] == [210, 211, 0, 1]


def test_robo_attack_poll_releases_1501_and_lowers_to_6540():
    sc = d1cscene.Script((ROMFS / "script.dat").read_bytes())
    ctl = controls(1501)
    run = d1cscene.Run(sc, 2002201, quadrant=1, anim=lambda a, pose: ctl if pose == 1501 else None)
    assert [(t, p, c) for t, _a, p, c in run.releases] == [(241, 1501, 3)]
    low = d1cscene.Lowering({}, {}).run(run)
    assert [(t, c, a) for t, c, a, _ in low.out if c == 0x6540] == [(241, 0x6540, [1256])]
    # without the clock the fixture rule still applies (the Unicorn-trace tests use it)
    fix = d1cscene.Run(sc, 2002201, quadrant=1)
    assert not fix.releases and not [c for _t, c, _a, _w in d1cscene.Lowering({}, {}).run(fix).out if c == 0x6540]


def test_condition_connectives_and_compare_codes():
    # two terms joined by 0x15 (or): $eb29 == 0 or $eb29 == 1 (D1C 2002021 @0x5c5f0), then the nested command
    args = bytes.fromhex("020129eb0a000000150129eb0a000100cb06650008070000")
    terms, inner, conns = d1cscene.condition(args)
    assert terms == [(1, 0xEB29, 0x0A, 0, 0), (1, 0xEB29, 0x0A, 0, 1)] and conns == [0x15] and args[inner] == 0xCB
    assert d1cscene.condition_true([False, True], [0x15]) and not d1cscene.condition_true([False, True], [0x14])
    c = d1cscene.Run.compare
    assert c(1, 0x0B, 2) and c(2, 0x0C, 1) and c(1, 0x0F, 2) and not c(1, 0x0F, 1) and c(2, 0x0E, 2)


@pytest.mark.parametrize("skill,shares", [(2202, [10] * 10), (2223, [16, 16, 17, 17, 17, 17]), (2201, [100])])
def test_damage_numbers_become_d5_shares(skill, shares):
    """78 a, 0x64+n shows total/n (VM case 0x78; the rest on the last displays): D5 7220 shares adding to 100 %,
    then exactly one finalizer after the last share"""
    sc = d1cscene.Script((ROMFS / "script.dat").read_bytes())
    run = d1cscene.Run(sc, sc.resolve(skill, 0), vars={d1cscene.SLOT_PRESENT: 1})
    low = d1cscene.Lowering({}, {}).run(run)
    hits = [(t, a) for t, c, a, _ in low.out if c == 0x7220]
    fins = [t for t, c, a, _ in low.out if c == 0x7228]
    assert [a[2] for _t, a in hits] == shares and all(a[:2] == [3603, 3603] for _t, a in hits)
    assert len(fins) == 1 and fins[0] > hits[-1][0]


def test_negative_control_without_the_target_slot_no_damage_reaches_the_target():
    """Chaos Force deals its damage inside the slot-0 block: with no target present the replay finds none"""
    sc = d1cscene.Script((ROMFS / "script.dat").read_bytes())
    run = d1cscene.Run(sc, sc.resolve(2183, 0))
    assert not [c for _t, c, _a, _w in d1cscene.Lowering({}, {}).run(run).out if c == 0x7220]
