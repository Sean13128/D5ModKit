"""D1CREBUILD12 (round 12): the quarter turn the converter adds to an absolute camera yaw (op 2e) runs the other way when the quadrant is the D5 facing itself.

Live (telemetry of Holy Lightning at +x): D5 view azimuth = 45 + the 3268 yaw operand, the caster's direction is 90 per facing, so the operand has to RISE 90 per facing for the view to turn
with the caster. With the old quadrant (4 - facing) the term +90 q did that; with quadrant = facing it has to be -90 q (option facing_quadrant). Same view as the old body, written in [-180, 180)."""
from tests.test_d1crebuild2 import cmds, lower, op2e
from tests.test_d1cscene_backdrop import end, wait

ROUND7 = dict(new_cmds=True, body_cmds=True, round6=True, round7=True)


def yaw(quadrant_of_run, **kw):
    import struct
    from d5lib import d1cscene as C
    from tests.test_d1crebuild2 import FX, make_script
    sc = C.Script(make_script({2000005: [op2e(0, -29, 135, 0), wait(1), end()]}))
    run = C.Run(sc, 2000005, quadrant=quadrant_of_run)
    low = C.Lowering({}, {}, open_cmds=True, effects=FX, **{**ROUND7, **kw}).run(run)
    return [a[2] for _t, a in cmds(low, 0x3268)][0]


def test_old_quadrant_adds_90_per_quarter():
    assert [yaw(q) for q in (0, 1, 2, 3)] == [90, 0, -90, -180]          # rounds 4 to 9: quadrant 4 - facing, so facing 0, 3, 2, 1 -> 90 .. rises with the facing


def test_facing_quadrant_gives_the_same_view_per_facing():
    # facing f = quadrant f: the operand modulo 360 equals the old body of the same facing (old quadrant (4 - f) % 4)
    for f in range(4):
        assert (yaw(f, facing_quadrant=True) - yaw((4 - f) % 4)) % 360 == 0


def test_facing_quadrant_is_written_in_minus_180_to_180():
    assert all(-180 <= yaw(f, facing_quadrant=True) < 180 for f in range(4))


def test_option_off_changes_nothing():
    assert [yaw(q) for q in range(4)] == [yaw(q, facing_quadrant=False) for q in range(4)]
