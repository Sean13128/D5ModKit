"""Disgaea 1 Complete (Switch) battle effects -> D5 effect models (D1CFX1, offline).

Source: SUBDATA.DAT > start.dat member 33: u32 n, u32 data offset, u32 size[n], u16 id[n], then the records back to
back from the data offset.  Read by FUN_7100057404 (one 0x10e-byte instance per record, FUN_71000c74ac each).

Record (FUN_71000c74ac / FUN_71000c7764 / FUN_71000c7b04 / FUN_71000cbc8c):
  header 32 B   i32 0, i32 parts, i32 special part (-1), i32 tracks, i32 alpha keys, i32 mesh offset, i32 meshes, 0
  tracks        64 B each: f32 pos xyz (x0.1), pad, rot xyz (0.1 degree), pad, scale xyz (percent), pad, f32 frame, pad
  alpha keys    4 B each: u16 value (10000 = 1.0), u16 frame
  parts         14 B each: i16 parent + 1 (0 = none), i16 first track, i16 tracks, i16 mesh (-1 none; bit 15 a draw
                flag), u8 flags (bit 0 alpha always refreshed, bit 1 upright billboard: the drawer turns the part to
                the camera's yaw, FUN_71000c8480), u8 (low nibble 2 = alpha keys loop), i16 first key, i16 keys
  meshes        at the mesh offset, each: i32 triangles (24-bit), i32 4, i32 groups, i32 textures, i32 texture offset,
                i32 size to the next mesh, i32 vertex bytes, 0; groups 16 B each (u8 rgba colour, u16 texture + 1,
                u16 vertex count, u32, u8 blend, u8 uv scroll, 2 pad); f32 xyz positions; f32 uv pairs.
  textures      (at the texture offset): u32 word (size in 16 B units in bits 4..27, bit 31 = skip one, bits 28..30
                kind), u16 w, u16 h, u16 colours, u8 log2 w, u8 log2 h; kind < 3: 4/8-bit indexed, colours x 4 B
                palette stored B,G,R,A (FUN_71000c7764 swaps bytes 0 and 2 before the engine's R,G,B,A), then the
                pixels; kind >= 3: an "NMPLTEX1" texture at +16 (BC7, YKCMP type 4, Switch block-linear layout with
                the standard block height min(16, blocks high / 8)).

Evaluation (FUN_71000c7b04, checked against the routine run under Unicorn on the real bytes, tests/test_d1ceffects):
a part draws at frame t once t >= its first track frame; between two tracks a, b (a.frame <= t < b.frame) every
value is the straight line; after the last track it holds.  Position and scale are multiplied by the parent's
final scale (root: 1).  Alpha: 1.0 until the first key, straight lines between keys, then the last value (or the
loop).  Blend: the group's blend byte + 1 indexes the engine's blend table (0x710020b0c0): 2 = source alpha, one
(adding light).  Colour: group rgba x the effect group's tint (opcode 24; RGB over 255 halves all three and draws
x2, FUN_7100045344), alpha x the part's alpha.
An effect instance (FUN_7100053884 / FUN_7100056ee4) advances its frame by its speed each tick and ends after the
record's last track or key frame.
"""
from __future__ import annotations

import io
import math
import struct
from dataclasses import dataclass, field

import numpy as np

TRACK = 64
PART = 14


def records(member33: bytes) -> dict:
    """{effect id: record bytes} of start.dat member 33"""
    n, off = struct.unpack_from("<ii", member33, 0)
    sizes = struct.unpack_from(f"<{n}i", member33, 8)
    ids = struct.unpack_from(f"<{n}H", member33, 8 + 4 * n)
    out, o = {}, off
    for i, s in zip(ids, sizes):
        out[i] = member33[o:o + s]
        o += s
    return out


def deswizzle(data: bytes, wb: int, hb: int, bpp: int, block_height: int) -> bytes:
    """Tegra block-linear -> linear rows (units of bpp bytes: a BC block or a pixel)"""
    out = bytearray(wb * hb * bpp)
    gobs_w = (wb * bpp + 63) // 64
    for y in range(hb):
        base_y = (y // (8 * block_height)) * 512 * block_height * gobs_w + ((y % (8 * block_height)) // 8) * 512
        yy = ((y % 8) // 2) * 64 + (y % 2) * 16
        for x in range(wb):
            xb = x * bpp
            a = base_y + (xb // 64) * 512 * block_height + ((xb % 64) // 32) * 256 + ((xb % 32) // 16) * 32 + yy + (xb % 16)
            d = (y * wb + x) * bpp
            out[d:d + bpp] = data[a:a + bpp]
    return bytes(out)


def _bc7_image(px: bytes, w: int, h: int):
    from PIL import Image
    from .d4screenart import _dds_bc7
    im = Image.open(io.BytesIO(_dds_bc7(px, w, h)))
    im.load()
    return im.convert("RGBA")


def block_height(raw: bytes, hb: int, legacy: bool = False) -> int:
    """D1CREBUILD7: the Tegra block height (in GOBs) of a BC7 effect texture. The header stores it as log2 at +52 (value 0..3: 1, 2, 4, 8 GOBs; the game
    never uses more than 8, also for the 512 x 512 textures and the 1920 x 1080 backdrops). legacy=True is the rule of rounds 1 to 6 (a cap of 16 from the
    height alone), which differs only where the height is 128 blocks (the 512 x 512 textures): there it scrambles the picture into four half circles."""
    old = 1
    while old < 16 and old * 8 < hb:
        old *= 2
    if legacy:
        return old
    stored = raw[52] if len(raw) > 52 else 255
    return 1 << stored if stored <= 3 else min(old, 8)


def decode_texture(rec: bytes, at: int, legacy: bool = False):
    """(PIL RGBA image, info dict, bytes used) of the texture at `at`.  D1CSPECFX1: decoded as is; a red/blue exchange
    was tried and refused (it turned Divine Anger's yellow fire cyan, the source plays yellow)."""
    from PIL import Image
    from . import ykcmp
    w0 = struct.unpack_from("<I", rec, at)[0]
    kind = ((w0 << 1) & 0xFFFFFFFF) >> 29
    size = w0 & 0x0FFFFFF0
    if kind >= 3:
        raw = rec[at + 16:at + size]
        if raw[:8] != b"NMPLTEX1" or raw[20] != 6:
            raise ValueError("unsupported D1C effect texture")
        w, h = struct.unpack_from("<2I", raw, 24)
        px = ykcmp.decompress(raw[128:])
        hb = (h + 3) // 4
        bh = block_height(raw, hb, legacy)
        lin = deswizzle(px, (w + 3) // 4, hb, 16, bh)
        return _bc7_image(lin, w, h), dict(kind="BC7", w=w, h=h, block_height=bh), size
    w, h, n = struct.unpack_from("<hhh", rec, at + 4)
    pal = np.frombuffer(rec, np.uint8, 4 * n, at + 16).reshape(n, 4)[:, [2, 1, 0, 3]]      # stored B,G,R,A
    bits = 4 if n <= 16 else 8
    raw = np.frombuffer(rec, np.uint8, w * h * bits // 8, at + 16 + 4 * n)
    if bits == 4:
        idx = np.empty(w * h, np.uint8)
        idx[0::2], idx[1::2] = raw & 15, raw >> 4
    else:
        idx = raw.copy()
    return Image.fromarray(pal[idx.reshape(h, w)].astype(np.uint8), "RGBA"), dict(kind=f"{bits}-bit indexed", w=w, h=h), size


@dataclass
class Group:
    rgba: tuple
    texture: int          # texture index in the mesh (file value - 1)
    vertices: int
    blend: int            # file byte; engine blend index = byte + 1 (2: adding light)
    scroll: int


@dataclass
class Mesh:
    positions: np.ndarray     # (n, 3) D1C model units, y down
    uvs: np.ndarray           # (n, 2)
    groups: list
    textures: list            # PIL images
    texinfo: list


@dataclass
class Part:
    parent: int               # part index, -1 = none
    first_track: int
    tracks: int
    mesh: int                 # -1 = none
    flags: int
    loop: int
    first_key: int
    keys: int


@dataclass
class Effect:
    parts: list
    tracks: np.ndarray        # (n, 16)
    keys: list                # (value, frame)
    meshes: list
    max_frame: int
    header: tuple = field(default=())

    @staticmethod
    def parse(rec: bytes, legacy_texture: bool = False) -> "Effect":
        h = struct.unpack_from("<8i", rec, 0)
        nparts, ntr, nkey, moff, nmesh = h[1], h[3], h[4], h[5], h[6]
        tracks = np.frombuffer(rec, "<f4", ntr * 16, 32).reshape(ntr, 16).astype(np.float64)
        ko = 32 + TRACK * ntr
        keys = [struct.unpack_from("<HH", rec, ko + 4 * i) for i in range(nkey)]
        po = ko + 4 * nkey
        parts = []
        for i in range(nparts):
            par, ft, nt, mesh, fl, lp, fk, nk = struct.unpack_from("<hhhhBBhh", rec, po + PART * i)
            parts.append(Part(par - 1, ft, nt, -1 if mesh < 0 else mesh & 0x7FFF, fl, lp, fk, nk))
        meshes, o = [], moff
        for _ in range(nmesh):
            mh = struct.unpack_from("<8i", rec, o)
            if rec[o + 3]:
                raise ValueError("indexed D1C effect mesh (header byte 3) not handled")
            ng, ntex, toff, step, vbytes = mh[2], mh[3], mh[4], mh[5], mh[6]
            groups = []
            for g in range(ng):
                b, gg, r, a, tex, nv, _w, blend, scroll = struct.unpack_from("<4BHHIBB", rec, o + 32 + 16 * g)
                # D1CSPECFX1: the group colour is stored B, G, R, A like the palettes (the draw FUN_71000cbc8c
                # multiplies byte 0 by tint float 0, which the colour op fills in B, G, R order)
                groups.append(Group((r, gg, b, a), tex - 1, nv, blend, scroll))
            vo = o + 32 + 16 * ng
            nv = vbytes // 12
            pos = np.frombuffer(rec, "<f4", nv * 3, vo).reshape(nv, 3).astype(np.float64)
            uv = np.frombuffer(rec, "<f4", nv * 2, vo + vbytes).reshape(nv, 2).astype(np.float64)
            imgs, infos, to = [], [], o + toff
            for _t in range(ntex):
                w0 = struct.unpack_from("<I", rec, to)[0]
                if w0 & 0x80000000:
                    to += w0 & 0x0FFFFFF0
                im, info, size = decode_texture(rec, to, legacy_texture)
                imgs.append(im)
                infos.append(info)
                to += size
            meshes.append(Mesh(pos, uv, groups, imgs, infos))
            o += step & ~3
        mx = int(max([0.0] + [float(t) for t in tracks[:, 12]]))
        mx = max(mx, max([f for _, f in keys] or [0]))
        return Effect(parts, tracks, keys, meshes, mx, h)

    def track_values(self, p: Part, t: float):
        """(pos, rot radians, scale) of a part at frame t before the parent scale, or None (not drawn yet)"""
        if p.tracks == 0:
            return None
        tr = self.tracks[p.first_track:p.first_track + p.tracks]
        if t < tr[0, 12]:
            return None
        if t >= tr[-1, 12]:
            v = tr[-1]
        else:
            j = 0
            while not (tr[j, 12] <= t < tr[j + 1, 12]):
                j += 1
            s = (t - tr[j, 12]) / (tr[j + 1, 12] - tr[j, 12])
            v = tr[j] * (1 - s) + tr[j + 1] * s
        return v[0:3] * 0.1, v[4:7] * (math.pi / 1800.0), v[8:11] * 0.01

    def alpha(self, p: Part, t: float) -> float:
        if p.keys == 0:
            return 1.0
        ks = self.keys[p.first_key:p.first_key + p.keys]
        if t < ks[0][1]:
            return 1.0
        last = ks[-1][1]
        if t >= last:
            if (p.loop & 15) == 2 and last > 0:
                t = t - int(t / last) * last
            else:
                return ks[-1][0] * 1e-4
        for (va, fa), (vb, fb) in zip(ks, ks[1:]):
            if fa <= t < fb:
                s = (t - fa) / (fb - fa)
                return (va * (1 - s) + vb * s) * 1e-4
        return ks[-1][0] * 1e-4

    def pose(self, t: float):
        """[(part index, mesh, pos, rot, scale, alpha)] as FUN_71000c7b04 hands them to the drawer"""
        out, final_scale = [], {}
        for i, p in enumerate(self.parts):
            v = self.track_values(p, t)
            if v is None:
                continue
            pos, rot, sc = v
            ps = final_scale.get(p.parent, np.ones(3)) if p.parent >= 0 else np.ones(3)
            pos, sc = pos * ps, sc * ps
            rot = np.array([r - round(r / (2 * math.pi)) * 2 * math.pi for r in rot])
            final_scale[i] = sc
            out.append((i, p.mesh, pos, rot, sc, self.alpha(p, t)))
        return out

    def frames(self, speed: float = 1.0):
        """the frames an instance draws (FUN_7100056ee4: advance by speed, draw, end after the last frame)"""
        out, f = [], 0.0
        while True:
            f += speed
            if f > self.max_frame:
                return out
            out.append(f)


# ------------------------------------------------------------------------------------------------ D5 model
PLACE = 10.0        # D5 node places: file value x 10 = model units (0x1402fd7b0; D1C places are model units already)


def upright_meshes(eff: Effect):
    """D1CREBUILD4: the meshes whose parts all carry the upright-billboard flag (part flag bit 1, FUN_71000c8480 turns only those
    parts to the camera's yaw). Returns (set of mesh indexes, number of meshes shared by flagged and unflagged parts)."""
    used = {}
    for p in eff.parts:
        if p.mesh >= 0:
            used.setdefault(p.mesh, []).append(bool(p.flags & 2))
    return ({m for m, v in used.items() if all(v)}, sum(1 for v in used.values() if any(v) and not all(v)))


def to_d5(eff: Effect, base, colour=(1.0, 1.0, 1.0, 1.0), billboard=2, reverse=False, per_part=False, full_facing=False, argb_up_to=0, raw_node=False):
    """D5 ObfFile (d5lib.obf) of an Effect.  `base`: a vanilla one-quad adding-light effect (1200) whose mesh head,
    vertex layout and texture entry are the templates.  `colour`: the spawn's tint (opcode 24 group colour);
    RGB above 1 is kept as the engine draws it (x2 range: D5 vertex colour 0.5 = 1.0).
    D1C y points down and D5 model y up: positions and vertex y are negated, so are turns about x and z.
    Units are equal (both 12 per panel), but a D5 node place is stored in tenths (the game multiplies it by 10), and
    the vertex colour is stored A, R, G, B (D1CFX2).  One D5 part per D1C mesh; one D5 node per D1C part.
    per_part (D1CREBUILD4): the piece byte (billboard) is 2 only on the meshes whose parts carry the upright flag and the
    model-level mode is 0; before, every piece of every effect was an upright billboard, which ignores a turn about x.
    full_facing (D1CREBUILD5): with per_part, a flagged piece faces the camera fully (piece byte 1, D5's spherical mode) instead of upright
    (2): FUN_71000c8480 builds a flagged part's matrix from the camera's tilt (+0x30), turn (+0x34) and roll (+0x38); the piece's place still
    goes through the instance matrix, so it turns with the group.
    reverse (D1CSPECFX1): the spawn's speed was negative, so the game plays the effect from its last frame back to 0
    (FUN_7100053884 / FUN_7100056ee4); the model is baked with one key per frame at time max_frame - f and D5 plays it
    forward at |speed|.
    argb_up_to (D1CREBUILD8): pictures of at most this many pixels are stored as ARGB8888 (lossless) instead of DXT5; 0 = every picture DXT5, as before."""
    from . import fxanim, obf
    tmpl_tex = base.textures[0]
    tmpl_mesh = base.meshes[0]
    upright = upright_meshes(eff)[0] if per_part else set()
    if per_part:
        billboard = 0               # only the flagged meshes turn to the camera (their own piece byte), as in D1C
    tex_entries, tex_base = [], []
    for m in eff.meshes:
        tex_base.append(len(tex_entries))
        for im in m.textures:
            t = obf.Texture(tmpl_tex.to_entry())
            t.fmt = obf.FMT_DXT5                  # 8-bit alpha (the template's DXT3 keeps 4 bits)
            t.replace_image(im, keep_format=not (argb_up_to and im.size[0] * im.size[1] <= argb_up_to), resize=True)
            tex_entries.append(t)
    verts, mesh_entries, part_entries = [], [], []
    v0 = base.vertices()[0].copy()
    for mi, m in enumerate(eff.meshes):
        start = 0
        ids = []
        for g in m.groups:
            rgb = np.array([g.rgba[0], g.rgba[1], g.rgba[2]], float) / 255.0 * np.array(colour[:3])
            a = g.rgba[3] / 255.0 * colour[3]
            if rgb.max() > 1.0:                 # FUN_7100045344: over 255 -> all halved, drawn x2
                rgb = np.minimum(rgb, 2.0)      # D5 packs (int)(c * 255) & 0xff: above 1.0 (= 2 x) wraps to black
            vc = np.concatenate([rgb * 0.5, [min(1.0, a) * 0.5]])          # R, G, B, A (0.5 = 1.0)
            first = len(verts)
            for k in range(start, start + g.vertices):
                v = v0.copy()
                x, y, z = m.positions[k]
                v[0:3] = (x, -y, z)
                obf.set_vcol_rgba(v, vc)        # the file holds A, R, G, B (D1CFX2: R,G,B,A drew lime in game)
                v[13:15] = m.uvs[k]
                verts.append(v)
            start += g.vertices
            me = obf.Mesh(tmpl_mesh.to_entry()[:obf.Mesh.HEAD] + struct.pack(f"<{g.vertices}I", *range(first, first + g.vertices)))
            me.vertex_count = g.vertices
            me.texture_index = tex_base[mi] + max(0, g.texture)
            me.raw_head[8:12] = bytes((255, 255, 255, 255))
            # engine blend index = byte + 1 (FUN_71000cbc8c), the D1C table rows equal D5's: 0 alpha (1, layer 4), 1 adding light
            # (2, layer 6), 2 reverse subtract (3, layer 6; vanilla D5 has 130 such meshes); anything else is alpha
            me.raw_head[32], me.raw_head[33] = {1: (2, 4), 2: (3, 4)}.get(g.blend, (1, 2))
            ids.append(len(mesh_entries))
            mesh_entries.append(me)
        part_entries.append(struct.pack("<I", len(ids)) + bytes(8) + bytes(((1 if full_facing else 2) if per_part and mi in upright else 0, 1, 0, 0)) + bytes(12)
                            + struct.pack(f"<{len(ids)}I", *ids))
    base.sections[6] = obf.build_table(part_entries)
    base._mesh = mesh_entries
    base.set_vertices(np.array(verts, np.float32))
    base._tex = tex_entries
    # animation: one node per D1C part, its tracks and alpha keys as straight-line points
    pts, keys, nodes = [], [], []

    def point(value, frame, typ=fxanim.LINEAR):
        pts.append(fxanim.Point(float(value), typ, int(round(frame))))
        return len(pts) - 1

    for i, p in enumerate(eff.parts):
        tr = eff.tracks[p.first_track:p.first_track + p.tracks]
        ks = eff.keys[p.first_key:p.first_key + p.keys]
        frames = sorted({float(f) for f in tr[:, 12]} | {float(f) for _, f in ks})
        first = tr[0, 12] if len(tr) else 0.0
        if first > 0:
            frames = sorted(set(frames) | {0.0, first - 1})
        if reverse:
            frames = [float(k) for k in range(int(eff.max_frame) + 1)]
        key_ids = []
        for f in frames:
            ft = float(eff.max_frame) - f if reverse else f      # the effect's own time shown at model frame f
            if len(tr):
                v = eff.track_values(p, max(ft, first))
                pos, rot, sc = v
            else:
                pos, rot, sc = np.zeros(3), np.zeros(3), np.ones(3)
            al = eff.alpha(p, ft) if ft >= first else 0.0
            # places in the file are tenths of model units (obf_node_eval draws them x 10, fxanim.NODE_PLACE)
            ch = [pos[0] / PLACE, -pos[1] / PLACE, pos[2] / PLACE, *((rot[0], rot[1], rot[2]) if raw_node else (-rot[0], rot[1], -rot[2])), sc[0], sc[1], sc[2], al]
            # before the part's first track it is not drawn: alpha 0, held (no fade into the first frame)
            keys.append([point(c, f, fxanim.HOLD if ft < first else fxanim.LINEAR) for c in ch])
            key_ids.append(len(keys) - 1)
        nodes.append(fxanim.Node(p.mesh if p.mesh >= 0 else -1, p.parent, key_ids))
    anim = fxanim.Anim(eff.max_frame, billboard, nodes, keys, pts, list(range(len(nodes))))
    fxanim.write(base, anim)
    return base
