"""D1CREBUILD14 (round 14, item 3): option black_sky. A 1b whose four corners are all zero while c8 0c 5 / 6 is on draws nothing over the backdrop (Chaos Plasma 29087 / 29106:
backdrop 6 at tick 0, the zero 1b at 148; round 13 took the 1b for "the map's own sky" and the green map sky came back at tick ~152, Disgaea 1 keeps it black until the flash)."""
import struct

from tests.test_d1crebuild2 import cmds, lower
from tests.test_d1cscene_backdrop import back, end, wait

ROUND7 = dict(new_cmds=True, body_cmds=True, round6=True, round7=True)


def sky_scene():
    return [(0xC8, struct.pack("<HBBB", 12, 6, 0, 0)), wait(5), back(10, (0, 0, 0), (0, 0, 0), (0, 0, 0), (0, 0, 0)), wait(5), end()]


def test_zero_gradient_over_backdrop_6_keeps_the_black_sky():
    on = lower(sky_scene(), black_sky=True, **ROUND7)
    off = lower(sky_scene(), **ROUND7)
    assert [a for _t, a in cmds(off, 0x2835) if a == [10]] and not [a for _t, a in cmds(on, 0x2835) if a == [10]]


def test_zero_gradient_without_a_backdrop_is_still_the_maps_own():
    body = [back(10, (0, 0, 0), (0, 0, 0), (0, 0, 0), (0, 0, 0)), wait(5), end()]
    assert [a for _t, a in cmds(lower(body, black_sky=True, **ROUND7), 0x2835) if a == [10]]
