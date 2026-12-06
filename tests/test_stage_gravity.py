"""SCENECONV5: world objects fall (world_obj_pre_step 0x1402e62c0) unless cmd_6610 sets their gravity to 0.

Seen live (LIVESPECPROOF2 gi-cloud-probe.csv): Gigantic's helper 1001 (6410 mode 5, sprite 9100), lifted 66 map units
by 6642 with no 6610, fell at 0.16 / frame^2 (+0x2c) and was on the ground ~30 frames later, carrying the clouds
attached to it. The scene start 12000012 sets the units' gravity to 0 (6610 3603, 0 / 6610 10000, 0)."""
from d5lib import choreo, script, stage


def _sim(code):
    ev = {1: script.Event(1, [script.Ins(c, list(a)) for c, a in code] + [script.Ins(0x0108)])}
    return stage.StageSim(choreo.simulate(ev, 1), stage.Setup())


LIFT = [(0x6410, (1001, 59100)), (0x6642, (1001, 3600, 0, 660, 0, 0, 0))]


def test_lifted_helper_falls_to_the_ground():
    ss = _sim(LIFT + [(choreo.WAIT, (60,))])
    y = [float(ss.at(t).actors[1001].pos[1]) for t in range(0, 61)]
    assert max(y) > 640                                  # it was put up there
    land = next(t for t, v in enumerate(y) if t > 2 and v == 0.0)
    assert 26 <= land <= 32                              # sqrt(2 x 66 / 0.163) = 28.5 frames
    assert y[-1] == 0.0


def test_6610_zero_keeps_it_up():
    ss = _sim(LIFT[:1] + [(0x6610, (1001, 0))] + LIFT[1:] + [(choreo.WAIT, (60,))])
    assert float(ss.at(60).actors[1001].pos[1]) == 660.0


def test_attached_slot_rides_down_with_it():
    code = [(0x3c00, (0, 100)), (0x3c18, (0, 3600, 0, 0, 0, 1000, 0, -1, 37, 37, 0, 0))] + LIFT[:1] + \
           [(0x6642, (1001, 11001, 0, 0, 0, 0, 0)), (0x6c04, (7000, 1001)), LIFT[1], (choreo.WAIT, (60,))]
    ss = _sim(code)
    st = ss.at(3)
    assert st.slot_world(st.slots[0])[1] > 600
    st = ss.at(60)
    assert abs(st.slot_world(st.slots[0])[1]) < 1.0


def test_units_hang_and_minus_restores_the_default():
    up = [(0x6642, (3600, 3600, 0, 600, 0, 0, 0))]
    ss = _sim(up + [(choreo.WAIT, (40,))])
    assert float(ss.at(40).actors[choreo.TARGET].pos[1]) == 600.0      # units: 0 in a scene (12000012)
    ss = _sim(up + [(0x6610, (10000, 65526)), (choreo.WAIT, (40,))])   # 12000011: 6610 10000, -10
    assert float(ss.at(40).actors[choreo.TARGET].pos[1]) == 0.0


def test_switch_off_gives_the_old_preview(monkeypatch):
    monkeypatch.setattr(stage, "GRAVITY_ON", False)
    assert float(_sim(LIFT + [(choreo.WAIT, (60,))]).at(60).actors[1001].pos[1]) == 660.0
