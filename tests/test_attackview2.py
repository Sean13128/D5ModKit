"""ATTACKVIEW2: preview accuracy rules added after ATTACKVIEW1 (effect_rotate_toward / local_toward first)."""
import math
import types
import unittest

import numpy as np

from d5lib import stage


def _stage(facing=0, targets=None):
    setup = stage.Setup(caster_sprite=10, target_sprite=2010, facing=facing, distance=1.0,
                        targets=targets or [(0.0, 0.0, 120.0)])
    return stage.Stage(setup)


def _call(st, cid, *args):
    stage._HANDLERS[cid](st, list(args), 0, None)


class EffectRotateTowardTest(unittest.TestCase):
    def setUp(self):
        self.st = _stage()
        self.sl = self.st.slot(0)
        self.sl.shown = True
        self.sl.pos.to([0.0, 0.0, 0.0], 0)
        self.target = self.st.actors[stage.TARGET]

    def test_aim_straight_ahead(self):
        pitch, yaw = stage._fx_aim_angles(self.st, 0, 3600)
        self.assertAlmostEqual(pitch, 0.0)
        self.assertAlmostEqual(yaw, 0.0)

    def test_aim_pitch_and_yaw(self):
        self.target.pos = self.target.base = np.array([120.0, 60.0, 0.0])
        pitch, yaw = stage._fx_aim_angles(self.st, 0, 3600)
        self.assertAlmostEqual(pitch, -26.565051177, places=5)
        self.assertAlmostEqual(yaw, 90.0, places=5)
        self.target.pos = self.target.base = np.array([0.0, 0.0, 120.0])
        self.sl.pos.to([0.0, -30.0, 0.0], 0)
        pitch, yaw = stage._fx_aim_angles(self.st, 0, 3600)
        self.assertAlmostEqual(pitch, -14.036243468, places=5)
        self.assertAlmostEqual(yaw, 0.0, places=5)

    def test_facing_quadrant_turns_delta(self):
        st = _stage(facing=1, targets=[(120.0, 0.0, 0.0)])  # caster faces +x; target at +x
        sl = st.slot(0)
        sl.pos.to([0.0, 0.0, 0.0], 0)
        pitch, yaw = stage._fx_aim_angles(st, 0, 3600)
        self.assertAlmostEqual(pitch, 0.0)
        self.assertAlmostEqual(yaw, 0.0, places=5)           # dead ahead of a caster that faces +x
        # world +z is one quarter left of the caster's forward in facing 1 -> local yaw -90
        st.actors[stage.TARGET].pos = st.actors[stage.TARGET].base = np.array([0.0, 0.0, 120.0])
        pitch, yaw = stage._fx_aim_angles(st, 0, 3600)
        self.assertAlmostEqual(yaw, -90.0, places=5)

    def test_aim_facing_matches_effect_render_turn(self):
        from d5gui.skilledit import glrender
        st = _stage(facing=1, targets=[(120.0, 0.0, 0.0)])
        sl = st.slot(0)
        sl.pos.to([0.0, 0.0, 0.0], 0)
        _call(st, 0x3c6c, 0, 0, 3600, 0, 0, 0, 0, 0)
        R = glrender.effect_rotation(sl.rot.get(), sl.rot_order, sl.rot2.get(), sl.rot2_order, st.q)
        self.assertTrue(np.allclose(R @ np.array([0.0, 0.0, 1.0]), [1.0, 0.0, 0.0], atol=1e-6))

    def test_rotate_toward_writes_first_rotation(self):
        self.target.pos = self.target.base = np.array([0.0, 60.0, 120.0])
        _call(self.st, 0x3c6c, 0, 0, 3600, 10, 20, 30, 0, 0)
        self.assertTrue(np.allclose(self.sl.rot.get(), [-26.565051177 + 10, 0 + 20, 30], atol=1e-5))
        self.assertTrue(np.allclose(self.sl.rot2.get(), [0.0, 0.0, 0.0]))

    def test_rotate_local_toward_writes_second_rotation(self):
        self.target.pos = self.target.base = np.array([120.0, 0.0, 0.0])
        _call(self.st, 0x3c77, 0, 0, 3600, 0, 0, 0, 0, 0)
        self.assertTrue(np.allclose(self.sl.rot2.get(), [0.0, 90.0, 0.0], atol=1e-5))
        self.assertTrue(np.allclose(self.sl.rot.get(), [0.0, 0.0, 0.0]))

    def test_rotate_toward_tween_and_ease(self):
        self.target.pos = self.target.base = np.array([120.0, 0.0, 0.0])
        _call(self.st, 0x3c6c, 0, 4, 3600, 0, 0, 0, 0, 0)
        self.assertTrue(np.allclose(self.sl.rot.get(), [0.0, 0.0, 0.0]))
        for _ in range(4):
            self.st.tick(None)
        self.assertTrue(np.allclose(self.sl.rot.get(), [0.0, 90.0, 0.0], atol=1e-5))
        self.sl.rot.to([0.0, 0.0, 0.0], 0)
        _call(self.st, 0x3c6c, 0, 4, 3600, 0, 0, 0, 500, 1)   # eased: 1.5x segments
        self.st.tick(None)
        self.assertGreater(self.sl.rot.get()[1], 0.0)
        self.assertLess(self.sl.rot.get()[1], 90.0)
        self.assertAlmostEqual(self.sl.rot.get()[1], 90.0 * (1.0 - 1.5) / (1.0 - 1.5 ** 4), places=5)

    def test_mirror_flag_negates_ry_rz_not_rx(self):
        self.target.pos = self.target.base = np.array([0.0, 0.0, 120.0])
        self.st.mirror[2] = True
        self.st.apply(types.SimpleNamespace(cid=0x3c6c, args=[0, 0, 3600, 10, 20, 30, 0, 0], frame=0), None)
        self.assertTrue(np.allclose(self.sl.rot.get(), [10.0, -20.0, -30.0], atol=1e-5))

    def test_rot_toward_is_simulated(self):
        self.assertIn(0x3c6c, stage.SIMULATED)
        self.assertIn(0x3c77, stage.SIMULATED)
        self.assertEqual(stage.MIRROR_ARGS[0x3c6c], (2, (4, 5)))
        self.assertEqual(stage.MIRROR_ARGS[0x3c77], (2, (4, 5)))


class ObjectMoverTest(unittest.TestCase):
    def setUp(self):
        self.st = _stage()
        self.ac = self.st.actor(1001)
        self.ac.pos = np.zeros(3)
        self.st.locators[300] = np.array([10.0, 20.0, 30.0])
        self.st.locators[301] = np.array([-40.0, -50.0, -60.0])

    def test_object_move_between_weights(self):
        _call(self.st, 0x668a, 1001, 300, 301, 500, 0)
        self.assertTrue(np.allclose(self.ac.pos, [-15.0, -15.0, -15.0]))
        _call(self.st, 0x668a, 1001, 300, 301, 1000, 0)
        self.assertTrue(np.allclose(self.ac.pos, [10.0, 20.0, 30.0]))
        _call(self.st, 0x668a, 1001, 300, 301, 0, 0)
        self.assertTrue(np.allclose(self.ac.pos, [-40.0, -50.0, -60.0]))

    def test_object_move_between_frames_and_slot(self):
        _call(self.st, 0x668a, 1001, 300, 301, 500, 4)
        self.assertTrue(np.allclose(self.ac.pos, [0.0, 0.0, 0.0]))
        self.st.tick(None)
        self.assertTrue(np.allclose(self.ac.pos, [-15.0, -15.0, -15.0]) is False)
        for _ in range(3):
            self.st.tick(None)
        self.assertTrue(np.allclose(self.ac.pos, [-15.0, -15.0, -15.0]))
        _call(self.st, 0x668a, 7005, 300, 301, 500, 0)
        self.assertTrue(np.allclose(self.st.slot_world(self.st.slot(5)), [-15.0, -15.0, -15.0]))

    def test_actor_move_abs_slot(self):
        sl = self.st.slot(2)
        sl.shown = True
        _call(self.st, 0x41a0, 2, 50, 60, 70, 0)
        self.assertTrue(np.allclose(sl.pos.get(), [50.0, 60.0, 70.0]))
        _call(self.st, 0x41a0, 2, 0, 0, 0, 4)
        self.assertTrue(np.allclose(sl.pos.get(), [50.0, 60.0, 70.0]))
        for _ in range(4):
            self.st.tick(None)
        self.assertTrue(np.allclose(sl.pos.get(), [0.0, 0.0, 0.0]))
        self.assertEqual(stage.MIRROR_ARGS[0x41a0], (4, (1,)))
        self.st.mirror[4] = True
        self.st.apply(types.SimpleNamespace(cid=0x41a0, args=[2, 80, 0, 0, 0], frame=0), None)
        self.assertTrue(np.allclose(sl.pos.get(), [-80.0, 0.0, 0.0]))

    def test_movers_are_simulated(self):
        self.assertIn(0x668a, stage.SIMULATED)
        self.assertIn(0x41a0, stage.SIMULATED)


class PathMoverTest(unittest.TestCase):
    def test_path_geometry_and_float32_coast(self):
        p = stage.PathMove([0.0, 0.0, 0.0], [120.0, 0.0, 0.0], 10, 50, 0, 60.0, 0)
        self.assertTrue(np.allclose(p.p1, [60.0, 60.0, 0.0], atol=1e-4))
        for _ in range(5):
            p.advance()
        self.assertTrue(np.allclose(p.cur, [60.0, 30.0, 0.0], atol=1e-3))
        for _ in range(5):
            p.advance()
        # frames=10, step=0.1: t exceeds 1.0 in f32 and the game coasts instead of snapping to p2
        self.assertTrue(np.allclose(p.cur, [120.0, 2.4, 0.0], atol=1e-2))

    def test_object_move_path_unit_lags_sweep(self):
        st = _stage()
        ac = st.actor(1001)
        ac.pos = np.array([10.0, 0.0, 0.0])
        st.locators[300] = np.array([100.0, 0.0, 0.0])
        _call(st, 0x6684, 1001, 300, 0, -40, 0, 4, 50, 0, 0, 0)   # dy operand pre-negated -> +40
        for _ in range(4):
            st.tick(None)
        self.assertTrue(np.allclose(ac.pos, [77.5, 30.0, 0.0], atol=1e-3))
        self.assertIsNone(ac.path)

    def test_actor_move_curve_slot_reaches_end(self):
        st = _stage()
        sl = st.slot(5)
        sl.shown = True
        sl.pos.to([0.0, 0.0, 0.0], 0)
        st.locators[300] = np.array([100.0, 0.0, 0.0])
        _call(st, 0x4180, 5, 300, 0, 40, 0, 4, 50, 0, 0, 0)
        for _ in range(4):
            st.tick(None)
        self.assertTrue(np.allclose(sl.pos.get(), [100.0, 40.0, 0.0], atol=1e-2))
        self.assertIsNone(sl.path)

    def test_path_set_mirror_and_frames_zero(self):
        st = _stage()
        ac = st.actor(1001)
        ac.pos = np.zeros(3)
        st.locators[300] = np.zeros(3)
        st.mirror[8] = True
        _call(st, 0x6684, 1001, 300, 50, 0, 0, 2, 50, 0, 0, 0)
        self.assertIsNotNone(ac.path)
        self.assertTrue(np.allclose(ac.path.p2, [-50.0, 0.0, 0.0]))
        ac.path = None
        st.mirror[4] = True
        sl = st.slot(5)
        sl.shown = True
        sl.pos.to([0.0, 0.0, 0.0], 0)
        _call(st, 0x4180, 5, 300, 50, 0, 0, 0, 50, 0, 0, 0)
        self.assertIsNone(sl.path)


class NodeTransformTest(unittest.TestCase):
    def setUp(self):
        self.st = _stage()
        self.ac = self.st.actor(1001)

    def test_node_matrix_axis_and_order(self):
        m = stage.node_matrix([0.0, 0.0, 0.0], [2.0, 3.0, 4.0])
        self.assertTrue(np.allclose(np.append([1.0, 0.0, 0.0], 1.0) @ m, [2.0, 0.0, 0.0, 1.0]))
        rx = stage.node_matrix([math.pi / 2, 0.0, 0.0], [1.0, 1.0, 1.0])
        # row-vector right-handed rotation about X: +Y turns toward +Z
        self.assertTrue(np.allclose(np.append([0.0, 1.0, 0.0], 1.0) @ rx, [0.0, 0.0, 1.0, 1.0], atol=1e-6))
        a = stage.node_matrix([math.pi / 2, math.pi / 2, math.pi / 2], [1.0, 1.0, 1.0], order=2)   # XYZ
        b = stage.node_matrix([math.pi / 2, math.pi / 2, math.pi / 2], [1.0, 1.0, 1.0], order=0)   # ZXY
        self.assertFalse(np.allclose(a, b))

    def test_node_rotate_add_set_short(self):
        _call(self.st, 0x6c10, 1001, 0, 30, 0, 0)
        self.assertTrue(np.allclose(np.degrees(self.ac.node_euler.get()), [30, 0, 0]))
        _call(self.st, 0x6c10, 1001, 0, 0, 45, 0)
        self.assertTrue(np.allclose(np.degrees(self.ac.node_euler.get()), [30, 45, 0]))
        _call(self.st, 0x6c14, 1001, 0, 0, 0, 0)
        self.assertTrue(np.allclose(self.ac.node_euler.get(), [0, 0, 0]))
        _call(self.st, 0x6c18, 1001, 2, 0, 0, 60, 0, 0)      # 6c18 add over 2 frames
        self.assertTrue(np.allclose(self.ac.node_euler.get(), [0, 0, 0]))
        self.st.tick(None)
        self.assertTrue(np.allclose(np.degrees(self.ac.node_euler.get()), [0, 0, 30]))
        self.st.tick(None)
        self.assertTrue(np.allclose(np.degrees(self.ac.node_euler.get()), [0, 0, 60]))
        # 6c1c set absolute takes the short way round when frames != 0
        self.ac.node_euler.to(np.radians([170, 0, 0]), 0)
        _call(self.st, 0x6c1c, 1001, 4, -170, 0, 0)
        for _ in range(4):
            self.st.tick(None)
        self.assertAlmostEqual(float(np.degrees(self.ac.node_euler.get())[0]) % 360.0, 190.0, places=4)

    def test_node_scale_set_multiply_and_swap(self):
        _call(self.st, 0x6c40, 1001, 0, 2000, 3000, 4000)
        self.assertTrue(np.allclose(self.ac.node_scale.get(), [2.0, 3.0, 4.0]))
        _call(self.st, 0x6c44, 1001, 0, 500, 1000, 2000)
        self.assertTrue(np.allclose(self.ac.node_scale.get(), [1.0, 3.0, 8.0]))
        st = _stage(facing=1)
        ac = st.actor(1001)
        _call(st, 0x6c48, 1001, 0, 1000, 2000, 3000)
        self.assertTrue(np.allclose(ac.node_scale.get(), [3.0, 2.0, 1.0]))

    def test_node_order_mirror_and_inherit_flag(self):
        _call(self.st, 0x6c20, 1001, 2)
        self.assertEqual(self.ac.node_order, 2)
        _call(self.st, 0x6c20, 1001, 6)
        self.assertEqual(self.ac.node_order, 2)
        st = _stage(facing=1)
        ac = st.actor(1001)
        _call(st, 0x6c20, 1001, 2)
        self.assertEqual(ac.node_order, stage.EULER_ORDER_MIRROR[2])
        _call(self.st, 0x6c60, 1001, 0)
        self.assertFalse(self.ac.inherit_parent)
        _call(self.st, 0x6c60, 1001, 1)
        self.assertTrue(self.ac.inherit_parent)

    def test_attach_actor_to_slot_and_node_transform(self):
        sl = self.st.slot(50)
        sl.pos.to([100.0, 0.0, 0.0], 0)
        self.ac.pos = np.zeros(3)
        _call(self.st, 0x6c00, 1001, 7050, 0, 10, 30)
        self.assertEqual(self.ac.follow, 7050)
        self.assertTrue(np.allclose(self.ac.follow_off, [0.0, 10.0, 30.0]))
        self.assertTrue(np.allclose(self.ac.place(self.st), [100.0, 10.0, 30.0]))
        sl.node_euler.to([math.pi / 2, 0.0, 0.0], 0)          # parent node rotate about X
        self.assertTrue(np.allclose(self.ac.place(self.st), [100.0, -30.0, 10.0], atol=1e-5))
        sl.node_scale.to([2.0, 3.0, 4.0], 0)
        # scale diag(2,3,4) then Rx(90) on row vector (0,10,30): scale -> (0,30,120) -> Rx -> (0,-120,30)
        self.assertTrue(np.allclose(self.ac.place(self.st), [100.0, -120.0, 30.0], atol=1e-5))
        _call(self.st, 0x6c60, 1001, 0)                       # child stops inheriting parent
        self.assertTrue(np.allclose(self.ac.place(self.st), [100.0, 10.0, 30.0]))

    def test_follow_keeps_world_position_with_transformed_parent(self):
        parent = self.st.actor(1001)
        child = self.st.actor(1002)
        parent.pos = np.zeros(3)
        parent.node_euler.to([math.pi / 2, 0.0, 0.0], 0)
        child.pos = np.array([0.0, 0.0, 100.0])
        _call(self.st, 0x6c04, 1002, 1001)
        self.assertTrue(np.allclose(child.place(self.st), [0.0, 0.0, 100.0], atol=1e-5))

    def test_slot_link_propagation_and_inheritance(self):
        p = self.st.slot(0)
        c = self.st.slot(1)
        p.pos.to([0.0, 0.0, 0.0], 0)
        c.attached = 7000
        c.offset = np.array([0.0, 0.0, 100.0])
        p.scale.to([2.0, 2.0, 2.0], 0)
        self.assertTrue(np.allclose(self.st.slot_world(c), [0.0, 0.0, 100.0]))
        _call(self.st, 0x3cbe, 0, 1)                          # scale propagate + inherit
        self.assertTrue(p.link_scale_prop and p.link_scale_inherit)
        self.assertFalse(p.link_rot_prop or p.link_rot_inherit)
        self.assertTrue(np.allclose(self.st.slot_world(c), [0.0, 0.0, 200.0]))
        p.scale.to([1.0, 1.0, 1.0], 0)
        _call(self.st, 0x3cbd, 0, 1)                          # rotation propagate + inherit
        p.rot2.to([0.0, 90.0, 0.0], 0)
        self.assertTrue(np.allclose(self.st.slot_world(c), [100.0, 0.0, 0.0], atol=1e-5))
        _call(self.st, 0x3cbc, 0, 0)                          # all four off
        self.assertFalse(p.link_scale_prop or p.link_rot_prop or p.link_scale_inherit or p.link_rot_inherit)
        self.assertTrue(np.allclose(self.st.slot_world(c), [0.0, 0.0, 100.0]))
        # slot+850/851 inherited parent scale/euler into the instance (fx_scale / fx_rot2)
        parent = self.st.actor(1001)
        parent.pos = np.zeros(3)
        parent.node_scale.to([2.0, 3.0, 4.0], 0)
        parent.node_euler.to([0.0, math.pi / 2, 0.0], 0)
        c.attached, c.offset = 1001, np.zeros(3)
        c.scale.to([1.0, 1.0, 1.0], 0)
        c.rot2.to([0.0, 0.0, 0.0], 0)
        self.assertTrue(np.allclose(self.st.fx_scale(c), [1.0, 1.0, 1.0]))
        self.assertTrue(np.allclose(self.st.fx_rot2(c), [0.0, 0.0, 0.0]))
        _call(self.st, 0x3cbc, 1, 1)
        self.assertTrue(np.allclose(self.st.fx_scale(c), [2.0, 3.0, 4.0]))
        self.assertTrue(np.allclose(self.st.fx_rot2(c), [0.0, 90.0, 0.0], atol=1e-5))

    def test_node_commands_are_simulated(self):
        for cid in (0x6c10, 0x6c14, 0x6c18, 0x6c1c, 0x6c20, 0x6c40, 0x6c44, 0x6c48, 0x6c4c, 0x6c60, 0x3cbc, 0x3cbd, 0x3cbe):
            self.assertIn(cid, stage.SIMULATED)
        self.assertEqual(stage.MIRROR_ARGS[0x6c18], (9, (3, 4)))


if __name__ == "__main__":
    unittest.main()
