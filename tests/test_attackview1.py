"""ATTACKVIEW1: the d5view tooling's accuracy rules (sprite point sampling, fade colour, map visibility, actor
destroy, secondary scale, shadow size, node scale, facing commands) and its pure helpers."""
import importlib.util
import math
import os
import types
import unittest

import numpy as np

from d5lib import stage
from d5gui.skilledit import glrender


class _Image8:
    def __init__(self, indexed):
        self._indexed = indexed

    def indexed(self):
        return self._indexed


class _File:
    def __init__(self, indexed=True):
        self.textures = [_Image8(indexed)]


def _item(tex=0):
    return types.SimpleNamespace(tex_global=tex)


class SamplerFilterTest(unittest.TestCase):
    def test_indexed_anm_textures_are_point_sampled(self):
        self.assertTrue(glrender.texture_nearest(_File(True), _item()))
        self.assertFalse(glrender.texture_nearest(_File(False), _item()))

    def test_missing_texture_falls_back_to_linear(self):
        f = types.SimpleNamespace(textures=[])
        self.assertFalse(glrender.texture_nearest(f, _item(3)))

    def test_batch_records_carry_the_filter(self):
        b = glrender.Batch()
        b.add(1.0, glrender.BLEND_ALPHA, 0, np.zeros((1, 1)), queue=glrender.UNIT_QUEUE, nearest=True)
        b.add(2.0, glrender.BLEND_ALPHA, 0, np.zeros((1, 1)), queue=glrender.UNIT_QUEUE)
        self.assertTrue(b.items[0][-1])
        self.assertFalse(b.items[1][-1])

    def test_state_sets_texture_filter(self):
        calls = []

        class Prog:
            def setUniformValue(self, *a):
                pass

        class GL:
            def glBindTexture(self, *a):
                pass

            def glTexParameteri(self, target, name, value):
                calls.append((name, value))

            def glEnable(self, *a):
                pass

            def glDisable(self, *a):
                pass

            def glBlendEquationSeparate(self, *a):
                pass

            def glBlendFuncSeparate(self, *a):
                pass

        r = object.__new__(glrender.GLRenderer)
        r.atlas = types.SimpleNamespace(pages=[{"tex": 7}])
        r.prog = Prog()
        r.loc_mul = 0
        r._state(GL(), glrender.BLEND_ALPHA, 0, nearest=True)
        self.assertIn((glrender.GL_TEXTURE_MIN_FILTER, glrender.GL_NEAREST), calls)
        self.assertIn((glrender.GL_TEXTURE_MAG_FILTER, glrender.GL_NEAREST), calls)
        calls.clear()
        r._state(GL(), glrender.BLEND_ALPHA, 0, nearest=False)
        self.assertIn((glrender.GL_TEXTURE_MIN_FILTER, glrender.GL_LINEAR), calls)
        self.assertIn((glrender.GL_TEXTURE_MAG_FILTER, glrender.GL_LINEAR), calls)


def _stage(facing=0, targets=None):
    setup = stage.Setup(caster_sprite=10, target_sprite=2010, facing=facing, distance=1.0,
                        targets=targets or [(0.0, 0.0, 120.0)])
    return stage.Stage(setup)


def _call(st, cid, *args):
    stage._HANDLERS[cid](st, list(args), 0, None)


class StageAccuracyTest(unittest.TestCase):
    def test_fade_colour_2800(self):
        st = _stage()
        self.assertEqual(tuple(st.screen.fade_color), (1.0, 1.0, 1.0))
        _call(st, 0x2800, 255, 127, 0)
        self.assertAlmostEqual(st.screen.fade_color[0], 1.0)
        self.assertAlmostEqual(st.screen.fade_color[1], 127 / 128.0)     # 128 = full: recorded flash of 29006 = 253
        self.assertAlmostEqual(st.screen.fade_color[2], 0.0)

    def test_backwards_effect_ends_after_its_plays(self):
        """0x1402ff944: the plays are counted down in both directions; a 60-frame wipe at -3 is gone after some 20 ticks"""
        model = types.SimpleNamespace(anim=types.SimpleNamespace(length=60))
        for step, plays, ticks, shown in ((-3000, 1, 15, True), (-3000, 1, 25, False), (3000, 1, 15, True),
                                          (3000, 1, 25, False), (-3000, 2, 25, True), (-3000, 2, 50, False),
                                          (-3000, 0, 25, False), (-3000, -1, 500, True)):
            st = _stage()
            _call(st, 0x3c00, 3, 10063)
            _call(st, 0x3c10, 3, 3600, 0, 120, 0, 1000, step, plays)
            for _ in range(ticks):
                st.tick(lambda eid: model)
            self.assertEqual(st.slot(3).shown, shown, (step, plays, ticks))
        st = _stage()
        _call(st, 0x3c00, 3, 10063)
        _call(st, 0x3c10, 3, 3600, 0, 120, 0, 1000, -3000, 1)
        st.tick(lambda eid: model)
        self.assertEqual(st.slot(3).frame, 57.0)             # from the last frame, 0x140179b00

    def test_effect_speed_3c90(self):
        st = _stage()
        _call(st, 0x3c90, 3, 1000)
        self.assertEqual(st.slot(3).step, 1.0)               # 0x14017d2d0

    def _played(self, args, ticks, length=60):
        """the frames an effect shows, tick by tick (None once it is gone)"""
        model, st, out = types.SimpleNamespace(anim=types.SimpleNamespace(length=length)), _stage(), []
        _call(st, 0x3c00, 3, 10062)
        _call(st, 0x3c18, 3, 3600, 0, 0, 0, 1000, *args)
        for _ in range(ticks):
            st.tick(lambda eid: model)
            out.append(st.slot(3).frame if st.slot(3).shown else None)
        return out

    def test_range_and_hold_3c18(self):
        """effect_pool_update 0x1401a9110: speed, plays, first, last, hold at, hold for"""
        n = None
        self.assertEqual(self._played((1000, 1, 17, 19, 0, 0), 5), [18, 19, 20, n, n])
        self.assertEqual(self._played((1000, 2, 17, 19, 0, 0), 8), [18, 19, 20, 18, 19, 20, n, n])
        self.assertEqual(self._played((1000, 1, 17, 19, 18, 4), 9), [18, 18, 18, 18, 18, 19, 20, n, n])
        self.assertEqual(self._played((1000, 1, 17, 19, 18, 3000), 300)[-1], 18)       # Angels Unite's clouds stay
        self.assertEqual(self._played((-1000, 1, 5, 8, 0, 0), 6), [7, 6, 5, 4, n, n])
        self.assertEqual(self._played((-1000, 1, 5, 8, 7, 2), 8), [7, 7, 7, 6, 5, 4, n, n])
        self.assertEqual(self._played((0, 0, 61, 0, 0, 0), 50, 90)[-1], 61)             # a still picture
        self.assertEqual(self._played((1000, 1, 7, 7, 0, 0), 50)[-1], 7)                # first = last: held for good

    def test_map_visible_5030(self):
        st = _stage()
        self.assertTrue(st.screen.map_visible)
        _call(st, 0x5030, 0, 0)
        self.assertFalse(st.screen.map_visible)
        _call(st, 0x5030, 1, 0)            # layer 1 (map objects) does not hide the terrain
        self.assertFalse(st.screen.map_visible)
        _call(st, 0x5030, 1, 1)
        self.assertFalse(st.screen.map_visible)
        _call(st, 0x5030, 0, 1)
        self.assertTrue(st.screen.map_visible)

    def test_unit_destroy_6420(self):
        st = _stage()
        ac = st.actors[stage.CASTER]
        _call(st, 0x6420, stage.CASTER)
        self.assertFalse(ac.exists)
        self.assertTrue(ac.destroyed)
        _call(st, 0x640a, stage.CASTER)
        self.assertTrue(ac.exists)
        self.assertFalse(ac.destroyed)

    def test_secondary_scale_65b2(self):
        st = _stage()
        ac = st.actors[stage.CASTER]
        _call(st, 0x65b2, stage.CASTER, 10, 50, 200)
        self.assertEqual(tuple(ac.scale2.get()), (1.0, 1.0))
        for _ in range(5):
            st.tick(None)
        self.assertTrue(np.allclose(ac.scale2.get(), (0.75, 1.5)))
        for _ in range(5):
            st.tick(None)
        self.assertTrue(np.allclose(ac.scale2.get(), (0.5, 2.0)))
        _call(st, 0x65b2, stage.CASTER, 0, 100, 100)
        self.assertTrue(np.allclose(ac.scale2.get(), (1.0, 1.0)))

    def test_shadow_size_6478_647c(self):
        st = _stage()
        ac = st.actors[stage.CASTER]
        _call(st, 0x6478, stage.CASTER, 250, 750)
        self.assertTrue(np.allclose(ac.shadow_k.get(), (0.25, 0.75)))
        _call(st, 0x647c, stage.CASTER, 500, 4)
        for _ in range(4):
            st.tick(None)
        self.assertTrue(np.allclose(ac.shadow_k.get(), (0.5, 0.5)))
        _call(st, 0x647c, 3603, 1000, 0)   # every area target
        self.assertTrue(np.allclose(st.actors[stage.TARGET].shadow_k.get(), (1.0, 1.0)))

    def test_facing_commands(self):
        st = _stage()
        caster, target = st.actors[stage.CASTER], st.actors[stage.TARGET]
        target.dir0 = target.dir.copy()
        # unit_face_point: target turns toward the caster (at the origin)
        _call(st, 0x6738, stage.TARGET, 0, stage.CASTER)
        d = target.dir
        self.assertTrue(np.allclose(d, (0.0, -1.0), atol=1e-6))
        # unit_face_copy: target copies the caster's facing
        _call(st, 0x6740, stage.TARGET, 0, stage.CASTER)
        self.assertTrue(np.allclose(target.dir, caster.dir))
        # unit_face_reset: back to its base facing
        _call(st, 0x6750, stage.TARGET)
        self.assertTrue(np.allclose(target.dir, target.dir0))
        # unit_face_tile: turns toward a point actor/anchor
        _call(st, 0x6730, stage.TARGET, 0, stage.CASTER)
        self.assertTrue(np.allclose(target.dir, (0.0, -1.0), atol=1e-6))


class D5ViewHelpersTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "d5view.py")
        spec = importlib.util.spec_from_file_location("d5view_attackview1", path)
        cls.v = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.v)

    def test_command_names(self):
        self.assertEqual(self.v.cmd_name(0x65B2), "unit_scale2_set")
        self.assertEqual(self.v.cmd_name(0x6C18), "node_rotate_add")
        self.assertEqual(self.v.cmd_name(0x2814), "screen_noise")

    def test_weapon_names(self):
        self.assertEqual(self.v.resolve_weapon("sword"), 11)
        self.assertEqual(self.v.resolve_weapon("staff"), 16)
        self.assertIsNone(self.v.resolve_weapon("fist"))
        with self.assertRaises(SystemExit):
            self.v.resolve_weapon("banana")

    def test_normal_attack_events(self):
        self.assertEqual(12000000 + 100 * self.v.ATTACK_TYPES["sword"], 12000100)
        self.assertEqual(12000000 + 100 * self.v.ATTACK_TYPES["staff"], 12000700)

    def test_sheet_and_label(self):
        a = np.zeros((10, 20, 3), np.uint8)
        a[..., 0] = 200
        lab = self.v.label_image(a, "x")
        self.assertEqual(lab.size, (20, 10 + 24))
        sh = self.v.sheet_image([("a", a), ("b", a)], 2, cell_w=20)
        self.assertEqual(sh.width, 40)
        self.assertEqual(sh.height, 10 + 22)

    def test_sample_evenly(self):
        ts = list(range(10))
        self.assertEqual(self.v.sample_evenly(ts, 4), [0, 3, 6, 9])
        self.assertEqual(self.v.sample_evenly([], 4), [])
        self.assertEqual(self.v.sample_evenly(ts, 20), ts)


if __name__ == "__main__":
    unittest.main()
