"""D1CREBUILD14 (round 14, item 1): options group_tween and the raw 3c64 turn (flat_attached), off by default (bytes as before).

group_tween: a 24 turn that is still running when an instance spawns into the group gives the instance the group's angle NOW and the rest of the tween
  (Hero Slash 29113: group turn z 90 then to -1440 over 360 ticks; the instances spawned at once at the TARGET, four whole turns = flat rings).
raw turn (flat_attached, per attack through the builder's --d1c-raw-turn-only): 3c64 writes the D1C angles unchanged (Ice Magic 29123, Galactic Power 29114).
raw_node (d1ceffects.to_d5): the node x / z turns of an effect model are written unchanged (an experiment; the pictures could not tell the two apart, see out/pictures/round14/ice_signs.png)."""
import struct

from d5lib import d1cscene as C
from tests.test_d1clive1 import colour24
from tests.test_d1crebuild2 import cmds, lower, spawn6f
from tests.test_d1cscene_backdrop import end, wait

ROUND7 = dict(new_cmds=True, body_cmds=True, round6=True, round7=True)


def turn24(group, ticks, x, y, z):
    return (0x24, struct.pack("<HHBBBBhhh", group, ticks, 100, 100, 100, 100, x, y, z))


def ring_scene():
    return [turn24(2, 0, 0, 0, 90), turn24(2, 360, 0, 0, -1440), wait(10), spawn6f(2), wait(5), end()]


def test_an_instance_spawned_during_a_turn_starts_at_the_group_angle_now():
    t = cmds(lower(ring_scene(), group_tween=True, **ROUND7), 0x3C64)
    snap, run = t[0][1], t[1][1]
    assert snap[1] == 0 and snap[4] == round(90 + (-1440 - 90) * 11 / 360) * -1       # converter mirror (round 5) still applies: z negated
    assert run[1] == 360 - 11 and run[4] == 1440                                       # the rest of the tween, to the target (negated)


def test_without_the_option_it_spawns_at_the_target_at_once():
    t = cmds(lower(ring_scene(), **ROUND7), 0x3C64)
    assert t[0][1][1] == 0 and t[0][1][4] == 1440 and len(t) == 1


def test_a_finished_turn_is_a_plain_snap_with_the_option_too():
    body = [turn24(2, 5, 0, 0, 90), wait(10), spawn6f(2), wait(5), end()]
    assert cmds(lower(body, group_tween=True, **ROUND7), 0x3C64) == cmds(lower(body, **ROUND7), 0x3C64)


def test_a_group_that_only_changes_colour_is_not_turned():
    body = [colour24(1, 0, 100, 100, 100, 100), spawn6f(1), wait(10), colour24(1, 20, 100, 100, 100, 50), wait(30), end()]
    assert cmds(lower(body, group_tween=True, **ROUND7), 0x3C64) == []


def test_flat_attached_writes_the_angles_unchanged():
    body = [turn24(2, 0, -210, 0, 45), spawn6f(2), wait(5), end()]
    assert cmds(lower(body, **ROUND7), 0x3C64)[0][1][2:] == [210, 0, -45]
    assert cmds(lower(body, flat_attached=True, **ROUND7), 0x3C64)[0][1][2:] == [-210, 0, 45]
