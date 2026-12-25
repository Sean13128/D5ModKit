"""D1CREBUILD8 (round 8): Terminus Omega on Disgaea 1's own stage. The stone field geometry and UVs (render.py mesh() of the research), the models swapped at c8 sub 0x0d,
the stage lens, the forest rule and the end block. Synthetic scripts and small synthetic pictures only (no game picture, no private source).
Each test says which round 7 behaviour it would catch: the commit before this round (ce8a129) has no depth 60, no wall heights, no model swap and no end block."""
import struct

import numpy as np
from PIL import Image

from d5lib import d1cscene as C
from d5lib import d1cstage as S
from tests.test_d1crebuild2 import c8, end, lower_tasks, cmds, wait

TOP, SIDE = Image.new("RGB", (128, 128), (200, 100, 50)), Image.new("RGB", (256, 256), (50, 100, 200))
NEAR = (0, 1)                                     # the two near vertex rows (z = -66 and -54)
PROFILE_B = (66, 66, 50, 24, 12, 8, 12, 25, 37, 54, 66, 66)


def heights(profile=None):
    h = np.zeros((12, 12))
    if profile is not None:
        for j in NEAR:
            h[:, j] = profile
    return h


def field(h=None, halved=False):
    return S.field_effect(TOP, SIDE, heights(None) if h is None else h, halved)


def uv_pairs(mesh, start):
    return mesh.uvs[start:start + 3] * 128


# ------------------------------------------------------------ UVs exactly as render.py mesh()
def test_top_uvs_of_the_first_and_last_block_follow_render_py():
    top = field().meshes[0]
    # block (0, 0): grid cell 5, 5: u0 = (5 % 4) * 32 = 32, v0 = (128 - 32) % 256 = 96; corners 0.5 and 31.5 texels in
    assert np.allclose(uv_pairs(top, 0), [[32.5, 96.5], [63.5, 96.5], [32.5, 127.5]])
    # block (10, 10): grid cell 15, 15: u0 = 96, v0 = (128 - 96) % 256 = 32
    assert np.allclose(uv_pairs(top, 120 * 12), [[96.5, 32.5], [127.5, 32.5], [96.5, 63.5]])


def test_side_uvs_of_the_first_and_last_block_follow_render_py():
    side = field().meshes[1]
    # first block k = 0 (g = 5): the first face u0 = (5 % 4) * 32 = 32, v from 8.5 to 127.5
    assert np.allclose(uv_pairs(side, 0), [[32.5, 8.5], [63.5, 8.5], [32.5, 127.5]])
    # the second face of the first block: u0 = (-32 - 128) % 256 = 96
    assert np.allclose(uv_pairs(side, 12), [[96.5, 8.5], [127.5, 8.5], [96.5, 127.5]])
    # last block k = 10 (g = 15): first face u0 = 96, second face u0 = (-96 - 128) % 256 = 32
    n = len(side.uvs)
    assert np.allclose(uv_pairs(side, n - 48), [[96.5, 8.5], [127.5, 8.5], [96.5, 127.5]])
    assert np.allclose(uv_pairs(side, n - 36), [[32.5, 8.5], [63.5, 8.5], [32.5, 127.5]])


def test_every_uv_is_halved_in_a_later_model():
    half = field(halved=True)
    top, side = half.meshes
    # the numbers of render.py mesh(): the same corners times 0.5 (REBUILD: k_uv = 0.5)
    assert np.allclose(uv_pairs(top, 0), np.array([[32.5, 96.5], [63.5, 96.5], [32.5, 127.5]]) * .5)
    assert np.allclose(uv_pairs(side, 0), np.array([[32.5, 8.5], [63.5, 8.5], [32.5, 127.5]]) * .5)
    assert top.uvs[:, 0].max() < .5 and top.uvs.max() < .63 and side.uvs.max() < .64                       # the picture is read at half the scale (whole pages are added back, never past 1)
    assert field(halved=False).meshes[0].uvs.max() > .9


def test_uvs_stay_inside_the_picture_whatever_the_wrap_mode():
    for m in field(halved=False).meshes + field(heights(PROFILE_B), True).meshes:
        assert m.uvs.min() >= 0 and m.uvs.max() <= 1


# ------------------------------------------------------------ heights and depth
def test_wall_a_raises_the_two_near_rows_to_66():
    p = field(heights((66,) * 12)).meshes[0].positions
    assert p[:, 1].min() == -66 and p[:, 1].max() == 0                      # D1C frame, y down: a wall is negative y
    assert set(np.unique(p[:, 1])) == {-66.0, 0.0}
    assert set(np.unique(p[p[:, 1] == -66][:, 2])) == {-66.0, -54.0}


def test_wall_b_follows_the_profile_on_both_rows():
    p = field(heights(PROFILE_B)).meshes[0].positions
    for j, z in zip(NEAR, (-66.0, -54.0)):
        for i, want in enumerate(PROFILE_B):
            col = p[(p[:, 0] == -66.0 + 12 * i) & (p[:, 2] == z)]
            assert col.size and np.allclose(col[:, 1], -want), (i, j)


def test_sides_reach_down_to_minus_60_and_the_depth_is_60():
    assert S.DEPTH == 60
    side = field().meshes[1].positions
    assert side[:, 1].max() == 60 and side[:, 1].min() == 0                  # y down: the bottom is 60 below the top (round 7: 6)
    assert field(heights(PROFILE_B)).meshes[1].positions[:, 1].min() == -66  # the side starts at the wall's top corner
    assert len(field().meshes[0].positions) == 121 * 12


def test_op70_code_12_raises_the_four_corners_and_heights_add_up():
    h = S.wall_heights([(-5, -5, -66)])
    assert h[0, 0] == h[1, 0] == h[0, 1] == h[1, 1] == 66 and h.sum() == 4 * 66
    assert S.wall_heights([(-5, -5, -66), (-5, -5, 20)])[0, 0] == 46


def test_to_d5_argb_option_is_off_by_default():
    import inspect
    from d5lib import d1ceffects
    assert inspect.signature(d1ceffects.to_d5).parameters["argb_up_to"].default == 0          # round 7's DXT5 for every picture


def test_to_d5_stores_small_pictures_as_argb_when_asked():
    import glob
    from pathlib import Path
    from d5lib import d1ceffects, obf, skills
    from d5lib.gamefs import GameFS
    roots = glob.glob(str(Path(__file__).resolve().parents[2] / "lab/D5/Disgaea Source/Disgaea 5 Complete (Steam *)")) or glob.glob(str(Path(__file__).resolve().parents[1] / "Disgaea Source/Disgaea 5 Complete (Steam *)"))
    if not roots:
        import pytest
        pytest.skip("Disgaea 5 source copy not present")
    base = skills.load_effect(GameFS(roots[0]).read, 1200)
    plain = obf.ObfFile(d1ceffects.to_d5(field(), base, per_part=True).to_bytes())
    argb = obf.ObfFile(d1ceffects.to_d5(field(), skills.load_effect(GameFS(roots[0]).read, 1200), per_part=True, argb_up_to=512 * 512).to_bytes())
    assert {t.format_name for t in plain.textures} == {"DXT5"} and {t.format_name for t in argb.textures} == {"ARGB8888"}


# ------------------------------------------------------------ the scene: models, lens, end block
def stage_effects(calls):
    keys = [S.model_key(S.wall_heights([]), False)] + [S.model_key(S.wall_heights(calls[:k + 1]), True) for k in range(len(calls))]
    fx = {C.STAGE_FIELD: dict(d5=9100, frames=900), C.STAGE_BACKDROP: dict(d5=9101, frames=900)}
    for n, k in enumerate(keys):
        fx[k] = dict(d5=9200 + n, frames=900)
    return fx


def op70(x, z, dh):
    return (0x70, struct.pack("<BhhBh", 0, x, z, 12, dh))


def scene(skip_end=False):
    calls = [(-5, -5, -66), (-4, -5, 10)]
    ev = [c8(0x09, 1), c8(0x0A, 151), wait(10), op70(*calls[0]), c8(0x0D), wait(10), op70(*calls[1]), c8(0x0D), wait(10)]
    ev += [] if skip_end else [c8(0x0B, 151)]
    ev += [end()]
    return lower_tasks({2000005: ev}, new_cmds=True, round6=True, round7=True, effects=stage_effects(calls)), calls


def test_the_stage_lens_is_5590_and_back_to_0():
    low, _ = scene()
    assert C.STAGE_LENS == 5590
    assert [(t, a) for t, a in cmds(low, 0x3250)][0] == (0, [0, 5590])
    assert cmds(low, 0x3250)[-1][1] == [0, 0]


def test_models_swap_on_the_source_ticks_and_the_old_one_ends_on_the_same_tick():
    low, _ = scene()
    loads = {a[0]: (t, a[1]) for t, a in cmds(low, 0x3C00)}
    shows = [(t, a[0]) for t, a in cmds(low, 0x3C10)]
    ends = [(t, a[0]) for t, a in cmds(low, 0x3C02)]
    flat, wall1, wall2 = [s for s, (t, d) in sorted(loads.items(), key=lambda kv: kv[1][1]) if loads[s][1] in (9200, 9201, 9202)]
    assert [s for _t, s in shows if s in (flat, wall1, wall2)] == [flat, wall1, wall2]
    t_swap1 = next(t for t, s in shows if s == wall1); t_swap2 = next(t for t, s in shows if s == wall2)
    assert (t_swap1, flat) in ends and (t_swap2, wall1) in ends                  # the old one ends on the tick the new one shows
    assert loads[wall1][0] < t_swap1 and loads[wall2][0] <= t_swap2              # loaded ahead, not at the swap
    assert (t_swap1, t_swap2) == (11, 22)                                        # the c8 sub 0x0d ticks of the script (10 wait ticks + the c8's own tick)


def test_the_models_of_the_walls_are_the_ones_op70_builds():
    low, calls = scene()
    d5 = [a[1] for _t, a in cmds(low, 0x3C00) if a[1] in (9200, 9201, 9202)]
    assert d5 == [9200, 9201, 9202]


def test_end_block_frees_every_stage_slot_and_restores_when_the_scene_is_left_inside_the_stage():
    low, _ = scene(skip_end=True)                                # no c8 sub 0x0b: a skip leaves the scene here
    last = max(t for t, *_ in low.out)
    freed = {a[0] for t, a in cmds(low, 0x3C02) if t == last}
    loaded = {a[0] for t, a in cmds(low, 0x3C00)}
    assert loaded and loaded <= freed | {a[0] for t, a in cmds(low, 0x3C02) if t < last}
    assert (last, [0, 0]) in cmds(low, 0x3250) and (last, [0, 0]) in cmds(low, 0x3230)
    assert [a[0] for t, a in cmds(low, 0x0104) if t == last][-2:] == [C.STOCK_STAGE_BACK1, C.STOCK_STAGE_BACK2]


def test_end_block_is_there_with_the_normal_end_too():
    low, _ = scene()
    last = max(t for t, *_ in low.out)
    freed = {a[0] for t, a in cmds(low, 0x3C02) if t == last}
    assert {a[0] for t, a in cmds(low, 0x3C00)} <= freed | {a[0] for t, a in cmds(low, 0x3C02) if t < last}
    assert (last, [0, 0]) in cmds(low, 0x3250)


# ------------------------------------------------------------ the forest rule
def hits(orig, dirs, tris):
    e1, e2 = tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    best = np.full(len(dirs), np.inf)
    for i in range(len(tris)):
        p = np.cross(dirs, e2[i]); det = p @ e1[i]
        ok = np.abs(det) > 1e-9; inv = np.where(ok, 1 / np.where(ok, det, 1), 0)
        tv = orig - tris[i, 0]; u = (p @ tv) * inv; q = np.cross(tv, e1[i]); v = (dirs @ q) * inv; t = (q @ e2[i]) * inv
        best = np.where(ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-6) & (t < best), t, best)
    return best


def forest_triangles(**kw):
    eff = S.backdrop_effect(Image.new("RGB", (64, 36)), **kw)
    return np.concatenate([m.positions.reshape(-1, 3, 3) for m in eff.meshes])


def test_forest_surrounds_every_camera_of_the_battle_and_never_stands_in_front_of_the_stage():
    stage = np.array([[x, 0, z] for x in (-66, 0, 66) for z in (-66, 0, 66)], float)
    for pitch, yaw, dist in ((-30, 45, 700), (-30, 45, 900), (-20, 135, 700), (-45, 20, 800)):
        p, y = np.radians(pitch), np.radians(yaw)
        fwd = np.array([np.cos(p) * np.sin(y), -np.sin(p), np.cos(p) * np.cos(y)])
        eye = -dist * fwd
        tris = forest_triangles(views=[dict(eye=list(eye), pitch=float(pitch), yaw=float(yaw), p=23.70, shift=[0.0, 0.0])])      # the patch of the view the camera is at
        right = np.cross([0, -1, 0], fwd); right /= np.linalg.norm(right); down = np.cross(fwd, right)
        P = 23.70                                                  # the stage lens 5590: p = 1 / tan(fov / 2)
        g = np.linspace(-1, 1, 7)
        d = np.array([fwd + a / (P * .5625) * right + b / P * down for a in g for b in g]); d /= np.linalg.norm(d, axis=1, keepdims=True)
        assert np.isfinite(hits(eye, d, tris)).all()                            # no ray goes past the forest's edge or through it
        to = stage - eye; n = np.linalg.norm(to, axis=1); to /= n[:, None]
        assert not (hits(eye, to, tris) < n).any()                              # nothing between the camera and the stage


def test_forest_radius_of_round_7_fails_the_rule():
    tris = forest_triangles()
    assert S.FOREST_RADIUS > 1000                                               # round 7: 140 (the eye was outside the cylinder)
    assert (np.hypot(tris[..., 0], tris[..., 2]).max() > 1000)
