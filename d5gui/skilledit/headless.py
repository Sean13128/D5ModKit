"""Headless OpenGL driver for the kit's skill and asset previews (no window).

The skill editor's preview is d5lib.stage (the game's scripts and rules) + d5gui.skilledit.glrender (the game's
drawing on the GPU).  This module makes the same pipeline usable from scripts and tools without the editor:

    from d5gui.skilledit import headless
    gl = headless.GL()                                  # one offscreen OpenGL 4.1 context (no window)
    view = headless.SkillView(gl, fs, mods=mods, skill=10533)   # a skill or a raw script event
    rgb = view.paint(tick)                              # (h, w, 3) uint8, top row first
    img = Image.fromarray(rgb)

Rendering needs a real OpenGL 4.1 driver: on macOS use the default cocoa platform (never QT_QPA_PLATFORM=offscreen,
which has no OpenGL); Qt's offscreen surface means no window is shown.  `GL()` raises a clear error when no GL
context can be made.
"""
from __future__ import annotations

import math
import os

# keep the (windowless) Qt application out of the Dock / menu bar on macOS; read by the cocoa platform plugin when
# QGuiApplication is created
os.environ.setdefault("QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM", "1")

import numpy as np

_APP = None
_PLATFORM_ERROR = (
    "no OpenGL 4.1 context: this needs a display driver.  On macOS do not set QT_QPA_PLATFORM=offscreen "
    "(Qt's offscreen platform has no OpenGL); run with the default cocoa platform."
)


def ensure_app(argv=None):
    """the one QGuiApplication of this process (needed before any QOpenGL object)"""
    global _APP
    if _APP is None:
        from PyQt6.QtGui import QGuiApplication
        _APP = QGuiApplication.instance() or QGuiApplication(list(argv or ["d5view"]))
    return _APP


class GL:
    """one offscreen OpenGL 4.1 core context, current on a hidden surface for the whole process"""

    def __init__(self, argv=None):
        ensure_app(argv)
        from PyQt6.QtGui import QOffscreenSurface, QOpenGLContext, QSurfaceFormat
        from PyQt6.QtOpenGL import QOpenGLVersionFunctionsFactory, QOpenGLVersionProfile
        fmt = QSurfaceFormat()
        fmt.setVersion(4, 1)
        fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        fmt.setDepthBufferSize(24)
        QSurfaceFormat.setDefaultFormat(fmt)
        surf = QOffscreenSurface()
        surf.setFormat(fmt)
        surf.create()
        if not surf.isValid():
            raise RuntimeError(_PLATFORM_ERROR + "  (offscreen surface invalid; platform=%r)"
                               % os.environ.get("QT_QPA_PLATFORM"))
        ctx = QOpenGLContext()
        ctx.setFormat(fmt)
        if not ctx.create():
            raise RuntimeError(_PLATFORM_ERROR + "  (context creation failed; platform=%r)"
                               % os.environ.get("QT_QPA_PLATFORM"))
        if not ctx.makeCurrent(surf):
            raise RuntimeError(_PLATFORM_ERROR + "  (makeCurrent failed; platform=%r)"
                               % os.environ.get("QT_QPA_PLATFORM"))
        prof = QOpenGLVersionProfile()
        prof.setVersion(4, 1)
        prof.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
        fns = QOpenGLVersionFunctionsFactory.get(prof, ctx)
        if fns is None:
            raise RuntimeError(_PLATFORM_ERROR + "  (no OpenGL 4.1 functions)")
        fns.initializeOpenGLFunctions()
        self.fns = fns
        self._keep = (surf, ctx, prof)
        self.width, self.height = None, None
        self._fbo = None

    def target(self, w, h):
        """an offscreen framebuffer of w x h (reused while the size is unchanged)"""
        from PyQt6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat
        w, h = int(w), int(h)
        if self._fbo is not None and (self.width, self.height) == (w, h):
            return self._fbo
        ff = QOpenGLFramebufferObjectFormat()
        ff.setAttachment(QOpenGLFramebufferObject.Attachment.CombinedDepthStencil)
        self._fbo = QOpenGLFramebufferObject(w, h, ff)
        self.width, self.height = w, h
        return self._fbo

    def read(self, fbo, w, h):
        """current framebuffer pixels as (h, w, 3) uint8 RGB (top row first)"""
        from PyQt6.QtGui import QImage
        self.fns.glFinish()
        img = fbo.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        ptr = img.constBits()
        ptr.setsize(img.sizeInBytes())
        stride = img.bytesPerLine()
        a = np.frombuffer(ptr, np.uint8, count=stride * img.height()).reshape(img.height(), stride)
        rgb = a[:, :w * 4].reshape(img.height(), w, 4)[:, :, :3]
        return np.ascontiguousarray(rgb)

    def done(self):
        try:
            from PyQt6.QtGui import QOpenGLContext
            QOpenGLContext.currentContext().doneCurrent()
        except Exception:
            pass


def owner_read_for(mods):
    """read a virtual file from the enabled mods (last enabled wins), or None: what the editor's preview overlays"""
    if not mods:
        return None

    def owner_read(vp):
        for m in reversed(mods):
            try:
                if m.has_file(vp):
                    return m.read_file(vp)
            except Exception:
                continue
        return None
    return owner_read


def class_sprites(fs, mods):
    """{class id: sprite number} from char.dat with the mods' rows: cmd_6402 names a class, not a sprite.  The two are
    the same number for most of the game's own classes and never for an imported one (Spirit (D4): 14550 -> 2260)"""
    from d5lib import database, dbpatch
    t = database.load_table("char.dat", fs.read(f"{dbpatch.DB_ARCHIVE}/char.dat"))
    for m in mods:
        try:
            p = m.load_patch("db", "char.dat.json")
            if p:
                dbpatch.apply_patch(t, p)
        except Exception:
            pass
    return {int(r["id"]): int(r["sprite_id"]) for r in t.rows}


class SkillView:
    """a skill (magic.dat id) or script event simulated and ready to draw with the kit's preview.

    fs, mods: GameFS and the mods' Mod objects (enabled + any extra mod folders).  caster / target: sprite numbers
    (looked up in the enabled mods).  map_id: battle map id, or None for the flat stage (grid off).  show_area:
    the editor's hit-panel overlay (off by default: the game does not draw it while the skill plays).
    """

    def __init__(self, gl, fs, mods=(), owner_read=None, *, skill=None, event=None, caster=10, target=2010,
                 caster_palette=0, target_palette=0, facing=0, distance=1.0, map_id=None, panel=None,
                 show_area=False, show_grid=False, enemies=None, weapon=None, width=1280, height=720,
                 loading=True):
        from d5lib import battlemap, choreo, particles, skillarea, skills, stage
        from d5lib import stage as stg
        from . import glview
        self.gl = gl
        self.width, self.height = int(width), int(height)
        self.fs = fs
        self.mods = list(mods)
        self.owner_read = owner_read if owner_read is not None else owner_read_for(self.mods)
        self.sc = skills.with_mods(fs, self.mods)
        if event is not None:
            self.skill = None
            self.root = int(event)
            self.name = f"event {self.root}"
        elif skill is not None:
            self.skill = int(skill)
            self.root = self.sc.root_of(self.skill)
            if self.root is None:
                w = skills.wrapper_id(self.skill, getattr(self.sc, "ovl_scripts", None))
                self.root = w if w in self.sc.ev else skills.DEFAULT_SCRIPT
            self.name = self._skill_name(self.skill)
        else:
            raise ValueError("SkillView needs skill= or event=")
        if self.root not in self.sc.ev:
            raise ValueError(f"event {self.root} is not in script.dat")
        # battle map
        self.map_id = map_id if map_id is not None else battlemap.DEFAULT_MAP
        if map_id is False or map_id == 0:
            self.map_id = None
        self.sr = glview.StageRenderer(fs, self.mods, self.owner_read)
        self.sr.class_sprites = class_sprites(fs, self.mods)
        self.sr.set_stage(self.map_id, tuple(int(x) for x in panel.split(",")) if isinstance(panel, str) else panel)
        self.sr.caster_sprite, self.sr.target_sprite = caster, target
        self.sr.caster_palette, self.sr.target_palette = caster_palette, target_palette
        self.sr.weapon = weapon
        self.sr.facing, self.sr.distance = int(facing), float(distance)
        self.sr.show_area = bool(show_area)
        self.sr.show_grid = bool(show_grid)
        self.area_desc = ""
        if self.skill is not None and self.skill < skills.CHOREO_MIN:
            self.sr.area = skillarea.area_for(*skillarea.load_tables(fs.read, self.mods), self.skill)
            self.area_desc = skillarea.describe(self.sr.area)
        en = enemies
        if en == "all" and self.sr.area is not None:
            self.sr.enemies = [(x, y) for x, y, k in self.sr.area.panels(self.sr.cursor())
                               if k != skillarea.USER_TO]
        elif isinstance(en, str) and en:
            self.sr.enemies = [tuple(int(v) for v in p.split(",")) for p in en.split(";") if p.strip()]
        elif en:
            self.sr.enemies = list(en)
        self.target_panels = self.sr.target_panels()
        ctx = choreo.Context(loading=bool(loading),
                             in_battle=tuple(s for s in (self.sr.caster_sprite, self.sr.target_sprite) if s))
        ctx.vars[60201] = int(facing)
        ctx.vars[62199] = int(caster)
        if self.skill is not None and self.skill < skills.CHOREO_MIN:
            ctx.vars[64000] = self.sr.target_distance()
        else:
            ctx.vars[64000] = max(1, int(round(float(distance))))
        ctx.vars.update(skillarea.target_vars(len(self.target_panels)))
        self.ctx = ctx
        self.timeline = choreo.simulate(self.sc.ev, self.root, ctx)
        self.length = self.timeline.length
        self.sr.particles = particles.ParticleSim(self.timeline.ops)
        self.sim = self.sr.bind(self.timeline)
        self.fbo = self.gl.target(self.width, self.height) if self.gl is not None else None

    def _skill_name(self, sid):
        try:
            from d5lib import database, dbpatch
            t = database.load_table("magic.dat", self.fs.read(f"{dbpatch.DB_ARCHIVE}/magic.dat"))
            for m in self.mods:
                try:
                    p = m.load_patch("db", "magic.dat.json")
                    if p:
                        dbpatch.apply_patch(t, p)
                except Exception:
                    pass
            for r in t.rows:
                if int(r["id"]) == int(sid):
                    return r.get("name_EN") or r.get("name_JP") or f"skill {sid}"
        except Exception:
            pass
        return f"skill {sid}"

    def paint(self, tick):
        """RGB uint8 array of the stage after frame `tick` (top row first)"""
        from d5lib import stage as stg
        if self.gl is None:
            raise RuntimeError("SkillView was made without a GL context (inspect only)")
        st = self.sim.at(int(tick))
        fbo = self.gl.target(self.width, self.height)
        fbo.bind()
        self.sr.gl.paint(self.gl.fns, self.width, self.height, st, stg.GameView(st, self.width / float(self.height)))
        rgb = self.gl.read(fbo, self.width, self.height)
        fbo.release()
        return rgb


# ---------------------------------------------------------------------------------------------- asset composition
def sprite_bounds(frames, pad=4):
    """bounds (x0, y0, x1, y1) in sprite pixels over several frames of [(file, DrawItem)]"""
    import math as _m
    pts = [np.asarray(it.quad, float) for fr in frames for _f, it in fr if it.cell.w and it.cell.h]
    if not pts:
        return -8.0, -8.0, 8.0, 8.0
    p = np.concatenate(pts)
    return (min(-4.0, _m.floor(p[:, 0].min()) - pad), min(-4.0, _m.floor(p[:, 1].min()) - pad),
            max(4.0, _m.ceil(p[:, 0].max()) + pad), max(4.0, _m.ceil(p[:, 1].max()) + pad))


def compose_items(items, bounds, scale=1.0, palette=0, resample="nearest", background=(0, 0, 0, 0),
                  zero_palette_for=None):
    """compose [(AnmFile, DrawItem)] of one sprite frame into a PIL RGBA image over `bounds` (sprite pixels).

    The game point-samples indexed ANM textures (0x1402f3650), so `resample='nearest'` (default) is the accurate
    default; pass 'bilinear' for the kit's old softer preview look."""
    from PIL import Image
    from d5lib import anm
    filt = Image.NEAREST if resample == "nearest" else Image.BILINEAR
    x0, y0, x1, y1 = bounds
    W = max(1, int(math.ceil((x1 - x0) * scale)))
    H = max(1, int(math.ceil((y1 - y0) * scale)))
    canvas = Image.new("RGBA", (W, H), tuple(background))
    caches = {}
    for f, it in items:
        c = it.cell
        if c.w == 0 or c.h == 0:
            continue
        try:
            variant = 0 if (zero_palette_for is not None and f is zero_palette_for) else palette
            src = anm._cell_image(f, it, variant, caches.setdefault(id(f), {}))
        except Exception:
            src = None
        if src is None:
            continue
        col = it.color
        if len(col) >= 4 and tuple(col[:4]) != (128, 128, 128, 255):
            arr = np.asarray(src, np.float32).copy()
            arr[..., :3] *= np.array(col[:3], np.float32) / 128.0
            arr[..., 3] *= col[3] / 255.0
            src = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")
        dst = (np.asarray(it.quad, float) - [x0, y0]) * scale
        e1, e2 = dst[1] - dst[0], dst[3] - dst[0]
        if abs(e1[0] * e2[1] - e1[1] * e2[0]) < 1e-6:
            continue
        try:
            Hm = anm._homography(dst, [(0, 0), (c.w, 0), (c.w, c.h), (0, c.h)])
        except np.linalg.LinAlgError:
            continue
        layer = src.transform((W, H), Image.PERSPECTIVE, data=tuple(Hm.reshape(-1)[:8]), resample=filt)
        canvas.alpha_composite(layer)
    return canvas
