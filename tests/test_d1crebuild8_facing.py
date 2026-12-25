"""D1CREBUILD8, after Sean's recording: the stage and the forest follow the facing of the body, like the scene's own camera turn and Disgaea 1's turn of op 70's block
(FUN_7100098370 case 'p': the task's facing angle 0 / 90 / 180 / -90 turns (x, z) to (x, z) / (z, -x) / (-x, -z) / (-z, x), the same as the camera aim offset, case ',').
Synthetic scripts and pictures only. Round 8's first build turned none of them (the bodies of the other three facings showed the wall on the wrong side); every test here
fails on that build (d5lib at 79a8ae3: no `turn`, no `quarter`) and on ce8a129."""
import struct

import numpy as np
from PIL import Image

from d5lib import d1cscene as C
from d5lib import d1cstage as S
from tests.test_d1cscene_backdrop import make_script, wait, end
from tests.test_d1crebuild2 import c8, cmds, FX
from tests.test_d1crebuild8 import TOP, SIDE, PROFILE_B, heights, op70

D1C_RULE = {0: lambda x, z: (x, z), 90: lambda x, z: (z, -x), 180: lambda x, z: (-x, -z), -90: lambda x, z: (-z, x)}      # FUN_7100098370 case 'p'


def test_the_turn_is_disgaea_1s_rule_for_the_facing_angle():
    p = np.array([[30.0, -5.0, 7.0]])
    for quarter, angle in ((0, 0), (1, 90), (2, 180), (3, -90)):
        x, z = D1C_RULE[angle](30.0, 7.0)
        assert np.allclose(S.turn(p, quarter), [[x, -5.0, z]])
    assert np.allclose(S.turn(p, 4), p)


def test_quarter_zero_keeps_the_keys_of_the_first_build_of_round_8():
    h = heights(PROFILE_B)
    assert S.model_key(h, True) == S.model_key(h, True, 0) and len(S.model_key(h, True)) == 3
    assert len(S.model_key(h, True, 2)) == 4 and S.model_key(h, True, 2) != S.model_key(h, True, 3)
    assert S.forest_key(0) == C.STAGE_BACKDROP and S.forest_key(3) == ("forest", 3)


def test_field_of_a_quarter_is_the_q0_field_turned_with_the_same_uvs():
    h = heights(PROFILE_B)
    f0 = S.field_effect(TOP, SIDE, h, True).meshes
    for q in (1, 2, 3):
        fq = S.field_effect(TOP, SIDE, h, True, quarter=q).meshes
        for a, b in zip(fq, f0):
            assert np.allclose(a.positions, S.turn(b.positions, q)) and np.allclose(a.uvs, b.uvs)
        assert fq[0].positions[:, 1].min() == -66 and fq[1].positions[:, 1].max() == 60      # heights and depth untouched


def test_wall_stands_where_disgaea_1_puts_it_for_every_facing():
    """the near wall of the q = 0 body is at z = -66 / -54; Disgaea 1 turns the block (x, z) = (bx, bz) to the rule's place for the facing angle"""
    for quarter, angle in ((0, 0), (1, 90), (2, 180), (3, -90)):
        top = S.field_effect(TOP, SIDE, heights((66,) * 12), True, quarter=quarter).meshes[0].positions
        raised = top[top[:, 1] == -66]
        want = {D1C_RULE[angle](x, z) for x in range(-66, 67, 12) for z in (-66.0, -54.0)}
        assert {(round(float(x), 1), round(float(z), 1)) for x, _y, z in raised} == {(float(a), float(b)) for a, b in want}


def test_forest_of_a_quarter_is_the_forest_turned():
    img = Image.new("RGB", (64, 36))
    view = dict(eye=[-500.0, -350.0, -500.0], pitch=-30.0, yaw=45.0, p=23.7, shift=[0.0, 0.0])
    a = S.backdrop_effect(img, views=[view]).meshes[0]
    for q in (1, 3):
        b = S.backdrop_effect(img, views=[view], quarter=q).meshes[0]
        assert np.allclose(b.positions, S.turn(a.positions, q)) and np.allclose(b.uvs, a.uvs)
        assert np.hypot(b.positions[:, 0], b.positions[:, 2]).max() == np.hypot(a.positions[:, 0], a.positions[:, 2]).max()


def lower_q(events, quadrant, effects):
    sc = C.Script(make_script({2000005: events}))
    run = C.Run(sc, 2000005, quadrant=quadrant)
    return C.Lowering({}, {}, open_cmds=True, effects=effects, body_cmds=True, new_cmds=True, round6=True, round7=True).run(run)


def effects_for(quadrant, calls):
    fx = {C.STAGE_FIELD: dict(d5=9100, frames=900), C.STAGE_BACKDROP: dict(d5=9101, frames=900), S.forest_key(quadrant): dict(d5=9300 + quadrant, frames=900)}
    keys = [S.model_key(S.wall_heights([]), False, quadrant)] + [S.model_key(S.wall_heights(calls[:k + 1]), True, quadrant) for k in range(len(calls))]
    for n, k in enumerate(keys):
        fx[k] = dict(d5=9400 + 10 * quadrant + n, frames=900)
    return fx


def test_the_body_of_a_quadrant_loads_the_models_made_for_it():
    calls = [(-5, -5, -66)]
    ev = [c8(0x09, 1), c8(0x0A, 151), c8(0x0C, 5), wait(10), op70(*calls[0]), c8(0x0D), wait(10), c8(0x0B, 151), c8(0x0C, 0), end()]
    for q in range(4):
        low = lower_q(ev, q, effects_for(q, calls))
        loaded = [a[1] for _t, a in cmds(low, 0x3C00)]
        assert sorted(loaded) == sorted([9400 + 10 * q, 9400 + 10 * q + 1, 9300 + q]), (q, loaded)


def test_quadrant_zero_asks_for_the_plain_keys():
    calls = [(-5, -5, -66)]
    ev = [c8(0x09, 1), c8(0x0A, 151), c8(0x0C, 5), wait(10), op70(*calls[0]), c8(0x0D), wait(10), c8(0x0B, 151), end()]
    asked = []

    class Spy(dict):
        def __contains__(self, k):
            asked.append(k); return super().__contains__(k)
    fx = Spy(effects_for(0, calls))
    lower_q(ev, 0, fx)
    assert all(len(k) == 3 for k in asked if isinstance(k, tuple) and k[0] == "stage") and ("forest", 1) not in asked
