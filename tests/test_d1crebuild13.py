"""D1CREBUILD13 (round 13): a camera that follows the caster (op 28 mode 2) goes where the caster goes when the caster moves relative to ANOTHER unit.

Ice Magic 29123: the scene follows the caster, lifts it 600 up, then moves it (op 65) relative_to 0xd2 (the attack area's first cell, work +0x16c / +0x170 = x, z, FUN_71000af784)
to the target's place; at tick 227 the follow ends (mode 1 = -1: no more aim updates), so the camera stays on the target. The converter dropped those moves (no D5 counterpart for 0xd2)
and wrote the follow aim along the caster's own moves only: the picture stayed 600 up (live camera target y -73). Options cast_place (0xd2 = the first target) and follow_target
(the aim goes to the move's end place); both off by default (bytes as before)."""
from d5lib import d1cscene as C
from tests.test_d1crebuild2 import CASTER, cmds, lower, move
from tests.test_d1cscene_backdrop import end, wait

ROUND7 = dict(new_cmds=True, body_cmds=True, round6=True, round7=True)
CAST_PLACE = 0xD2


def scene(rel):
    return [(0x28, bytes([2])), move(0x65, CASTER, rel, 0, 40, 40, 100), wait(2), end()]


def test_a_move_relative_to_the_cast_place_is_dropped_without_the_options():
    low = lower(scene(CAST_PLACE), **ROUND7)
    assert cmds(low, 0x6642) == [] and cmds(low, 0x3210) == []


def test_cast_place_makes_it_a_move_to_the_first_target():
    mv = cmds(lower(scene(CAST_PLACE), cast_place=True, **ROUND7), 0x6642)
    assert mv and mv[0][1][:2] == [C.D5_CASTER, C.D5_TARGET] and mv[0][1][5] == 100


def test_follow_target_aims_at_the_place_the_move_goes_to():
    low = lower(scene(CAST_PLACE), cast_place=True, follow_target=True, **ROUND7)
    aim = cmds(low, 0x3210)
    assert aim and aim[0][1] == [C.D5_TARGET, 0, -40, 40, 100]          # target + the move's offset (D1C y down), over the move's ticks


def test_follow_target_alone_does_nothing_for_a_dropped_move():
    assert cmds(lower(scene(CAST_PLACE), follow_target=True, **ROUND7), 0x3210) == []


def test_a_move_relative_to_itself_keeps_the_caster_aim():
    body = [(0x28, bytes([2])), move(0x65, CASTER, CASTER, 0, -600, 0, 100), wait(2), end()]
    assert cmds(lower(body, follow_target=True, **ROUND7), 0x3210) == cmds(lower(body, **ROUND7), 0x3210)


def test_a_move_relative_to_the_target_is_followed_too():
    on = cmds(lower(scene(C.TARGET), follow_target=True, **ROUND7), 0x3210)
    off = cmds(lower(scene(C.TARGET), **ROUND7), 0x3210)
    assert on and on[0][1][0] == C.D5_TARGET and off and off[0][1][0] == C.D5_CASTER
