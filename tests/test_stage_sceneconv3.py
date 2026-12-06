"""SCENECONV3: what the kit preview needs to judge carried D4 / DD2 scenes.

- cmd_6492 (script_cmd_unit_depth_set 0x14016c120): unit +0x250 = value / 20, added into the sprite's sort bias by
  unit_sync_anm_owner_transform 0x14014a8d0 (Gigantic's giant armour `6492 1000, -350` sorts behind the caster).
- cmd_4482 runs 4480 with a zero offset (D5 0x1401871d0); cmd_44c8 resets every particle (particle_mgr_reset_all
  0x1403dbfd0, the first command of 12000011).
The sprite draw changes (glrender: pixel shift not scaled by the unit's scale, positive pivot y above the feet) need a
GL context and are checked by the lane's renders (Reports/sceneconv3)."""
from types import SimpleNamespace

from d5lib import particles, stage


def _op(cid, args, frame=0):
    return SimpleNamespace(cid=cid, args=list(args), frame=frame)


def test_depth_handler():
    st = SimpleNamespace(actors={})
    ac = SimpleNamespace(depth=0.0)
    st.actor = lambda a: ac
    stage._HANDLERS[0x6492](st, [1000, -350], 0, None)
    assert ac.depth == -17.5
    assert 0x6492 in stage.SIMULATED


def test_4482_is_4480_without_offset_and_44c8_ends_everything():
    setup = [_op(0x4400, [3, 1, 10, 10, 100, 0, 0, 100, 100, 100, 100, 100, 100])]
    a = particles.ParticleSim(setup + [_op(0x4482, [3, 151, 4, 30, 15], 10)])
    b = particles.ParticleSim(setup + [_op(0x4480, [3, 151, 0, 0, 0, 4, 30, 15], 10)])
    assert len(a.emissions) == len(b.emissions) == 1
    assert a.emissions[0].actor == b.emissions[0].actor == 151
    assert a.at(20) and b.at(20)
    c = particles.ParticleSim(setup + [_op(0x4480, [3, 151, 0, 0, 0, 4, 30, 15], 10), _op(0x44c8, [], 15)])
    assert c.at(12) and not c.at(20)                  # control: alive at 12 without a reset in between
