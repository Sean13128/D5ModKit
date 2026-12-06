"""D1CFX1: D1C effect records (start.dat member 33) read by d5lib.d1ceffects, checked against the game's own
evaluator FUN_71000c7b04 run under Unicorn on the real bytes, and the D5 model it writes (native bounds gate).
Needs the project's Disgaea Source tree (D1C Switch romfs + NSO, D5 Steam copy); skipped without it."""
import glob
import math
import os
import struct
import sys
import unittest
from pathlib import Path

import numpy as np

KIT = Path(__file__).resolve().parents[1]
PROJECT = Path(os.environ.get("D5_PROJECT", "/Volumes/Data/Projects/D5"))
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(PROJECT))

from d5lib import d1ceffects  # noqa: E402

try:
    from Tools.source_readers.d1c import container, emu
    MEMBER33 = container.start_dat().bytes(33)
except Exception:                                   # no source tree here
    MEMBER33 = None


def unicorn_pose(rec, frames):
    """{(frame, part): (pos, rot, scale, alpha)} as FUN_71000c7b04 hands each part to the drawer FUN_71000c8480.
    Game code run: FUN_71000c7024 (root scale entry), FUN_71000c74ac (instance), FUN_71000c7b04 (per frame).
    Stubbed: texture creation (GPU; result written through x8), the draw queue's scratch allocator FUN_71000008cc,
    and FUN_71000c8480 itself (its inputs are captured, nothing drawn)."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm64_const import UC_ARM64_REG_LR, UC_ARM64_REG_PC, UC_ARM64_REG_X0, UC_ARM64_REG_X8
    B = emu.BASE
    m = emu.Machine()
    p = lambda a, fmt, *v: m.write(a, struct.pack("<" + fmt, *v))
    data = m.alloc(len(rec) + 64)
    m.write(data, rec)
    obj = m.alloc(0x200)
    p(obj + 0x62, "Q", data)
    p(B + 0x513298, "Q", m.alloc(0x2000))
    cam, cap, cur = m.alloc(0x400), {}, {}

    def hook(uc, addr, size, user):
        off, ret = addr - B, None
        if off in (0xC9C24, 0x11EFEC):
            p(uc.reg_read(UC_ARM64_REG_X8), "Q", 0)
            ret = 0
        elif off == 0x8CC:
            ret = m.alloc(uc.reg_read(emu.X[1]) or 16)
        elif off == 0xC8480:
            part, idx = uc.reg_read(emu.X[0]), uc.reg_read(emu.X[5]) & 0xFFFFFFFF
            v = struct.unpack("<12f", m.read(part + 0x168, 48))
            cap[(cur["t"], idx)] = (v[0:3], v[4:7], v[8:11], struct.unpack("<f", m.read(part + 0x198, 4))[0])
            ret = 0
        if ret is not None:
            uc.reg_write(UC_ARM64_REG_X0, ret)
            uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_LR))
    m.uc.hook_add(UC_HOOK_CODE, hook)
    m.call(B + 0xC7024)
    m.call(B + 0xC74AC, obj, 0, 0, 1)
    pos, tint = m.alloc(0x40), m.alloc(0x40)
    p(pos, "12f", 0, 0, 0, 1, 0, 0, 0, 1, 1, 1, 1, 1)
    p(tint, "4f", 1, 1, 1, 1)
    for t in frames:
        cur["t"] = t
        m.call(B + 0xC7B04, obj, cam, pos, tint, 0, 0, floats=(float(t), 0.0, -2200.0))
    return cap


@unittest.skipIf(MEMBER33 is None, "Disgaea 1 Complete source not present")
class D1CEffect27(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rec = d1ceffects.records(MEMBER33)[27]
        cls.eff = d1ceffects.Effect.parse(cls.rec)

    def test_record_layout(self):
        e = self.eff
        self.assertEqual((len(e.parts), len(e.tracks), len(e.keys), len(e.meshes), e.max_frame), (23, 122, 93, 3, 75))
        self.assertEqual([m.texinfo[0]["kind"] for m in e.meshes], ["BC7", "BC7", "4-bit indexed"])
        self.assertEqual([len(m.positions) for m in e.meshes], [6, 12, 6])
        self.assertTrue(all(g.blend == 1 for m in e.meshes for g in m.groups))      # engine blend 2: adding light
        self.assertEqual(e.frames(1.2)[-1], max(f for f in e.frames(1.2)))
        self.assertEqual(len(e.frames(1.0)), 75)

    def test_pose_equals_game_evaluator(self):
        frames = [round(0.5 * k, 1) for k in range(0, 2 * 77)]
        game = unicorn_pose(self.rec, frames)
        ours = {(t, i): (pos, rot, sc, a) for t in frames for i, _m, pos, rot, sc, a in self.eff.pose(t)}
        self.assertEqual(set(game), set(ours))                     # the same parts drawn on the same frames
        worst = 0.0
        for k, (gp, gr, gs, ga) in game.items():
            pos, rot, sc, a = ours[k]
            dr = (np.array(gr) - rot + math.pi) % (2 * math.pi) - math.pi
            worst = max(worst, np.abs(np.array(gp) - pos).max(), np.abs(dr).max(), np.abs(np.array(gs) - sc).max(),
                        abs(ga - a))
        self.assertLess(worst, 1e-4)
        # negative controls: the same check fails for a reader that ignores the alpha keys, or the straight-line
        # step between tracks (holding each track instead)
        self.assertGreater(max(abs(ga - 1.0) for (_t, _i), (_p, _r, _s, ga) in game.items()), 0.5)
        held = 0.0
        for (t, i), (gp, _r, _s, _a) in game.items():
            p = self.eff.parts[i]
            tr = self.eff.tracks[p.first_track:p.first_track + p.tracks]
            last = tr[tr[:, 12] <= t][-1]
            held = max(held, np.abs(np.array(gp) - last[0:3] * 0.1).max())
        self.assertGreater(held, 0.5)

    def test_d5_model_passes_native_bounds(self):
        from d5lib import fxanim, obf, obfbounds, skills
        from d5lib.gamefs import GameFS
        roots = glob.glob(str(PROJECT / "Disgaea Source/Disgaea 5 Complete (Steam *)"))
        if not roots:
            self.skipTest("Disgaea 5 source copy not present")
        fs = GameFS(roots[0])
        model = d1ceffects.to_d5(self.eff, skills.load_effect(fs.read, 1200), colour=(1, 1, 2.44, 0.7))
        raw = model.to_bytes()
        self.assertEqual(obfbounds.check(raw), [])
        o = obf.ObfFile(raw)
        a = fxanim.read(o)
        self.assertEqual((len(a.nodes), a.length, a.loop), (23, 75, 2))
        self.assertEqual([t.format_name for t in o.textures], ["DXT5"] * 3)
        self.assertEqual(len(o.vertices()), 24)
        # the D5 nodes reproduce the source pose at whole frames (y and the x / z turns mirrored)
        a.prepare()
        for t in (6, 20, 40, 60):
            src = {i: (pos, rot, sc, al) for i, _m, pos, rot, sc, al in self.eff.pose(t)}
            for i, (pos, rot, sc, al) in src.items():
                v = a.values(i, t)
                # the game draws a node place x 10 (obf_node_eval 0x1402fd7b0; fxanim.NODE_PLACE)
                self.assertTrue(np.allclose(np.array(v[0:3]) * fxanim.NODE_PLACE, [pos[0], -pos[1], pos[2]], atol=1e-4))
                self.assertTrue(np.allclose(v[6:9], sc, atol=1e-4))
                self.assertAlmostEqual(v[9], al, places=4)

    def _model(self):
        from d5lib import skills
        from d5lib.gamefs import GameFS
        roots = glob.glob(str(PROJECT / "Disgaea Source/Disgaea 5 Complete (Steam *)"))
        if not roots:
            self.skipTest("Disgaea 5 source copy not present")
        return Path(roots[0]), d1ceffects.to_d5(self.eff, skills.load_effect(GameFS(roots[0]).read, 1200),
                                                colour=(1, 1, 2.44, 0.7))

    def test_vertex_colour_as_the_game_reads_it(self):
        """D1CFX2: the colour D5's shaders get from the model, through the game's own build step (0x1402fa0a0) run
        under Unicorn: the spawn tint (1, 1, 2, 0.7), not FX1's lime (1, 2, 0.7, 1) from R,G,B,A floats."""
        try:
            import unicorn  # noqa: F401
        except ImportError:
            self.skipTest("unicorn not installed")
        from d5lib import fxarena, obf
        root, model = self._model()
        exe = (root / "disgaea5.exe").read_bytes()
        v = np.asarray(obf.ObfFile(model.to_bytes()).vertices(), "<f4")
        facts = fxarena.exe_facts(exe)
        rgba = fxarena.shader_vertex_rgba(fxarena.gpu_vertices(exe, v.tobytes(), facts))
        self.assertTrue(np.allclose(rgba, [127 / 255 * 1.992188, 127 / 255 * 1.992188, 1.992188, 88 / 255 * 1.992188],
                                    atol=1e-3), rgba[0])
        self.assertGreater(rgba[0, 2], 1.9 * rgba[0, 1])                         # blue doubled (group alpha 254 x 0.7 -> byte 88)
        # negative control: the D1CFX1 layout (R, G, B, A floats) gives green doubled -- the lime seen live
        old = v.copy()
        old[:, 9:13] = obf.vcol_rgba(v)
        bad = fxarena.shader_vertex_rgba(fxarena.gpu_vertices(exe, old.tobytes(), facts))
        self.assertGreater(bad[0, 1], 1.9 * bad[0, 0])
        self.assertLess(bad[0, 2], 0.8)

    def test_node_place_as_the_game_reads_it(self):
        """D1CFX2: the game's place of each node (file channel x 10, y x -10) equals the source place; the D1CFX1
        model (places in model units) lands 10 x too far -- the glows over the map edge seen live"""
        from d5lib import fxanim, obf
        _root, model = self._model()
        a = fxanim.read(obf.ObfFile(model.to_bytes()))
        worst, fx1 = 0.0, 0.0
        for t in (6, 20, 40, 60):
            for i, _m, pos, _r, _s, _al in self.eff.pose(t):
                v = np.array(a.values(i, t)[0:3])
                game = v * np.array([10.0, -10.0, 10.0])             # 0x1402fd7b0: x * 10, y * -10, z * 10
                src = np.array([pos[0], pos[1], pos[2]])                 # D1C y down = the game's y down
                worst = max(worst, np.abs(game - src).max())
                fx1 = max(fx1, np.abs(game * 10 - src).max())            # D1CFX1 stored the place x 10 larger
        self.assertLess(worst, 1e-4)
        self.assertGreater(fx1, 100.0)


if __name__ == "__main__":
    unittest.main()
