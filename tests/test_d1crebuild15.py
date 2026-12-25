"""D1CREBUILD15 (round 15): option slot_overflow (item 1, Fiery Column)."""
import struct

from tests.test_d1crebuild2 import cmds, lower, spawn6f, CASTER
from tests.test_d1cscene_backdrop import wait, end
from d5lib import d1cscene as C

ROUND7 = dict(new_cmds=True, body_cmds=True, round6=True, round7=True)


def many(n):
    return [spawn6f(1) for _ in range(n)] + [wait(2), end()]


def test_thirty_spawns_leave_two_out_without_the_overflow_pool():
    low = lower(many(30), **ROUND7)
    assert len(cmds(low, 0x3C10)) == 28 and sum(r[0] for r in low.dropped.values()) == 2


def test_overflow_pool_takes_the_spawns_the_first_pool_cannot():
    low = lower(many(30), slot_overflow=True, **ROUND7)
    slots = [a[0] for _t, a in cmds(low, 0x3C10)]
    assert len(slots) == 30 and not low.dropped
    assert len(set(slots)) == 30 and max(slots) == 129 and min(slots) == 100


def test_overflow_pool_stays_unused_when_the_first_pool_is_enough():
    low = lower(many(5), slot_overflow=True, **ROUND7)
    assert max(a[0] for _t, a in cmds(low, 0x3C10)) < 128
