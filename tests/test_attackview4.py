"""ATTACKVIEW4: how the game builds its camera from pitch, yaw and roll, and how a script turns it TO angles.

camera_build_view_matrix (0x140309c70) multiplies Rx(-pitch) * Rz(-roll) * Ry(-yaw) (row vectors) and takes the rows
as right, down and forward.  The viewer used to aim from pitch and yaw alone and then roll about that aim, the other
way round: skill 29028 (3268 0, 114, 135, 180) showed a view the game does not show."""
import math
import unittest
from types import SimpleNamespace

import numpy as np

from d5lib import stage


def _rows(angle, i, j):
    """row-vector rotation: rows[i] = (.. cos at i, sin at j ..), rows[j] = (.. -sin at i, cos at j ..)"""
    m = np.eye(3)
    c, s = math.cos(angle), math.sin(angle)
    m[i, i], m[i, j], m[j, i], m[j, j] = c, s, -s, c
    return m


def _game_basis(pitch, yaw, roll):
    """the three matrices as the game fills them, each from the negated angle (cos, sin placement read at
    0x140309d8c..0x140309e7a)"""
    mx = _rows(-pitch, 1, 2)
    mz = _rows(-roll, 0, 1)
    my = _rows(-yaw, 2, 0)
    return mx @ mz @ my


def _stage(mirror=False):
    st = stage.Stage(stage.Setup(caster_sprite=10, target_sprite=2010, facing=0, distance=1.0))
    if mirror:
        st.mirror = [True] * 12
    return st


def _view(pitch, yaw, roll):
    return np.array(stage.camera_basis(math.radians(pitch), math.radians(yaw), math.radians(roll)))


class CameraBasisTest(unittest.TestCase):
    def test_basis_is_the_game_matrix_product(self):
        for p, y, r in ((30, -45, 0), (-84, -180, -180), (12, 70, 24), (105, 33, -100), (-35, 200, 90)):
            self.assertTrue(np.allclose(_view(p, y, r), _game_basis(*map(math.radians, (p, y, r))), atol=1e-12),
                            (p, y, r))

    def test_without_roll_the_view_is_pitch_and_yaw_as_before(self):
        p, y = math.radians(30.0), math.radians(-45.0)
        fwd = np.array([math.cos(p) * math.sin(-y), math.sin(p), math.cos(p) * math.cos(-y)])
        right = np.array([math.cos(-y), 0.0, -math.sin(-y)])
        self.assertTrue(np.allclose(_view(30, -45, 0), [right, np.cross(fwd, right), fwd]))

    def test_roll_180_looks_along_the_negated_pitch(self):
        right, down, fwd = _view(-84, 17, -180)
        r0, d0, f0 = _view(84, 17, 0)
        self.assertTrue(np.allclose(fwd, f0))
        self.assertTrue(np.allclose(right, -r0))
        self.assertTrue(np.allclose(down, -d0))

    def test_game_view_uses_the_basis(self):
        st = _stage()
        stage._HANDLERS[0x3268](st, [0, 114, 135, 180], 0, None)
        v = stage.GameView(st)
        right, down, fwd = stage.camera_basis(*(float(x) for x in st.cam.rot.get()))
        self.assertTrue(np.allclose([v.g_right, v.g_down, v.g_fwd], [right, down, fwd]))
        self.assertGreater(v.g_fwd[1], 0.99)         # y is down: it looks down on the scene, not up at it


class CameraTurnTest(unittest.TestCase):
    def test_3268_is_mirrored_like_the_other_turns(self):
        for cid, args in ((0x3268, [0, 30, 135, 20]), (0x3260, [0, 0, 135, 20])):
            plain, mirrored = _stage(), _stage(mirror=True)
            for st in (plain, mirrored):
                st.apply(SimpleNamespace(cid=cid, args=list(args), frame=0), None)
            a, b = plain.cam.rot.get(), mirrored.cam.rot.get()
            base = _stage().cam.rot.get()
            self.assertAlmostEqual(float(a[0]), float(b[0]))
            for i in (1, 2):
                want = 2.0 * (base[i] if cid == 0x3260 else
                              (math.radians(stage.Setup().view_yaw) if i == 1 else 0.0))
                self.assertAlmostEqual(math.cos(a[i] + b[i]), math.cos(want), msg=(hex(cid), i))
                self.assertAlmostEqual(math.sin(a[i] + b[i]), math.sin(want), msg=(hex(cid), i))

    def test_turn_to_goes_the_short_way_round(self):
        for cid, args in ((0x3268, [10, 0, 0, 0]), (0x3290, [10])):
            st = _stage()
            st.cam.rot.to([math.radians(30.0), math.radians(300.0), math.radians(350.0)])
            stage._HANDLERS[cid](st, args, 0, None)
            for _ in range(5):
                st.cam.rot.tick()
            mid = np.degrees(st.cam.rot.get())
            self.assertAlmostEqual(mid[1], 307.5, msg=hex(cid))            # up to -45 + 360, not back through 127
            self.assertAlmostEqual(mid[2], 355.0, msg=hex(cid))

    def test_turn_by_keeps_the_long_way_round(self):
        st = _stage()
        start = st.cam.rot.get()[1]
        stage._HANDLERS[0x3260](st, [10, 0, 360, 0], 0, None)
        for _ in range(5):
            st.cam.rot.tick()
        self.assertAlmostEqual(math.degrees(st.cam.rot.get()[1] - start), -180.0)


if __name__ == "__main__":
    unittest.main()
