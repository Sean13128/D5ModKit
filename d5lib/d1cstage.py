"""D1CREBUILD8: the separate stage of Terminus Omega (c8 sub 0x09 / 0x0a / 0x0d, op 70) as D5 effect models, built from pictures the caller hands in
(the kit holds no game picture).

Field (what FUN_71000bc958 / 71000bcad8 / 710007e0fc write, read in the Disgaea 1 Complete decompile and checked against captured frames,
TERMINUS1 REPORT): 11 x 11 blocks of 12 units, x and z from -66 to 66, the tops at the ground, the four outer sides down 60 units.
  tops : one 32 / 128 tile of the page per block, u0 = (column mod 4) * 32, v0 = (128 - (row mod 4) * 32) mod 256, half a texel in from each edge
         (u0 + 0.5 .. u0 + 31.5), divided by 128 (a page is read as 128 wide: the page is 256, so a tile is a quarter of it); v0 sits at the higher-z edge
  sides: the same u0 rules per face, v from 8.5 to 127.5 (of 128) stretched over the whole side, whatever its height
  every UV is halved once the first c8 sub 0x0d has run (the rebuild calls the mesh with scale 1.0 instead of 2.0, a quirk of the port the capture shows)
  op 70 (code 12) raises the four corner vertices of the named block by its height change; the mesh is rebuilt only at c8 sub 0x0d.
The four models of the scene are flat, wall A, wall B and flat-halved (`model_key`), swapped at the c8 0d ticks.
UVs are wrapped into 0..1 here (the one place the source's repeat wrap matters is v0 = 128), so the models do not depend on the texture wrap mode.
Units: D1C model units, y down (d1ceffects.to_d5 turns them). One panel is 12 units. `heights` are above the top (up is positive)."""
import numpy as np

from . import d1ceffects as fx

PANEL = 12.0
BLOCKS = 11
VERTS = BLOCKS + 1
DEPTH = 60.0          # the sides reach 60 units below the tops (the block depth 0x3c = 60 in the source's own units; round 7 had 6)
TILE = 32.0           # a tile is 32 of the 128 texel units a UV is divided by
UV_UNITS = 128.0
FIELD_CELL0 = 5       # the field covers grid cells 5 .. 15 on both axes (c8 0a 151: cell x = 5 + column)
FRAMES = 900          # the model lasts longer than the scene; the scene ends it (3c02) when c8 0b / the scene's end comes


def wall_heights(calls, code12=True):
    """op 70 calls [(x, z, change)] in the order they ran -> the 12 x 12 vertex heights [ix, iz] above the top, 0 = flat.
    x and z are panels from the stage centre (block column x + 5 is the block at -66 + 12 (x + 5)), change is in units, negative = up
    (FUN_7100080a0c code 12: all four corners of the named block). A corner outside the 12 x 12 grid is not written."""
    h = np.zeros((VERTS, VERTS))
    for x, z, change in calls:
        for i in (x + 5, x + 6):
            for j in (z + 5, z + 6):
                if 0 <= i < VERTS and 0 <= j < VERTS:
                    h[i, j] -= change
    return h


def model_key(heights, halved, quarter=0):
    """a hashable name for one of the stage's models. `quarter` (D1CREBUILD8): the facing quadrant of the body the model is for (0 = the key of round 7 and of the
    first build of round 8, unchanged)"""
    key = ("stage", bool(halved), tuple(float(v) for v in np.asarray(heights, float).reshape(-1)))
    return key + (int(quarter) % 4,) if quarter % 4 else key


def forest_key(quarter=0):
    """the forest's name in the effect table: the plain int of round 7 for quadrant 0, else ("forest", quadrant)"""
    return ("forest", int(quarter) % 4) if quarter % 4 else FOREST_ID


FOREST_ID = 900002


def turn(pos, quarter):
    """D1CREBUILD8: the model turned `quarter` quarter turns about the vertical axis through the stage centre, the way Disgaea 1 turns the scene for the facing quadrant q
    (the script's own camera turn by +90 q degrees at its start, op 2a, and op 70's block: FUN_7100098370 case 'p' turns (x, z) by the task's facing angle,
    90 degrees: (z, -x), exactly as case ',' does for the camera aim offset). `quarter` is the D1C quadrant of the body (d1cscene.Lowering.quadrant, build_d1c.quadrant_of),
    so a point (x, z) goes to (z, -x) once per quarter; the camera's azimuth atan2(x, z) grows by 90 q, in the body of D5 facing f = (4 - q) % 4 it falls by 90 f"""
    p = np.array(pos, float)
    for _ in range(int(quarter) % 4):
        p = np.stack([p[..., 2], p[..., 1], -p[..., 0]], -1)
    return p


def _effect(meshes):
    parts, tracks = [], []
    for i in range(len(meshes)):
        for f in (0, FRAMES):
            row = np.zeros(16)
            row[8:11] = 100.0          # scale 1.0 (file value x 0.01)
            row[12] = f
            tracks.append(row)
        parts.append(fx.Part(-1, 2 * i, 2, i, 0, 0, 0, 0))
    return fx.Effect(parts, np.array(tracks), [], meshes, FRAMES, ())


def _quad(p0, p1, p2, p3, uv0, uv1, uv2, uv3):
    """one quad as the source cuts it, triangles (0, 1, 2) and (2, 1, 3) of [p0, p1, p2, p3], and both faces of each (the cull rule of the D5 loader
    is not known, so the quad is drawn from both sides)"""
    v = [p0, p1, p2, p2, p1, p3]
    t = [uv0, uv1, uv2, uv2, uv1, uv3]
    return v + [v[0], v[2], v[1], v[3], v[5], v[4]], t + [t[0], t[2], t[1], t[3], t[5], t[4]]


def _wrap(uv):
    """UVs shifted by whole pages into 0..1: a tile never crosses the page edge (its v0 = 128 puts it at 1.004 .. 1.246, which is 0.004 .. 0.246)"""
    uv = np.asarray(uv, float)
    return uv - np.floor(uv.min(0) + 1e-9)


def field_geometry(heights=None, halved=False):
    """(top positions, top uvs, side positions, side uvs) of the field, vertex for vertex as TERMINUS1 render.py mesh(): positions D1C model units
    (y down: the top of a vertex of height h is at y = -h, the side bottom at y = DEPTH)."""
    hv = np.zeros((VERTS, VERTS)) if heights is None else np.asarray(heights, float)
    k_uv = 0.5 if halved else 1.0
    half = BLOCKS * PANEL / 2

    def V(i, j):
        return (i * PANEL - half, -hv[i, j], j * PANEL - half)

    tv, tt, sv, st = [], [], [], []
    for i in range(BLOCKS):
        for j in range(BLOCKS):
            gx, gz = i + FIELD_CELL0, j + FIELD_CELL0
            u0, v0 = (gx % 4) * TILE, (UV_UNITS - (gz % 4) * TILE) % 256
            u = ((u0 + .5) / UV_UNITS, (u0 + 31.5) / UV_UNITS)
            v = ((v0 + .5) / UV_UNITS, (v0 + 31.5) / UV_UNITS)
            uv = [(u[0], v[0]), (u[1], v[0]), (u[0], v[1]), (u[1], v[1])]
            uv = _wrap(np.array(uv) * k_uv)
            p, t = _quad(V(i, j + 1), V(i + 1, j + 1), V(i, j), V(i + 1, j), *uv)
            tv += p; tt += t
    for k in range(BLOCKS):
        g = k + FIELD_CELL0
        for a, b, u0 in (((k, 0), (k + 1, 0), (g % 4) * TILE), ((k + 1, BLOCKS), (k, BLOCKS), (-(g % 4) * TILE - UV_UNITS) % 256),
                         ((0, k + 1), (0, k), (-(g % 4) * TILE - UV_UNITS) % 256), ((BLOCKS, k), (BLOCKS, k + 1), (g % 4) * TILE)):
            A, B = V(*a), V(*b)
            u = ((u0 + .5) / UV_UNITS, (u0 + 31.5) / UV_UNITS)
            uv = _wrap(np.array([(u[0], 8.5 / UV_UNITS), (u[1], 8.5 / UV_UNITS), (u[0], 127.5 / UV_UNITS), (u[1], 127.5 / UV_UNITS)]) * k_uv)
            p, t = _quad(A, B, (A[0], DEPTH, A[2]), (B[0], DEPTH, B[2]), *uv)
            sv += p; st += t
    return np.array(tv, float), np.array(tt, float), np.array(sv, float), np.array(st, float)


def field_effect(top_img, side_img, heights=None, halved=False, quarter=0):
    """top_img: page 1 of start.dat member 96 (256 x 256, the tops); side_img: its page 3 (the rock, all four sides). heights: the 12 x 12 vertex
    heights (wall_heights), None = flat; halved: every UV halved (the models after the first c8 0d)."""
    tp, tu, sp, su = field_geometry(heights, halved)
    tp, sp = turn(tp, quarter), turn(sp, quarter)
    g = lambda n: fx.Group((255, 255, 255, 255), 0, n, 0, 0)
    top = fx.Mesh(tp, tu, [g(len(tp))], [top_img], [dict(kind="stage top")])
    side = fx.Mesh(sp, su, [g(len(sp))], [side_img], [dict(kind="stage side")])
    return _effect([top, side])


# the forest: backdrop 5 is a picture fixed to the screen in the source (c8 0c 5, FUN_71000b22fc); no camera-fixed model can be proven in Disgaea 5
# (3cd8 only turns a world model to face the camera), so it is a cylinder round the stage that every camera of the scene stays inside, with the picture mirrored
# from tile to tile, plus one flat patch per fitted view (`views`): the picture on a plane behind the stage, mapped as the screen of that view maps it, so the
# camera that made the view sees the screen-fixed picture itself and a camera near it sees it moved a little.
FOREST_RADIUS = 1600.0
FOREST_LOW, FOREST_HIGH = -1200.0, -200.0       # heights of the cylinder's band above the stage top: every ray of the scene's cameras lands at -1101 .. -306 (the cameras look down)
FOREST_COLS, FOREST_ROWS = 24, 5
PATCH_DISTANCE = 1450.0                          # a patch plane is this far from the stage centre along the view's heading (inside the cylinder up to 676 units sideways)
PATCH_CELLS = 3                                  # 3 x 3 screens: the picture and its mirrored neighbours, so a camera that has moved off the view still sees picture


def view_basis(view):
    """eye, forward, right, down (D1C frame, y down) and projection scale of a view dict(eye, pitch, yaw, p): pitch / yaw are the D1C camera angles in degrees (battle view -30, 45)"""
    p, y = np.radians(view["pitch"]), np.radians(view["yaw"])
    fwd = np.array([np.cos(p) * np.sin(y), -np.sin(p), np.cos(p) * np.cos(y)])
    right = np.cross([0, 1, 0], fwd); right /= np.linalg.norm(right)
    down = np.cross(fwd, right)
    return np.asarray(view["eye"], float), fwd, right, down, float(view["p"])


def patch_point(view, u, v, distance=PATCH_DISTANCE):
    """the point of the patch plane the view's screen position (u, v) in 0..1 (0, 0 = top left) looks at: the plane stands `distance` from the stage centre across the view's heading.
    view["shift"] = (du, dv) moves the picture on the plane by that part of a screen (the picture position the view was fitted at)"""
    eye, fwd, right, down, P = view_basis(view)
    du, dv = view.get("shift", (0.0, 0.0))
    u, v = u + du, v + dv
    d = fwd + (2 * u - 1) / (P * 0.5625) * right + (2 * v - 1) / P * down
    h = np.array([fwd[0], 0.0, fwd[2]]); h /= np.linalg.norm(h)
    t = (distance - eye @ h) / (d @ h)
    return eye + d * t


def forest_geometry(views=(), radius=FOREST_RADIUS, low=FOREST_LOW, high=FOREST_HIGH, cols=FOREST_COLS, rows=FOREST_ROWS, distance=PATCH_DISTANCE):
    """positions (D1C model units, y down) and uvs of the forest: the cylinder first (cols x rows tiles, the picture mirrored from one to the next), then the patches
    (drawn after it, in front of its wall), seen from inside and outside. Every UV is in 0..1."""
    v, t = [], []
    for r in range(rows):
        y0, y1 = high + (low - high) * r / rows, high + (low - high) * (r + 1) / rows
        for k in range(cols):
            a0, a1 = 2 * np.pi * k / cols, 2 * np.pi * (k + 1) / cols
            u0, u1 = (1.0, 0.0) if k % 2 else (0.0, 1.0)
            v0, v1 = (1.0, 0.0) if r % 2 else (0.0, 1.0)
            p = lambda a, y: (radius * np.sin(a), -y, radius * np.cos(a))
            vv, tt = _quad(p(a0, y0), p(a1, y0), p(a0, y1), p(a1, y1), (u0, v0), (u1, v0), (u0, v1), (u1, v1))
            v += vv; t += tt
    n = PATCH_CELLS
    for view in views:
        for j in range(-(n // 2), n // 2 + 1):
            for i in range(-(n // 2), n // 2 + 1):
                corners = [patch_point(view, i + du, j + dv, distance) for dv in (0, 1) for du in (0, 1)]       # top-left, top-right, bottom-left, bottom-right
                uv = [(abs(du) if i % 2 == 0 else 1 - du, abs(dv) if j % 2 == 0 else 1 - dv) for dv in (0, 1) for du in (0, 1)]
                vv, tt = _quad(*[tuple(c) for c in corners], *uv)
                v += vv; t += tt
    return np.array(v, float), np.array(t, float)


def backdrop_effect(img, views=(), quarter=0, **kw):
    """the forest picture (member 27 cut to what the screen shows) on the cylinder and the patches of `views`: one mesh, the cylinder's triangles first"""
    pos, uv = forest_geometry(views, **kw)
    pos = turn(pos, quarter)
    m = fx.Mesh(pos, uv, [fx.Group((255, 255, 255, 255), 0, len(pos), 0, 0)], [img], [dict(kind="stage backdrop")])
    return _effect([m])
