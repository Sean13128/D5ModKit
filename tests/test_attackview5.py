"""ATTACKVIEW5: which pieces of an effect model face the camera.

The viewer took the whole 32-bit word at objdef+0x10 (fxanim's `loop`) as the billboard mode.  The game reads one
signed byte there (obf_object_update 0x1402ff650); converted D4 / DD2 models hold other values in +0x12, so every one
of their pieces was drawn facing the camera."""
import struct
import unittest

import numpy as np

from d5gui.skilledit import glrender
from d5lib import fxanim, obf, stage


def _model(word, mesh_bytes=(0,)):
    """a ModelGPU of an effect object with `word` at +0x10 and one part per entry of mesh_bytes (no meshes)"""
    class _Obf:
        sections = [None] * 8
        textures = []
        meshes = []

        def vertices(self):
            return np.zeros((0, 16), np.float32)

    o = _Obf()
    anim = fxanim.Anim(10, word, [fxanim.Node(0, -1, [])], [], [], [0])
    o.sections[2], o.sections[3], o.sections[4], o.sections[5] = anim.sections()
    o.sections[6] = obf.build_table([struct.pack("<I8x4B12x", 0, b, 1, 0, 0) for b in mesh_bytes])
    return glrender.ModelGPU(1, o)


class ModeByteTest(unittest.TestCase):
    def test_only_the_low_byte_is_the_mode(self):
        for word, mode in ((0, 0), (1, 1), (2, 2), (0x00120000, 0), (0x00420000, 0), (0x00420001, 1),
                           (0x00120002, 2), (0x00000100, 0), (0xFF, -1)):
            self.assertEqual(_model(word).billboard, mode, hex(word))


class BillboardKindTest(unittest.TestCase):
    kind = staticmethod(glrender.billboard_kind)

    def test_object_mode_is_exactly_1_or_2(self):
        self.assertEqual([self.kind(m, -1, 0) for m in (0, 1, 2, 3, -2, 0x12)], [0, 1, 2, 0, 0, 0])

    def test_part_byte_is_exactly_1(self):
        self.assertEqual([self.kind(0, -1, b) for b in (0, 1, 2, 3)], [0, 1, 0, 0])

    def test_part_byte_only_counts_when_the_file_mode_is_0(self):
        self.assertEqual(self.kind(1, -1, 1), 1)
        self.assertEqual(self.kind(2, -1, 1), 2)
        self.assertEqual(self.kind(2, 0, 1), 0)      # override off: the file mode still keeps the part switched off

    def test_override_replaces_the_object_mode_only(self):
        self.assertEqual(self.kind(1, 0, 0), 0)
        self.assertEqual(self.kind(0, 2, 0), 2)
        self.assertEqual(self.kind(0, 1, 0), 1)
        self.assertEqual(self.kind(0, 2, 1), 1)      # the part's own billboard runs last and wins
        self.assertEqual(self.kind(0, 0, 1), 1)      # override 0 does not stop a part
        self.assertEqual(self.kind(1, 3, 0), 0)      # any other override: the plain path
        self.assertEqual(self.kind(1, -2, 0), 0)     # only -1 means the file's

    def test_face_cam_off_stops_both(self):
        self.assertEqual(self.kind(1, -1, 0, False), 0)
        self.assertEqual(self.kind(0, -1, 1, False), 0)


class BillboardAxesTest(unittest.TestCase):
    """the axes a billboarded model's x, y, z lie along, for a camera tilted down 30 (the editor frame's right / up /
    toward-the-viewer are left-handed, as stage.GameView's are)"""
    RIGHT = np.array([1.0, 0.0, 0.0])
    UP = np.array([0.0, np.cos(np.radians(30)), np.sin(np.radians(30))])
    TOWARD = np.array([0.0, np.sin(np.radians(30)), -np.cos(np.radians(30))])

    def axes(self, kind, roll=0.0):
        return glrender.billboard_axes(kind, self.RIGHT, self.UP, self.TOWARD, roll)

    def test_full_billboard_takes_the_camera_axes(self):
        self.assertTrue(np.allclose(self.axes(1), [self.RIGHT, self.UP, -self.TOWARD]))

    def test_model_z_goes_away_from_the_viewer_in_both_modes(self):
        """0x1402ff650: the third row is the eye -> target vector.  A flame whose first triangle lies at +z is sorted
        behind the unit standing in it (29006, recorded)"""
        for kind in (1, 2):
            self.assertLess(self.axes(kind)[2] @ self.TOWARD, 0, kind)

    def test_upright_billboard_keeps_world_up(self):
        self.assertTrue(np.allclose(self.axes(2), [[1, 0, 0], [0, 1, 0], [0, 0, 1]]))

    def test_the_basis_is_the_one_the_viewer_uses(self):
        view = stage.GameView(stage.Stage(stage.Setup(caster_sprite=10, target_sprite=2010)))
        right, up, toward = glrender.GLRenderer._cam_axes(view)
        self.assertTrue(np.allclose(np.cross(right, up), -toward))

    def test_roll_is_about_the_view_direction(self):
        self.assertTrue(np.allclose(self.axes(1, 90), [self.UP, -self.RIGHT, -self.TOWARD]))
        for kind in (1, 2):
            a, b = self.axes(kind), self.axes(kind, 40)
            self.assertTrue(np.allclose(a @ self.TOWARD, b @ self.TOWARD), kind)
            self.assertTrue(np.allclose(b @ b.T, np.eye(3)), kind)
        self.assertFalse(np.allclose(self.axes(2, 90), self.axes(2)))


if __name__ == "__main__":
    unittest.main()
