"""D1CREBUILD15 (round 15, item 2a): option cast_spawn. A spawn anchored on actor 0xD2 (Quadra Nosedive's four explosions) lands on the first target."""
from tests.test_d1crebuild2 import cmds, lower, spawn6f
from tests.test_d1cscene_backdrop import wait, end
from d5lib import d1cscene as C

ROUND7 = dict(new_cmds=True, body_cmds=True, round6=True, round7=True)


def test_cast_place_spawn_is_anchored_on_the_target():
    body = [spawn6f(1, anchor=C.CAST_PLACE), wait(2), end()]
    off = lower(body, **ROUND7)
    on = lower(body, cast_spawn=True, **ROUND7)
    assert not cmds(off, 0x3C10) and cmds(on, 0x3C10)[0][1][1] == C.D5_TARGET
