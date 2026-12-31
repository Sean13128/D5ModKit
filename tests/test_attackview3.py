"""ATTACKVIEW3: which way an effect is turned at each of the four cast facings.

ATTACKVIEW2 read the facing quadrant of effect_rotate_toward (0x140178f10) with the wrong sign and then turned every
effect the other way so that aimed effects came out right: each un-aimed effect (3c64) was drawn 180 degrees off at
facings 1 and 3.  These tests pin both halves separately."""
import math
import unittest

import numpy as np

from d5gui.skilledit import glrender
from d5lib import stage

FORWARD = {f: np.array([d[0], 0.0, d[1]]) for f, d in stage.FACING_DIRS.items()}
FILE_Z = np.array([0.0, 0.0, 1.0])


def _stage(facing, target):
    setup = stage.Setup(caster_sprite=10, target_sprite=2010, facing=facing, distance=1.0, targets=[target])
    st = stage.Stage(setup)
    sl = st.slot(0)
    sl.pos.to([0.0, 0.0, 0.0], 0)
    return st, sl


def _drawn(st, sl):
    return glrender.effect_rotation(sl.rot.get(), sl.rot_order, st.fx_rot2(sl), sl.rot2_order, st.q)


def _game_yaw(deg):
    """the game's extra yaw, row-vector form (0x14030056b..0x1403005cf): rows [c 0 -s] [0 1 0] [s 0 c]"""
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, 0.0, -s], [0.0, 1.0, 0.0], [s, 0.0, c]])


class FacingTurnTest(unittest.TestCase):
    def test_facing_turn_is_plus_the_facing(self):
        for f in range(4):
            st, sl = _stage(f, (0.0, 0.0, 120.0))
            R = _drawn(st, sl)
            self.assertTrue(np.allclose(R @ FILE_Z, FORWARD[f], atol=1e-9), f)
            for v in np.eye(3):
                self.assertTrue(np.allclose(R @ v, v @ _game_yaw(f * 90.0), atol=1e-9), (f, v))

    def test_3c64_turn_is_the_same_relative_to_the_cast_direction(self):
        base = None
        for f in range(4):
            st, sl = _stage(f, (0.0, 0.0, 120.0))
            stage._HANDLERS[0x3c64](st, [0, 0, 0, 90, 30], 0, None)
            rel = glrender.quarter_matrix(st.q).T @ _drawn(st, sl)       # in the caster's frame
            base = rel if base is None else base
            self.assertTrue(np.allclose(rel, base, atol=1e-9), f)

    def test_aimed_effect_points_at_the_target_at_every_facing(self):
        for f in range(4):
            for target in ((120.0, 0.0, 0.0), (0.0, 0.0, 120.0), (-120.0, 0.0, 60.0), (60.0, 0.0, -120.0)):
                st, sl = _stage(f, target)
                stage._HANDLERS[0x3c6c](st, [0, 0, 3600, 0, 0, 0, 0, 0], 0, None)
                want = np.array(target) / np.linalg.norm(target)
                self.assertTrue(np.allclose(_drawn(st, sl) @ FILE_Z, want, atol=1e-6), (f, target))

    def test_aim_turns_the_delta_back_by_the_facing(self):
        """the case table of 0x140178f10: facing 90 takes (x, z) to (-z, x), facing 270 to (z, -x)"""
        for f, want in ((1, -90.0), (3, 90.0)):
            st, _sl = _stage(f, (0.0, 0.0, 120.0))                     # target along world +z
            self.assertAlmostEqual(stage._fx_aim_angles(st, 0, 3600)[1], want, places=5)


if __name__ == "__main__":
    unittest.main()
