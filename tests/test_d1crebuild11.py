"""D1CREBUILD11 (round 11): a camera that follows a unit (op 28 mode 2) follows its height too.

D1C: FUN_7100022a98 aims the camera at the followed unit's live x, y, z every frame while DAT_7100461828 (op 28's mode) is not 0 / -1.
D5: 3210 on a plain unit id is the base place plus the offset, so the aim written along the caster's move has to carry the move's height.
The converter wrote 0 (Psionic Wave: the golem jumps 600 up, the picture stays on the floor). Option follow_height, off by default (bytes as before)."""
import struct

from d5lib import d1cscene as C
from tests.test_d1crebuild2 import CASTER, cmds, lower, move
from tests.test_d1cscene_backdrop import end, wait

ROUND7 = dict(new_cmds=True, body_cmds=True, round6=True, round7=True)


def follow_scene(mode=0):
    return [(0x28, bytes([2])), move(0x65, CASTER, CASTER, 0, -600, -20, 100, mode), wait(2), end()]


def aims(body, **kw):
    return [a for _t, a in cmds(lower(body, **{**ROUND7, **kw}), 0x3210)]


def test_follow_aim_carries_the_height_with_the_option():
    a = aims(follow_scene(), follow_height=True)
    assert a and a[0][2] == 600 and a[0][4] == 100           # up 600 (D1C y is down) over the move's 100 frames


def test_follow_aim_is_on_the_floor_without_the_option():
    a = aims(follow_scene())
    assert a and a[0][2] == 0                                  # rounds 4 to 10


def test_option_changes_only_the_aim_height():
    off, on = lower(follow_scene(), **ROUND7).out, lower(follow_scene(), follow_height=True, **ROUND7).out
    assert len(off) == len(on)
    diff = [(a, b) for a, b in zip(off, on) if a != b]
    assert diff and all(a[1] == 0x3210 and a[2][:2] == b[2][:2] and a[2][3:] == b[2][3:] for a, b in diff)


def test_a_jump_is_left_as_it_was():
    assert aims(follow_scene(mode=1), follow_height=True) == aims(follow_scene(mode=1))
