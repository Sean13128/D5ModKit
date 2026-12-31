"""D4 5020 (scene tint r, g, b, frames) is kept as D5 5020 and simulated as a layer of its own beside 2820."""
from d5lib import choreo, script, stage


def _sim(code):
    ev = {1: script.Event(1, [script.Ins(c, list(a)) for c, a in code] + [script.Ins(0x0108)])}
    return stage.StageSim(choreo.simulate(ev, 1), stage.Setup())


def _tint(ss, t):
    return [round(float(v), 4) for v in ss.at(t).screen.scene_tint.get()]


def test_5020_is_registered_and_simulated():
    assert stage._HANDLERS[0x5020] is stage._h_scene_tint
    assert 0x5020 in stage.SIMULATED


def test_tint_ramps_over_frames_and_ends_neutral():
    ss = _sim([(0x5020, (30, 40, 50, 10)), (choreo.WAIT, (20,)), (0x5020, (100, 100, 100, 0)), (choreo.WAIT, (5,))])
    assert all(0.3 < v < 1.0 for v in _tint(ss, 5)[:1])                         # a ramp, not a jump
    assert _tint(ss, 10) == [0.3, 0.4, 0.5]
    assert _tint(ss, 19) == [0.3, 0.4, 0.5]
    assert _tint(ss, 22) == [1.0, 1.0, 1.0]                                   # frames 0: at once


def test_frames_zero_sets_at_once():
    ss = _sim([(0x5020, (150, 100, 20, 0)), (choreo.WAIT, (3,))])
    assert _tint(ss, 1) == [1.5, 1.0, 0.2]


def test_5020_does_not_touch_the_2820_layer():
    ss = _sim([(0x2820, (30, 30, 30, 100, 0)), (0x5020, (80, 80, 80, 0)), (choreo.WAIT, (3,))])
    st = ss.at(2)
    assert [round(float(v), 4) for v in st.screen.map_color.get()] == [0.3, 0.3, 0.3, 1.0]
    assert [round(float(v), 4) for v in st.screen.scene_tint.get()] == [0.8, 0.8, 0.8]
