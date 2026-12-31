"""Disgaea 5 Complete (PC) sprite animation packs: ``anmNNNNN.lzs`` (LZS 'dat').

See docs/ANM.md for the full format description.  Quick overview::

    0x00  file header (0x20 bytes)
    0x20  N animation blocks (each: 0x44-byte header + 10 record tables)
    ....  ntex + npal 16-byte TXF-style image headers (textures first, then palettes)
    ....  image data (textures in order, then palettes in order)

Usage::

    from d5lib import anm
    a = anm.load("anm00010.dat")          # decompressed bytes / path / .lzs path
    img = anm.texture_to_image(a, 0, palette_index=2)
    frame = anm.render_frame(a, ('id', 6001), 0, palette_index=0)
    anm.find_character_anm('Warrior')     # -> which anm file / palette a class uses
    raw = a.to_bytes()                    # byte-identical when unmodified
    lzs_bytes = anm.lzs_compress(raw)     # ready to put back into ANM_HI_*.dat

All offsets / sizes / counts are recomputed by to_bytes(), so textures and
palettes may be resized, added or removed freely (see ANM.md "Growing data").
"""
from __future__ import annotations

import math
import os
import struct
from dataclasses import dataclass, field, astuple
from typing import List, Optional, Tuple

import numpy as np

# --------------------------------------------------------------------------------------
# record definitions
# --------------------------------------------------------------------------------------

BLOCK_HEADER_SIZE = 0x44
FILE_HEADER_SIZE = 0x20
IMG_HEADER_SIZE = 0x10
IMG_ALIGN = 0x80         # image data offsets are 128-byte aligned


def _align(v, a):
    return (v + a - 1) // a * a


FMT_INDEXED8 = 0x09      # TXF fmt byte 0: 8-bit indices into a 256-colour palette
FMT_ARGB32 = 0x00        # TXF fmt byte 0: 32-bit, bytes A,R,G,B


@dataclass
class Animation:          # table 0, 4 bytes
    id: int               # u16 animation number; last digit 1 = front view, 7 = back view
                          #     (other two directions = mirrored), e.g. 1001/1007
    root: int             # u16 index of the root node (table 1)
    FMT = "<HH"


@dataclass
class Node:               # table 1, 20 bytes: a layer/track in the node tree
    id: int               # u16 node name/id: 0 = anonymous layer; 1 = body, 10 = weapon slot,
                          #     11..17 / 111..116 = attachment points (hands, effects...)
    flags: int            # u16 0x100 set iff id != 0 (named node); 0x1000 = unknown (mostly on
                          #     cell-less group/bone nodes)
    unk2: int             # u16 (almost always 0)
    unk3: int             # u16 (always 0)
    mesh: int             # u16 1 = vertex-quad mode: transform.pivot indexes a group of 10
                          #     points (TL,TR,BR,BL,centre + 5 unknown) instead of one pivot
    unk5: int             # u16 (always 0)
    first_key: int        # i16 index of first key in table 2 (-1 = none)
    num_keys: int         # u16
    child: int            # i16 first child node (-1 = none)
    next: int             # i16 next sibling node (-1 = none)
    FMT = "<HHHHHHhHhh"


@dataclass
class Key:                # table 2, 12 bytes: keyframe of a node
    time: int             # u16 frame number (60 fps)
    flags: int            # u16 low byte: 1 = interpolate towards next key; on root (control)
                          #     nodes: 1=loop start, 2=loop back, 3=?, 4=event, 5=end/hold
                          # high byte: 0x1 / 0x2 on attachment nodes (show / hide the attached
                          #     object?), 0x6 mostly on 32-bit (cut-in) textures; see ANM.md
    cell: int             # u16 index into table 5 (0 = nothing drawn)
    xform: int            # u16 index into table 6
    color: int            # u16 index into table 8
    param: int            # u16 index into table 9: nested keys reference (motion_id, start, duration).
                          #     Named/attachment nodes: animation the attached object plays;
                          #     control nodes: linked animation id
    FMT = "<HHHHHH"


@dataclass
class PaletteInfo:        # table 3, 8 bytes (legacy console info; PC uses image headers)
    offset: int           # u32 "virtual" offset: block_size + sum(previous palettes)
    num_colors: int       # u16 original colour count (256 or 16)
    unk: int              # u16 0
    FMT = "<IHH"


@dataclass
class TextureInfo:        # table 4, 12 bytes (legacy console info)
    offset: int           # u32 virtual offset: block_size + all palettes + previous textures
    width: int            # u16
    height: int           # u16
    bpp: int              # u8 original bits per pixel (4, 8, 32)
    unk1: int             # u8 0x10
    unk2: int             # u8 0x10
    unk3: int             # u8 0
    FMT = "<IHHBBBB"


@dataclass
class Cell:               # table 5, 18 bytes: rectangle on a texture ("sprite part")
    tex: int              # u16 texture index (block-local)
    pal: int              # u16 palette index (block-local, added to the colour variant)
    unk2: int             # u16 (0, 512, 7, 15, 768 ... purpose unknown)
    flags: int            # u16 (0/1/257)
    x: int                # u16 left
    y: int                # u16 top
    w: int                # u16 width
    h: int                # u16 height
    unk8: int             # u16 (0/1 ...)
    FMT = "<HHHHHHHHH"


@dataclass
class Transform:          # table 6, 16 bytes
    x: int                # i16 position of the pivot in parent space
    y: int                # i16
    pivot: int            # u16 index into table 7 (pivot point in cell space)
    unk: int              # u16 0
    sx: int               # i16 scale X in percent (negative = mirrored)
    sy: int               # i16 scale Y in percent
    rot: int              # i32 rotation, degrees (clockwise on screen)
    FMT = "<hhHHhhi"


@dataclass
class Pivot:              # table 7, 4 bytes
    x: int
    y: int
    FMT = "<hh"


@dataclass
class Color:              # table 8, 20 bytes: 5 RGBA vertex colours TL,TR,BR,BL,centre
    rgba: Tuple[int, ...]  # 20 bytes R,G,B,A x5 ; RGB 0x80 = 1.0 (0xFF ~ 2x brighten), A 0xFF = opaque
    FMT = "<20B"


# table 9 = plain i32 values ("params")

TABLES = [Animation, Node, Key, PaletteInfo, TextureInfo, Cell, Transform, Pivot, Color, None]
TABLE_SIZES = [4, 20, 12, 8, 12, 18, 16, 4, 20, 4]


def _unpack_table(cls, data, off, count, size):
    out = []
    if cls is None:
        return list(struct.unpack_from("<%di" % count, data, off))
    st = struct.Struct(cls.FMT)
    for i in range(count):
        v = st.unpack_from(data, off + i * size)
        if cls is Color:
            out.append(Color(tuple(v)))
        else:
            out.append(cls(*v))
    return out


_FIELD_GETTERS = {}


def _pack_table(cls, rows):
    if cls is None:
        return struct.pack("<%di" % len(rows), *rows)
    st = struct.Struct(cls.FMT)
    if cls is Color:
        return b"".join(st.pack(*r.rgba) for r in rows)
    get = _FIELD_GETTERS.get(cls)
    if get is None:                 # plain attribute access (dataclasses.astuple deep-copies every row: slow)
        import dataclasses
        import operator
        get = _FIELD_GETTERS[cls] = operator.attrgetter(*[f.name for f in dataclasses.fields(cls)])
    return b"".join(st.pack(*get(r)) for r in rows)


# --------------------------------------------------------------------------------------
# block
# --------------------------------------------------------------------------------------

@dataclass
class AnmBlock:
    id: int                                   # u16 = anm file number
    animations: List[Animation] = field(default_factory=list)
    nodes: List[Node] = field(default_factory=list)
    keys: List[Key] = field(default_factory=list)
    palette_infos: List[PaletteInfo] = field(default_factory=list)
    texture_infos: List[TextureInfo] = field(default_factory=list)
    cells: List[Cell] = field(default_factory=list)
    transforms: List[Transform] = field(default_factory=list)
    pivots: List[Pivot] = field(default_factory=list)
    colors: List[Color] = field(default_factory=list)
    params: List[int] = field(default_factory=list)
    count9: int = 0                           # 10th count slot in header (always 0)
    # indices of this block's first texture / palette in the file-global lists
    tex_base: int = 0
    pal_base: int = 0
    pad: bytes = b""                          # original alignment padding (may be non-zero junk)

    def tables(self):
        return [self.animations, self.nodes, self.keys, self.palette_infos, self.texture_infos,
                self.cells, self.transforms, self.pivots, self.colors, self.params]

    @classmethod
    def parse(cls, data: bytes, pos: int) -> Tuple["AnmBlock", int]:
        size, bid, nanim = struct.unpack_from("<IHH", data, pos)
        counts = struct.unpack_from("<10H", data, pos + 8)
        offs = struct.unpack_from("<10I", data, pos + 0x1C)
        cnt = [nanim] + list(counts[:9])
        b = cls(bid, count9=counts[9])
        for i, (tcls, tsz) in enumerate(zip(TABLES, TABLE_SIZES)):
            b.tables()[i].extend(_unpack_table(tcls, data, pos + offs[i], cnt[i], tsz))
        lay, lsize = b.layout()
        if list(offs) != lay or lsize != size:
            raise ValueError("block at %#x: unexpected table layout" % pos)
        end = offs[9] + cnt[9] * 4
        b.pad = bytes(data[pos + end:pos + size])
        return b, size

    def layout(self):
        """Return (offsets, size) of the 10 tables for serialization."""
        offs = []
        o = BLOCK_HEADER_SIZE
        for t, sz in zip(self.tables(), TABLE_SIZES):
            offs.append(o)
            o += len(t) * sz
        size = (o + 15) & ~15
        return offs, size

    def fix_virtual_offsets(self):
        """Recompute the legacy virtual offsets of table 3/4 (block_size + pals + texs)."""
        _, size = self.layout()
        o = size
        for p in self.palette_infos:
            p.offset = o
            o += p.num_colors * 4
        for t in self.texture_infos:
            t.offset = o
            o += t.width * t.height * t.bpp // 8

    def to_bytes(self) -> bytes:
        offs, size = self.layout()
        t = self.tables()
        cnt = [len(x) for x in t]
        out = bytearray(struct.pack("<IHH", size, self.id, cnt[0]))
        out += struct.pack("<10H", *(cnt[1:] + [self.count9]))
        out += struct.pack("<10I", *offs)
        for tbl, tcls in zip(t, TABLES):
            out += _pack_table(tcls, tbl)
        n = size - len(out)
        out += self.pad if len(self.pad) == n else b"\0" * n
        return bytes(out)

    # convenience -------------------------------------------------------------------
    def node_keys(self, n: Node) -> List[Key]:
        if n.first_key < 0 or n.num_keys == 0:
            return []
        return self.keys[n.first_key:n.first_key + n.num_keys]

    def walk(self, root: int, depth=0):
        """Yield (node_index, depth, parent_index) in file (tree pre-)order."""
        stack = [(root, depth, -1)]
        while stack:
            i, d, p = stack.pop()
            if i < 0 or i >= len(self.nodes):
                continue
            n = self.nodes[i]
            yield i, d, p
            # push next first so that child subtree is visited before siblings
            stack.append((n.next, d, p))
            stack.append((n.child, d + 1, i))


# --------------------------------------------------------------------------------------
# images
# --------------------------------------------------------------------------------------

@dataclass
class Image8:
    """One TXF-style image (texture or palette) of the PC data."""
    fmt: bytes            # 4 bytes: 09 01 01 01 (8-bit indexed) or 00 01 01 01 (ARGB32)
    width: int
    height: int
    unk: int              # u32, always 1
    data: bytes           # raw pixels (w*h or w*h*4 bytes)
    pad: bytes = b""      # alignment padding stored after this image (normally empty)

    @property
    def indexed(self):
        return self.fmt[0] == FMT_INDEXED8

    @property
    def bpp(self):
        return 8 if self.indexed else 32

    def expected_size(self):
        return self.width * self.height * self.bpp // 8


# --------------------------------------------------------------------------------------
# file
# --------------------------------------------------------------------------------------

@dataclass
class AnmFile:
    blocks: List[AnmBlock]
    textures: List[Image8]
    palettes: List[Image8]
    hdr_unk: bytes = b"\0" * 12        # bytes 0x14..0x20 of the file header (always 0)
    trailing: bytes = b""              # bytes after the image data (never seen)
    # is_stub() answers, per (block, animation); belongs to this object so two files can never share an
    # answer (a module cache keyed by id() did: CPython reuses ids - see is_stub)
    _stub_cache: dict = field(default_factory=dict, init=False, repr=False, compare=False)

    # ---------------------------------------------------------------- parse / write
    @classmethod
    def parse(cls, data: bytes) -> "AnmFile":
        h0, dsize, ntex, npal, nblk = struct.unpack_from("<5I", data, 0)
        pos = FILE_HEADER_SIZE
        blocks = []
        tb = pb = 0
        for _ in range(nblk):
            b, size = AnmBlock.parse(data, pos)
            b.tex_base, b.pal_base = tb, pb
            tb += len(b.texture_infos)
            pb += len(b.palette_infos)
            blocks.append(b)
            pos += size
        base = h0 + 0x10
        imgs = []
        for i in range(ntex + npal):
            r = pos + i * IMG_HEADER_SIZE
            fmt = bytes(data[r:r + 4])
            w, hgt, unk, off = struct.unpack_from("<HHII", data, r + 4)
            n = w * hgt * (1 if fmt[0] == FMT_INDEXED8 else 4)
            imgs.append((off, Image8(fmt, w, hgt, unk, bytes(data[base + off:base + off + n]))))
        # data is stored in header order, each image aligned to IMG_ALIGN bytes
        o = 0
        prev = None
        for off, im in imgs:
            if off != _align(o, IMG_ALIGN):
                raise ValueError("unexpected image data offset %#x (expected %#x)" % (off, _align(o, IMG_ALIGN)))
            if prev is not None:
                prev.pad = bytes(data[base + o:base + off])
            o = off + len(im.data)
            prev = im
        f = cls(blocks, [im for _, im in imgs[:ntex]], [im for _, im in imgs[ntex:]],
                bytes(data[0x14:0x20]), bytes(data[base + o:]))
        if pos + (ntex + npal) * IMG_HEADER_SIZE != base or o != dsize:
            raise ValueError("unexpected header layout")
        return f

    def to_bytes(self, fix_virtual_offsets: bool = True) -> bytes:
        if fix_virtual_offsets:
            for b in self.blocks:
                b.fix_virtual_offsets()
        body = b"".join(b.to_bytes() for b in self.blocks)
        imgs = self.textures + self.palettes
        hdrs = bytearray()
        o = 0
        chunks = []
        for i, im in enumerate(imgs):
            if len(im.data) != im.expected_size():
                raise ValueError("image data size mismatch")
            if o != _align(o, IMG_ALIGN):
                n = _align(o, IMG_ALIGN) - o
                p = imgs[i - 1].pad
                p = p if len(p) == n else bytes(n)
                chunks.append(p)
                o += n
            hdrs += im.fmt + struct.pack("<HHII", im.width, im.height, im.unk, o)
            chunks.append(im.data)
            o += len(im.data)
        base = FILE_HEADER_SIZE + len(body) + len(hdrs)
        head = struct.pack("<5I", base - 0x10, o, len(self.textures), len(self.palettes),
                           len(self.blocks)) + self.hdr_unk
        return b"".join([head, body, bytes(hdrs)] + chunks + [self.trailing])

    # ---------------------------------------------------------------- helpers
    @property
    def block(self) -> AnmBlock:
        return self.blocks[0]

    def all_animations(self):
        """[(block_index, anim_index, Animation)]"""
        return [(bi, ai, a) for bi, b in enumerate(self.blocks) for ai, a in enumerate(b.animations)]


# --------------------------------------------------------------------------------------
# loading / LZS
# --------------------------------------------------------------------------------------

def load(src) -> AnmFile:
    """Load from decompressed bytes, compressed LZS bytes, or a file path."""
    if isinstance(src, (str, os.PathLike)):
        with open(src, "rb") as fh:
            src = fh.read()
    data = bytes(src)
    if data[:4] in (b"dat\0", b"pac\0") and struct.unpack_from("<I", data, 4)[0] != len(data):
        from . import lzs
        data = lzs.decompress(data)
    return AnmFile.parse(data)


def check_structure(anm_file: AnmFile) -> list:
    """Report invalid indices and reachable nested-motion records, without rendering.

    Results are JSON-serializable dictionaries. A nested key is reported once even
    when several animation roots reach it; unreachable parameter leftovers are ignored.
    """
    problems = []
    for bi, block in enumerate(anm_file.blocks):
        def problem(kind, **details):
            problems.append(dict(block=bi, block_id=block.id, kind=kind, **details))

        # Header counts are u16; node links and first_key are signed i16.
        for table, records in zip(('animations', 'nodes', 'keys', 'palette_infos',
                                   'texture_infos', 'cells', 'transforms', 'pivots',
                                   'colors', 'params'), block.tables()):
            if len(records) > 0xffff:
                problem('count_overflow', table=table, count=len(records), limit=0xffff)
        if len(block.nodes) > 0x8000:
            problem('count_overflow', table='nodes', count=len(block.nodes), limit=0x8000)

        for ai, animation in enumerate(block.animations):
            if not 0 <= animation.root < len(block.nodes) or animation.root > 0xffff:
                problem('root_out_of_range', animation=ai, root=animation.root)
        for ni, node in enumerate(block.nodes):
            for field_name in ('child', 'next'):
                value = getattr(node, field_name)
                if value != -1 and not (0 <= value < len(block.nodes) and value <= 0x7fff):
                    problem('node_link_out_of_range', node=ni, field=field_name, value=value)
            if not (0 <= node.num_keys <= 0xffff):
                problem('key_count_overflow', node=ni, count=node.num_keys)
            if node.first_key == -1 and node.num_keys == 0:
                continue
            if not (0 <= node.first_key <= 0x7fff and
                    0 <= node.num_keys <= 0xffff and
                    node.first_key + node.num_keys <= len(block.keys)):
                problem('key_span_out_of_range', node=ni, first_key=node.first_key,
                        num_keys=node.num_keys)

        def tree(root):
            seen, todo = set(), [root]
            while todo:
                ni = todo.pop()
                if ni in seen or not 0 <= ni < len(block.nodes):
                    continue
                seen.add(ni)
                node = block.nodes[ni]
                todo.extend((node.child, node.next))
            return seen

        # A node's packed ID selects a bank, or a dynamic binding; only an
        # anonymous node unambiguously selects this same block. External banks
        # may not be loaded in the file being checked.
        contexts = {}
        lengths = {}
        for animation in block.animations:
            for ni in tree(animation.root):
                node = block.nodes[ni]
                if node.first_key < 0 or node.num_keys < 0:
                    continue
                for ki in range(node.first_key, min(node.first_key + node.num_keys, len(block.keys))):
                    contexts.setdefault(ki, set()).add(ni)
                    lengths[animation.id] = max(lengths.get(animation.id, 0), block.keys[ki].time)
        ids = {a.id for a in block.animations}
        for ki, nodes in sorted(contexts.items()):
            key = block.keys[ki]
            if not key.flags & NESTED:
                continue
            p = key.param
            reasons = []
            if not 0 <= p <= 0xffff or p + 3 > len(block.params):
                reasons.append('record_out_of_range')
            record = block.params[p:p + 3] if 0 <= p < len(block.params) else []
            # An explicitly selected/dynamically bound bank cannot be inferred
            # from this file. The native selector uses abs(motion_id).
            local = any((block.nodes[ni].id | (block.nodes[ni].flags << 16)) & 0x0fffffff == 0
                        for ni in nodes)
            target = abs(record[0]) if record else None
            if local and record and target not in ids:
                reasons.append('missing_target')
            if len(record) == 3:
                start, duration = record[1:]
                # start is shifted to signed Q16 at the native spawn call.
                invalid = not 0 <= start <= 0x7fff or not (-1 <= duration <= 0x7fff)
                if local and target in lengths:
                    invalid |= start > lengths[target]
                if invalid:
                    reasons.append('invalid_timing')
            if reasons or p % 3:
                problem('nested_record', key=ki, nodes=sorted(nodes), param=p, record=record, reasons=reasons,
                        warnings=['misaligned'] if p % 3 else [])
    return problems



def _reachable_nested(anm_file):
    """Map semantic root-to-node/key paths to each reachable record."""
    result = {}
    for bi, block in enumerate(anm_file.blocks):
        for animation in block.animations:
            seen, todo = set(), [(animation.root, ())]
            while todo:
                ni, path = todo.pop()
                if ni in seen or not 0 <= ni < len(block.nodes):
                    continue
                seen.add(ni)
                node = block.nodes[ni]
                todo.extend(((node.next, path + ('next',)), (node.child, path + ('child',))))
                if node.first_key < 0 or node.num_keys < 0:
                    continue
                for offset in range(node.num_keys):
                    ki = node.first_key + offset
                    if ki >= len(block.keys):
                        break
                    key = block.keys[ki]
                    if key.flags & NESTED:
                        p = key.param
                        record = block.params[p:p + 3] if 0 <= p < len(block.params) else []
                        identity = (bi, animation.id, path, offset)
                        result[identity] = dict(block=bi, animation_id=animation.id,
                                                path=list(path), key_offset=offset,
                                                key=ki, param=p, record=list(record))
    return result


def compare_structure(baseline: AnmFile, rebuilt: AnmFile) -> dict:
    """Classify rebuilt findings by reachable animation/path/value, and report warnings.

    Overlap is a failure only when an existing reachable key's reading changed
    and its rebuilt record overlaps another reachable key's record.
    """
    old_paths, new_paths = _reachable_nested(baseline), _reachable_nested(rebuilt)

    def expand(bank, paths):
        findings, warnings = [], []
        for item in check_structure(bank):
            if item['kind'] != 'nested_record':
                findings.append(item)
                continue
            matches = [v for v in paths.values()
                       if v['block'] == item['block'] and v['key'] == item['key']]
            for entry in matches:
                for reason in item['reasons']:
                    findings.append(dict(entry, kind='nested_record', reason=reason))
                for warning in item['warnings']:
                    warnings.append(dict(entry, kind='nested_record', warning=warning))
        return findings, warnings

    old_findings, _ = expand(baseline, old_paths)
    findings, warnings = expand(rebuilt, new_paths)
    # Physical positions can move; identity is the semantic path, value and reason.
    def signature(item):
        if item['kind'] == 'nested_record':
            return (item['block'], item['animation_id'], tuple(item['path']),
                    item['key_offset'], tuple(item['record']), item['reason'])
        return tuple(sorted((k, str(v)) for k, v in item.items()))
    old_signatures = {signature(item) for item in old_findings}
    new, inherited = [], []
    for item in findings:
        (inherited if signature(item) in old_signatures else new).append(item)

    # Compare physical ranges per block, deduplicating paths that share the same key.
    by_block = {}
    for identity, entry in new_paths.items():
        by_block.setdefault(entry['block'], {}).setdefault(entry['key'], []).append((identity, entry))
    for groups in by_block.values():
        keys = list(groups.values())
        for group in keys:
            for identity, entry in group:
                old = old_paths.get(identity)
                if old is None or old['record'] == entry['record'] or len(entry['record']) != 3:
                    continue
                p = entry['param']
                for other in keys:
                    if other is group:
                        continue
                    q = other[0][1]['param']
                    if q != p and p < q + 3 and q < p + 3:
                        new.append(dict(entry, kind='nested_record', reason='overlap_changed_reading',
                                        overlapping_key=other[0][1]['key']))
                        break
    def group_paths(items):
        # A single physical key may be reached by many animation paths. Preserve
        # those paths for review without counting the same defect repeatedly.
        grouped, result = {}, []
        for item in items:
            if item['kind'] != 'nested_record':
                result.append(item)
                continue
            identity = (item['block'], item['key'], tuple(item['record']))
            path = dict(animation_id=item['animation_id'], path=item['path'],
                        key_offset=item['key_offset'])
            if identity not in grouped:
                entry = {k: v for k, v in item.items()
                         if k not in ('animation_id', 'path', 'key_offset', 'reason', 'warning')}
                entry['reasons'] = []
                entry['warnings'] = []
                entry['reachable_paths'] = []
                grouped[identity] = entry
                result.append(entry)
            entry = grouped[identity]
            if path not in entry['reachable_paths']:
                entry['reachable_paths'].append(path)
            if item.get('reason') and item['reason'] not in entry['reasons']:
                entry['reasons'].append(item['reason'])
            if item.get('warning') and item['warning'] not in entry['warnings']:
                entry['warnings'].append(item['warning'])
        return result

    return dict(structural_problems=group_paths(new),
                inherited_structural_problems=group_paths(inherited),
                structural_warnings=group_paths(warnings))

def parse(data: bytes) -> AnmFile:
    return AnmFile.parse(data)


def load_from_archive(name: str, lang: str = "EN", data_dir: Optional[str] = None) -> AnmFile:
    """Read anmNNNNN from Data/Anime/ANM_HI_<lang>.dat, falling back to the JP base set and then the other anime
    archives, in the game's search order.
    name: 'anm00010', 'anm00010.lzs' or an int."""
    from . import animearchive, nispack, lzs, util
    if isinstance(name, int):
        name = "anm%05d" % name
    if not name.endswith(".lzs"):
        name += ".lzs"
    data_dir = data_dir or os.path.join(util.DATA, "Anime")
    for archive in animearchive.search_order(lang):
        p = os.path.join(data_dir, archive.split("/")[-1])
        if not os.path.exists(p):
            continue
        with nispack.NisPack(p) as pk:
            if name.lower() in pk.by_name:
                return AnmFile.parse(lzs.decompress(pk.read(name)))
    raise KeyError(name)


def lzs_compress(data: bytes, ext: bytes = b"dat\0", level: int = 1) -> bytes:
    """NIS LZS compressor (inverse of d5lib.lzs.decompress).

    level 0: literal-only (fast, output ~= input size);  level 1: greedy LZ
    (distance <= 254, length 4..255).  Pure python: ~1-3 MB/s at level 1.

    Level >= 1 now delegates to d5lib.lzs_compress, which (like the game's own encoder) never
    emits overlapping matches or length 255 — the game's decoder cannot handle those.
    """
    if level >= 1:
        from .lzs_compress import compress
        return compress(data, ext)
    raw = bytes(data)
    hist = np.bincount(np.frombuffer(raw, np.uint8), minlength=256) if raw else np.zeros(256)
    marker = int(np.argmin(hist))
    out = bytearray()
    n = len(raw)
    if level <= 0:
        mb = bytes([marker])
        out += raw.replace(mb, mb + mb)
    else:
        i = 0
        heads = {}
        mv = memoryview(raw)
        while i < n:
            best_len = 0
            best_d = 0
            if i + 4 <= n:
                k = raw[i:i + 3]
                cand = heads.get(k)
                if cand:
                    lim = min(255, n - i)
                    for j in reversed(cand):
                        d = i - j
                        if d > 254:
                            break
                        L = 3
                        while L < lim and raw[j + L] == raw[i + L]:
                            L += 1
                        if L > best_len:
                            best_len, best_d = L, d
                            if L == lim:
                                break
            if best_len >= 4:
                dd = best_d if best_d < marker else best_d + 1
                out += bytes((marker, dd, best_len))
                end = i + best_len
            else:
                b = raw[i]
                out += bytes((b, b)) if b == marker else bytes((b,))
                end = i + 1
            while i < end:
                if i + 3 <= n:
                    k = raw[i:i + 3]
                    lst = heads.get(k)
                    if lst is None:
                        heads[k] = [i]
                    else:
                        lst.append(i)
                        if len(lst) > 16:
                            del lst[:8]
                i += 1
    return struct.pack("<4sIII", ext, n, len(out) + 16, marker) + bytes(out)


# --------------------------------------------------------------------------------------
# palettes / textures
# --------------------------------------------------------------------------------------

def _argb_to_rgba(a: np.ndarray) -> np.ndarray:
    return a[..., [1, 2, 3, 0]]


def _rgba_to_argb(a: np.ndarray) -> np.ndarray:
    return a[..., [3, 0, 1, 2]]


def get_palette(anm: AnmFile, palette_index: int) -> np.ndarray:
    """(256,4) uint8 RGBA array of a file-global palette index."""
    p = anm.palettes[palette_index]
    return _argb_to_rgba(np.frombuffer(p.data, np.uint8).reshape(-1, 4)).copy()


def set_palette(anm: AnmFile, palette_index: int, rgba) -> None:
    """Replace palette colours. rgba: (N<=256,4) RGBA uint8 array/list. palette_index may be
    len(anm.palettes) to append a new palette (see add_palette for block bookkeeping)."""
    arr = np.asarray(rgba, dtype=np.uint8).reshape(-1, 4)
    full = np.zeros((256, 4), np.uint8)
    if palette_index < len(anm.palettes):
        full[:] = get_palette(anm, palette_index)
    full[:len(arr)] = arr[:256]
    data = _rgba_to_argb(full).tobytes()
    if palette_index == len(anm.palettes):
        anm.palettes.append(Image8(bytes([0, 1, 1, 1]), 256, 1, 1, data))
    else:
        anm.palettes[palette_index].data = data


def add_palette(anm: AnmFile, rgba=None, copy_from: int = 0, block_index: int = 0) -> int:
    """Append a palette (colour variant) to a block; returns its file-global index.
    The palette is inserted after the block's existing palettes; later blocks are shifted."""
    b = anm.blocks[block_index]
    gi = b.pal_base + len(b.palette_infos)
    src = anm.palettes[copy_from].data if rgba is None else _rgba_to_argb(
        np.asarray(rgba, np.uint8).reshape(256, 4)).tobytes()
    anm.palettes.insert(gi, Image8(bytes([0, 1, 1, 1]), 256, 1, 1, bytes(src)))
    b.palette_infos.append(PaletteInfo(0, 256, 0))
    for ob in anm.blocks[block_index + 1:]:
        ob.pal_base += 1
    return gi


def remove_palette(anm: AnmFile, palette_index: int, block_index: int = 0) -> None:
    """Remove a palette (colour variant) of a block: `palette_index` is file-global and must be one of the block's
    own.  The later palettes move down by one (variant k + 1 becomes k); later blocks are shifted."""
    b = anm.blocks[block_index]
    k = palette_index - b.pal_base
    if not 0 <= k < len(b.palette_infos) or len(b.palette_infos) < 2:
        raise ValueError("not a removable colour variant of this block")
    del anm.palettes[palette_index]
    del b.palette_infos[k]
    for ob in anm.blocks[block_index + 1:]:
        ob.pal_base -= 1


def add_texture(anm: AnmFile, width: int, height: int, indexed: bool = True, block_index: int = 0) -> int:
    """Append an empty texture to a block, returns its block-local index (for Cell.tex)."""
    b = anm.blocks[block_index]
    gi = b.tex_base + len(b.texture_infos)
    fmt = bytes([FMT_INDEXED8 if indexed else FMT_ARGB32, 1, 1, 1])
    anm.textures.insert(gi, Image8(fmt, width, height, 1, bytes(width * height * (1 if indexed else 4))))
    b.texture_infos.append(TextureInfo(0, width, height, 8 if indexed else 32, 0x10, 0x10, 0))
    for ob in anm.blocks[block_index + 1:]:
        ob.tex_base += 1
    return len(b.texture_infos) - 1


def num_color_variants(anm: AnmFile, block_index: int = 0) -> int:
    return len(anm.blocks[block_index].palette_infos)


def texture_to_image(anm: AnmFile, tex_index: int, palette_index: int = 0):
    """File-global texture -> PIL RGBA image. palette_index is file-global (for single-block
    files it equals the colour variant)."""
    from PIL import Image
    t = anm.textures[tex_index]
    if t.indexed:
        idx = np.frombuffer(t.data, np.uint8).reshape(t.height, t.width)
        pal = get_palette(anm, palette_index) if anm.palettes else np.stack(
            [np.arange(256)] * 3 + [np.full(256, 255)], 1).astype(np.uint8)
        arr = pal[idx]
    else:
        arr = _argb_to_rgba(np.frombuffer(t.data, np.uint8).reshape(t.height, t.width, 4))
    return Image.fromarray(np.ascontiguousarray(arr), "RGBA")


def texture_indices(anm: AnmFile, tex_index: int) -> np.ndarray:
    t = anm.textures[tex_index]
    if not t.indexed:
        raise ValueError("texture is not indexed")
    return np.frombuffer(t.data, np.uint8).reshape(t.height, t.width).copy()


def quantize_to_palette(rgba: np.ndarray, pal: np.ndarray, alpha_weight: float = 2.0) -> np.ndarray:
    """Nearest-colour mapping (RGBA, weighted alpha). Fully transparent pixels map to the
    first fully-transparent palette entry."""
    flat = rgba.reshape(-1, 4).astype(np.int32)
    uniq, inv = np.unique(flat, axis=0, return_inverse=True)
    p = pal.astype(np.int32)
    w = np.array([1, 1, 1, alpha_weight])
    res = np.empty(len(uniq), np.uint8)
    transp = np.where(p[:, 3] == 0)[0]
    for s in range(0, len(uniq), 4096):
        u = uniq[s:s + 4096]
        # premultiply colour by alpha so invisible colour differences do not matter
        ua = u.copy(); ua[:, :3] = ua[:, :3] * ua[:, 3:4] // 255
        pa = p.copy(); pa[:, :3] = pa[:, :3] * pa[:, 3:4] // 255
        d = (((ua[:, None, :] - pa[None, :, :]) ** 2) * w).sum(-1)
        r = d.argmin(1)
        if len(transp):
            r[u[:, 3] == 0] = transp[0]
        res[s:s + 4096] = r
    return res[inv.reshape(-1)].reshape(rgba.shape[:-1])


def image_to_texture(anm: AnmFile, tex_index: int, img, palette_index: Optional[int] = 0,
                     replace_palette: bool = False, resize_ok: bool = True) -> None:
    """Import a PIL image into texture `tex_index` (file-global).

    * indexed texture, replace_palette=False: re-quantize to palette `palette_index`
      (the pixel indices are shared by all colour variants, so choose the variant the
      artwork was painted in).  If the image is mode 'P' it is used as raw indices.
    * indexed texture, replace_palette=True: build a new <=256 colour palette from the
      image (PIL quantize) and write it to `palette_index` (other variants keep their
      old colours, which then no longer match - edit them with set_palette).
    * ARGB32 texture: stored directly.
    If the size differs the texture is resized in the file (resize_ok) and the legacy
    TextureInfo of the owning block is updated; cells keep their pixel rectangles.
    """
    from PIL import Image
    t = anm.textures[tex_index]
    w, h = img.size
    if (w, h) != (t.width, t.height):
        if not resize_ok:
            raise ValueError("size mismatch")
        t.width, t.height = w, h
        for b in anm.blocks:
            li = tex_index - b.tex_base
            if 0 <= li < len(b.texture_infos):
                b.texture_infos[li].width, b.texture_infos[li].height = w, h
    if not t.indexed:
        arr = np.asarray(img.convert("RGBA"), np.uint8)
        t.data = _rgba_to_argb(arr).tobytes()
        return
    if img.mode == "P" and not replace_palette:
        t.data = np.asarray(img, np.uint8).tobytes()
        return
    rgba = np.asarray(img.convert("RGBA"), np.uint8)
    if replace_palette:
        q = img.convert("RGBA").quantize(colors=255, method=Image.Quantize.FASTOCTREE)
        qp = np.array(q.getpalette("RGBA")[:255 * 4], np.uint8).reshape(-1, 4) if hasattr(q, "getpalette") else None
        pal = np.zeros((256, 4), np.uint8)
        pal[1:1 + len(qp)] = qp
        idx = np.asarray(q, np.uint8).astype(np.int32) + 1
        idx[rgba[..., 3] == 0] = 0
        set_palette(anm, palette_index, pal)
        t.data = idx.astype(np.uint8).tobytes()
        return
    pal = get_palette(anm, palette_index)
    t.data = quantize_to_palette(rgba, pal).astype(np.uint8).tobytes()


# --------------------------------------------------------------------------------------
# animation evaluation / rendering
# --------------------------------------------------------------------------------------

@dataclass
class DrawItem:
    node: int
    depth: int
    key: Key
    cell: Cell
    quad: np.ndarray          # (4,2) screen coords of the cell corners TL,TR,BR,BL (origin = feet)
    color: Tuple[int, ...]    # 5 x RGBA (TL,TR,BR,BL,centre); RGB 128 = 1.0, A 255 = opaque
    tex_global: int
    pal_local: int
    block: int = 0
    ext: Optional[tuple] = None   # mesh nodes: (centre xy, 5x2 UV offsets in texels for TL,TR,BR,BL,centre)


def _resolve_anim(anm: AnmFile, anim_index) -> Tuple[int, int]:
    """anim_index: int (flat index over all blocks), ('id', animation_id) or (block, idx)."""
    if isinstance(anim_index, tuple):
        if anim_index[0] == "id":
            for bi, ai, a in anm.all_animations():
                if a.id == anim_index[1]:
                    return bi, ai
            raise KeyError(anim_index)
        return anim_index
    flat = anm.all_animations()
    bi, ai, _ = flat[anim_index]
    return bi, ai


def list_animations(anm: AnmFile):
    """List of dicts: index (flat, use for render_frame), block, anim, id, root,
    length (frames @60fps), loop (start,end) or None, control [(time, cmd)], layers."""
    out = []
    for flat, (bi, ai, a) in enumerate(anm.all_animations()):
        b = anm.blocks[bi]
        info = animation_info(b, a)
        info.update(index=flat, block=bi, anim=ai, id=a.id, root=a.root)
        out.append(info)
    return out


def _timed_keys(anm: AnmFile, anim_ids):
    """[(block, key index)] of the keys the animations' node trees use, each once, in a fixed order"""
    ids = {int(i) for i in anim_ids}
    out = []
    for bi, b in enumerate(anm.blocks):
        keys = set()
        for a in b.animations:
            if a.id not in ids:
                continue
            for ni, _, _ in b.walk(a.root):
                n = b.nodes[ni]
                if n.first_key >= 0 and n.num_keys:
                    keys.add((n.first_key, n.num_keys))
        seen = set()
        for first, num in sorted(keys):
            for idx in range(first, min(len(b.keys), first + num)):
                if idx not in seen:
                    seen.add(idx)
                    out.append((bi, idx))
    return out


def key_times(anm: AnmFile, anim_ids):
    """the key times retime() changes, in its order (kept to retime from the original again later)"""
    return [anm.blocks[bi].keys[idx].time for bi, idx in _timed_keys(anm, anim_ids)]


def retime(anm: AnmFile, anim_ids, factor: float, base=None) -> int:
    """Make animations slower (factor > 1) or faster (< 1): every key time of their node trees (control keys -- the
    loop points -- included) times `factor`.  Each key is changed once even when several of the animations share a
    node; a node's key times stay increasing.  base: the times to scale from (key_times() taken before an earlier
    retime), so a second speed change doesn't stack on the first.  -> number of keys changed"""
    ids = {int(i) for i in anim_ids}
    done = 0
    order = _timed_keys(anm, anim_ids)
    base_of = {}
    if base is not None and len(base) == len(order):
        base_of = {k: int(t) for k, t in zip(order, base)}
    for bi, b in enumerate(anm.blocks):
        keys = set()
        for a in b.animations:
            if a.id not in ids:
                continue
            for ni, _, _ in b.walk(a.root):
                n = b.nodes[ni]
                if n.first_key >= 0 and n.num_keys:
                    keys.add((n.first_key, n.num_keys))
        scaled = set()
        for first, num in sorted(keys):
            last = -1
            for idx in range(first, min(len(b.keys), first + num)):
                k = b.keys[idx]
                if idx in scaled:                      # (a key two nodes share: changed once)
                    last = k.time
                    continue
                scaled.add(idx)
                t = int(round(base_of.get((bi, idx), k.time) * factor))
                if t <= last and k.time > 0:
                    t = last + 1
                t = max(0, min(0xFFFF, t))
                if t != k.time:
                    done += 1
                k.time = t
                last = t
    return done


def animation_info(b: AnmBlock, a: Animation) -> dict:
    root = b.nodes[a.root]
    ctl = [(k.time, k.flags & 0xFF) for k in b.node_keys(root)]
    length = 0
    layers = 0
    for ni, d, p in b.walk(a.root):
        ks = b.node_keys(b.nodes[ni])
        if ks:
            length = max(length, ks[-1].time)
        if any(k.cell for k in ks):
            layers += 1
    loop = None
    starts = [t for t, c in ctl if c == 1]
    ends = [t for t, c in ctl if c == 2]
    if ends:
        loop = (starts[0] if starts else 0, ends[0])
        length = ends[0]
    else:
        e5 = [t for t, c in ctl if c == 5]
        if e5:
            length = max(e5)
    return dict(length=length, loop=loop, control=ctl, layers=layers)


def control_clock(control, steps: int, releases=(), start: int = 0) -> Tuple[int, int]:
    """(time, steps held at a flag-5 key) of an animation after `steps` clock advances at 100 % speed, as the game's
    anm_actor_advance (0x1402f4f70) steps it; D1C's FUN_71000ea448 is the same switch (D1C-ANM-09, Unicorn-checked).

    control: [(time, command)] of the root node (animation_info()["control"]). On a control key at the current time:
      1 marks a loop start; 2 seeks back to the nearest earlier flag-1 key (else 0); 3 does the same until the actor
      is released, then goes on (a conditional loop: D5 casting poses 1501 loop until `cmd_6540` releases them);
      4 holds until released, then goes on; 5 holds for good. Any other time: + 1.
    releases: clock steps at which the actor was released (`cmd_6540`, script_cmd_unit_anim_end_wait 0x14016e040,
      which sets actor +0x39 at a flag-3/4 key; D1C wait-anim 0x68 / FUN_71000e62c0 does the same). A release is
      kept until a flag-3/4 key uses it (the kit does not block the script like the game's poll does).
    start: the time the clock starts from (`cmd_6530` sets the time directly, 0x1402f5740).
    D1CBULK1: the kit used to loop only on flag 2, so a flag-3 pose (Robo Attack's 1501) ran out and fell to idle."""
    keys = {}
    for t, c in control:
        keys[int(t)] = int(c)              # several keys at one time: the last one acts (the game's pointer walks on)
    starts = sorted(int(t) for t, c in control if int(c) == 1)
    rel = sorted(int(r) for r in releases)
    t, held, released, ri = int(start), 0, False, 0
    for i in range(max(0, int(steps))):
        while ri < len(rel) and rel[ri] <= i:
            released, ri = True, ri + 1
        c = keys.get(t)
        if c == 2 or (c == 3 and not released):
            ls = [s for s in starts if s < t] or [s for s in starts if s <= t]
            t = ls[-1] if ls else 0
            continue
        if c == 5 or (c == 4 and not released):
            held += 1
            continue
        if c in (3, 4):
            released = False
        t += 1
    return t, held


def _active_key(keys: List[Key], t: float):
    """(key, next_key_or_None, fraction) or None if t is before the first key."""
    if not keys or t < keys[0].time:
        return None
    i = 0
    for j, k in enumerate(keys):
        if k.time <= t:
            i = j
        else:
            break
    k = keys[i]
    if (k.flags & 0xFF) == 1 and i + 1 < len(keys) and keys[i + 1].time > k.time:
        n = keys[i + 1]
        return k, n, (t - k.time) / (n.time - k.time)
    return k, None, 0.0


_IDENT = Transform(0, 0, 0, 0, 100, 100, 0)
_WHITE = Color((128, 128, 128, 255) * 5)


def _get(lst, i, default):
    return lst[i] if 0 <= i < len(lst) else default


def _pivot_pts(b: AnmBlock, idx: int, n: int) -> np.ndarray:
    return np.array([[p.x, p.y] for p in (_get(b.pivots, idx + j, Pivot(0, 0)) for j in range(n))], float)


def _key_state(b: AnmBlock, node: Node, key: Key, nxt: Optional[Key], f: float):
    """Interpolated (x, y, sx, sy, rot), pivot-or-vertices, 5-colour tuple."""
    x = _get(b.transforms, key.xform, _IDENT)
    vals = np.array([x.x, x.y, x.sx, x.sy, x.rot], float)
    npts = 4 if node.mesh else 1
    pts = _pivot_pts(b, x.pivot, npts)
    col = np.array(_get(b.colors, key.color, _WHITE).rgba, float)
    if nxt is not None:
        y = _get(b.transforms, nxt.xform, _IDENT)
        vals += (np.array([y.x, y.y, y.sx, y.sy, y.rot], float) - vals) * f
        pts += (_pivot_pts(b, y.pivot, npts) - pts) * f
        col += (np.array(_get(b.colors, nxt.color, _WHITE).rgba, float) - col) * f
    return vals, pts, tuple(int(round(c)) for c in col)


def _mat(tx, ty, sx, sy, rot_deg):
    """parent-space matrix: translate * rotate(clockwise on screen, y down) * scale(percent)."""
    r = math.radians(rot_deg)
    c, s = math.cos(r), math.sin(r)
    return np.array([[c * sx / 100.0, -s * sy / 100.0, tx],
                     [s * sx / 100.0, c * sy / 100.0, ty],
                     [0, 0, 1]], float)


def _apply(m, pts):
    p = np.c_[pts, np.ones(len(pts))]
    return (m @ p.T)[:2].T


def _mesh_extra(b: AnmBlock, key: Key, nxt: Optional[Key], f: float) -> np.ndarray:
    """points 4..9 of a mesh node's 10-point group (centre vertex, then the UV offsets added to the cell's
    TL,TR,BR,BL corners and centre: sprite_queue_draw_command 0x14030f7b0), interpolated"""
    a = _pivot_pts(b, _get(b.transforms, key.xform, _IDENT).pivot, 10)[4:]
    if nxt is not None:
        z = _pivot_pts(b, _get(b.transforms, nxt.xform, _IDENT).pivot, 10)[4:]
        a = a + (z - a) * f
    return a


def blend_mode(cell: Cell) -> int:
    """the game's blend mode of a cell (high byte of unk2): 1 normal, 2 / 3 additive, 4 multiply"""
    m = cell.unk2 >> 8
    return m if m in (2, 3, 4) else 1


NESTED = 0x100                 # key flags: draw animation params[key.param] here (the node's transform applies)


def is_nested(k) -> bool:
    return (k.flags & 0xFF00) == NESTED and not k.cell


def is_stub(anm: AnmFile, bi: int, ai: int) -> bool:
    """an animation that draws no picture of its own (the shared poses that show another animation through a
    0x100 key); in ordinary animations 0x100 keys mean something else (weapon / part references).

    The answer is cached on the AnmFile object itself.  A module-level cache keyed by `id(anm)` served a
    freed file's answer for a different file - CPython reuses object ids after collection - which showed up
    as flaky pixel mismatches between two identical runs (ANIMALL2, 2026-10-29: motions 10021, 10001, 1001
    failing on different packs each run)."""
    cache = getattr(anm, "_stub_cache", None)
    if cache is None:
        cache = anm._stub_cache = {}
    key = (bi, ai)
    hit = cache.get(key)
    if hit is None:
        b = anm.blocks[bi]
        hit = cache[key] = animation_info(b, b.animations[ai])["layers"] == 0
    return hit


def has_animation(anm: AnmFile, anim_id) -> bool:
    try:
        _resolve_anim(anm, ("id", int(anim_id)))
        return True
    except (KeyError, TypeError, ValueError):
        return False


def _live_child(keys: List[Key], t: float):
    """The 0x100 key whose child actor is running at time t on a node: the last spawn (0x100) or despawn (0x200) key at or
    before t, when it is a spawn (D1C-ANM-20: the child has its own clock and lives until a 0x200 key).  Both need a valid
    parameter index (0 <= param < 0x8000) and neither looks at the key's cell (anm_node_dispatch_attachments 0x1402f9130,
    D4ANIM1).  None when no child is alive."""
    live = None
    for k in keys:
        if k.time > t:
            break
        hi = k.flags & 0xFF00
        if hi == 0x200 and 0 <= k.param < 0x8000:
            # D4ANIM1: anm_node_dispatch_attachments (0x1402f9130) despawns on byte +3 == 2 at the key's tick whatever
            # the key's cell is (the importer's D4 banks carry the parent's cell on the despawn key) and when
            # param >= 0; the old `not k.cell` test left the child alive (Gig 1021) and missed spawns on keys with an empty cell
            # (Arsailles 1051 smoke).
            live = None
        elif hi == NESTED and 0 <= k.param < 0x8000:
            live = k            # spawn on byte +3 == 1, also when the key carries a (usually empty) cell
    return live


def evaluate(anm: AnmFile, anim_index, time: float, nested: bool = False, _depth: int = 0,
             game: bool = False) -> List[DrawItem]:
    """Evaluate the node tree of an animation at `time` (frames). Returns draw items in
    painting order (back to front).  nested: a stub animation (no pictures of its own) shows the animation its 0x100
    keys name (the shared humanoid poses: a hurt / guard animation with a shake around it) -- for showing only:
    those items belong to the other animation (editing tools leave nested off).
    game: draw what the game draws -- node root+1 and its children only (see render_root_problems); the default
    walks the root's own child/next links, which is the same picture for every native animation.  With nested and
    game, an ordinary (non-stub) animation also draws the child actors its 0x100 keys start (D1CANIM1, D1C-ANM-20:
    the child runs on its own clock from the key's time, looping and holding by its control keys, until a 0x200 key)."""
    bi, ai = _resolve_anim(anm, anim_index)
    b = anm.blocks[bi]
    a = b.animations[ai]
    items: List[DrawItem] = []
    nest = nested and _depth < 3 and is_stub(anm, bi, ai)
    children = bool(game and nested and not nest and _depth < 3)   # D1C-ANM-20: a 0x100 key starts a child actor

    def rec(ni, parent_m, depth, seen, siblings=True):
        while 0 <= ni < len(b.nodes) and ni not in seen:
            seen.add(ni)
            n = b.nodes[ni]
            ks = b.node_keys(n)
            m = parent_m
            act = _active_key(ks, time) if ks else None
            visible = not ks or act is not None
            if act is not None:
                k, nx, f = act
                vals, pts, col = _key_state(b, n, k, nx, f)
                m = parent_m @ _mat(*vals)
                if k.cell and k.cell < len(b.cells):
                    c = b.cells[k.cell]
                    ext = None
                    if n.mesh:          # 4 explicit vertices (TL,TR,BR,BL) relative to the node
                        quad = _apply(m, pts)
                        ten = _mesh_extra(b, k, nx, f)
                        ext = (_apply(m, ten[:1])[0], ten[1:])
                    else:               # rectangle placed so that the pivot lands on (x,y)
                        px, py = pts[0]
                        quad = _apply(m, np.array([[0, 0], [c.w, 0], [c.w, c.h], [0, c.h]], float)
                                      - [px, py])
                    items.append(DrawItem(ni, depth, k, c, quad, col, b.tex_base + c.tex, c.pal, bi, ext))
                elif nest and is_nested(k):
                    sub_id = b.params[k.param] if 0 <= k.param < len(b.params) else None
                    if sub_id is not None and sub_id != a.id and has_animation(anm, sub_id):
                        sub = evaluate(anm, ("id", sub_id), max(0.0, time - k.time), True, _depth + 1, game)
                        items.extend(reversed([DrawItem(it.node, it.depth + depth, it.key, it.cell, _apply(m, it.quad),
                                                        it.color, it.tex_global, it.pal_local, it.block)
                                               for it in sub]))
            if children and ks and not n.id:        # anonymous nodes only: a named node's 0x100 key binds (body, weapon)
                live = _live_child(ks, time)
                if live is not None:
                    sub_id = b.params[live.param] if 0 <= live.param < len(b.params) else None
                    if sub_id is not None and sub_id != a.id and has_animation(anm, sub_id):
                        sbi, sai = _resolve_anim(anm, ("id", sub_id))
                        ctl = animation_info(anm.blocks[sbi], anm.blocks[sbi].animations[sai])["control"]
                        st = control_clock(ctl, int(time - live.time))[0] if ctl else max(0.0, time - live.time)
                        sub = evaluate(anm, ("id", sub_id), float(st), True, _depth + 1, game)
                        items.extend(reversed([DrawItem(it.node, it.depth + depth, it.key, it.cell, _apply(m, it.quad),
                                                        it.color, it.tex_global, it.pal_local, it.block)
                                               for it in sub]))
            if visible and n.child >= 0:
                rec(n.child, m, depth + 1, seen)
            if not siblings:
                break
            ni = n.next

    if game:        # past the node table the game reads the key table as a node: nothing sensible -> nothing
        rec(a.root + 1, np.eye(3), 0, set(), siblings=False)
    else:
        rec(a.root, np.eye(3), 0, set())
    # file order = front to back (the first node is drawn on top) -> reverse for painting
    items.reverse()
    return items


def render_root_problems(block: AnmBlock) -> List[Tuple[int, str]]:
    """[(animation id, reason)] for animations the game does not draw the way evaluate()'s default walk does.

    The game builds an animation's drawing from node root+1 and that node's children only
    (anm_actor_build_render_root 0x1402f5450 -> anm_node_build_tree 0x1402f6950); the root itself is only the control
    track (anm_actor_seek / anm_actor_advance read its keys).  It never follows the root's child or next link.  Every
    native animation (all 5,484 in anm_resident) is laid out that way: root.child -1, root.next = root+1, and node
    root+1 has no siblings.  A stub built as [body][root -> child body] (BACKVIEW1: PT1030ANIM's wheel stubs) makes
    1001 draw node root+1 = 1007's body (the back idle, shown from the front) and 1007 read past the node table
    (nothing on screen), although the kit's walk draws both."""
    return [(a.id, why) for a in block.animations for why in [render_root_problem(block, a)] if why]


def render_root_problem(block: AnmBlock, a: Animation) -> Optional[str]:
    """render_root_problems() for one animation: the reason, or None when the game draws what the kit draws."""
    r, n = a.root, len(block.nodes)
    if not 0 <= r + 1 < n:
        return f"node root+1 ({r + 1}) is past the node table ({n})"
    if block.nodes[r].child != -1 or block.nodes[r].next != r + 1:
        return (f"root {r} links child {block.nodes[r].child} / next {block.nodes[r].next}; "
                f"the game draws node {r + 1}")
    if block.nodes[r + 1].next != -1:
        return f"node {r + 1} has siblings the game never draws"
    return None


def render_root_mismatches(anm_file: AnmFile) -> List[Tuple[int, int, str]]:
    """[(block id, animation id, reason)]: animations whose picture in the game (evaluate(game=True)) differs from the
    kit's at some key time, nested stubs shown.  render_root_problems() with the harmless cases (an empty animation
    that draws nothing either way) left out."""
    out = []
    sig = lambda its: sorted((it.block, it.node, it.key.cell) for it in its)   # noqa: E731
    for bi, b in enumerate(anm_file.blocks):
        for ai, a in enumerate(b.animations):
            why = render_root_problem(b, a)
            if not why:
                continue
            for t in frame_times(anm_file, (bi, ai)):
                kit = evaluate(anm_file, (bi, ai), t, nested=True)
                game = evaluate(anm_file, (bi, ai), t, nested=True, game=True)
                if sig(kit) != sig(game):
                    out.append((b.id, a.id, f"{why}; at frame {t} the kit draws {len(kit)} part(s), the game "
                                            f"{len(game)}" + (" other ones" if len(kit) == len(game) else "")))
                    break
    return out


def frame_times(anm: AnmFile, anim_index) -> List[int]:
    """Distinct key times of an animation (the 'frames' of render_frame)."""
    bi, ai = _resolve_anim(anm, anim_index)
    b = anm.blocks[bi]
    ts = set()
    for ni, d, p in b.walk(b.animations[ai].root):
        for k in b.node_keys(b.nodes[ni]):
            ts.add(k.time)
    info = animation_info(b, b.animations[ai])
    return sorted(t for t in ts if not info["loop"] or t <= info["loop"][1]) or [0]


def _cell_image(anm: AnmFile, it: DrawItem, variant: int, cache: dict):
    """Crop of the cell (RGBA). variant = colour variant (palette offset within the block)."""
    key = (it.tex_global, it.pal_local, variant, it.block)
    if key not in cache:
        if it.tex_global >= len(anm.textures):
            cache[key] = None
        else:
            b = anm.blocks[it.block]
            npal = len(b.palette_infos)
            gp = b.pal_base + min(it.pal_local + variant, max(0, npal - 1)) if anm.palettes else 0
            cache[key] = texture_to_image(anm, it.tex_global, min(gp, max(0, len(anm.palettes) - 1)))
    im = cache[key]
    if im is None:
        return None
    c = it.cell
    return im.crop((c.x, c.y, c.x + c.w, c.y + c.h))


def _homography(src, dst):
    """3x3 H with H @ src_i ~ dst_i (4 point pairs)."""
    A = []
    for (x, y), (u, v) in zip(src, dst):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        A.append([0, 0, 0, x, y, 1, -v * x, -v * y])
    h = np.linalg.solve(np.array(A, float), np.array(dst, float).reshape(-1))
    return np.append(h, 1).reshape(3, 3)


def item_bounds(items: List[DrawItem]):
    if not items:
        return (-8, -8, 8, 8)
    allp = np.concatenate([it.quad for it in items])
    return (min(-4, math.floor(allp[:, 0].min()) - 2), min(-4, math.floor(allp[:, 1].min()) - 2),
            max(4, math.ceil(allp[:, 0].max()) + 2), max(4, math.ceil(allp[:, 1].max()) + 2))


def render_items(anm: AnmFile, items: List[DrawItem], palette_index: int = 0, scale: float = 1.0,
                 bounds=None, background=(0, 0, 0, 0), show_origin: bool = False,
                 apply_color: bool = True, game_blend: bool = False):
    """Compose draw items (normal alpha blending). Returns (PIL image, (origin_x, origin_y)).
    game_blend: also honour what only the game draws: a mesh node's UV offsets and centre vertex (four
    triangles around the centre) and a cell's additive blend mode."""
    from PIL import Image, ImageDraw
    cache = {}
    x0, y0, x1, y1 = bounds if bounds is not None else item_bounds(items)
    W = max(1, int(math.ceil((x1 - x0) * scale)))
    H = max(1, int(math.ceil((y1 - y0) * scale)))
    canvas = Image.new("RGBA", (W, H), tuple(background))
    for it in items:
        c = it.cell
        if c.w == 0 or c.h == 0:
            continue
        src = _cell_image(anm, it, palette_index, cache)
        if src is None:
            continue
        col = it.color
        if game_blend and (blend_mode(c) in (2, 3) or
                           (it.ext is not None and (np.any(it.ext[1]) or col[:4] != col[16:20]))):
            _draw_mesh(canvas, anm, it, palette_index, (x0, y0), scale, cache, apply_color)
            continue
        if apply_color and (col[:4] != (128, 128, 128, 255)):
            arr = np.asarray(src, np.float32).copy()
            arr[..., :3] *= np.array(col[:3], np.float32) / 128.0
            arr[..., 3] *= col[3] / 255.0
            src = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")
        dst = (it.quad - [x0, y0]) * scale
        e1, e2 = dst[1] - dst[0], dst[3] - dst[0]
        if abs(e1[0] * e2[1] - e1[1] * e2[0]) < 1e-6:
            continue                      # degenerate (zero width) quad
        srcq = [(0, 0), (c.w, 0), (c.w, c.h), (0, c.h)]
        try:
            Hm = _homography(dst, srcq)   # output pixel -> source pixel
        except np.linalg.LinAlgError:
            continue
        layer = src.transform((W, H), Image.PERSPECTIVE, data=tuple(Hm.reshape(-1)[:8]),
                              resample=Image.BILINEAR)
        canvas.alpha_composite(layer)
    origin = (-x0 * scale, -y0 * scale)
    if show_origin:
        d = ImageDraw.Draw(canvas)
        ox, oy = origin
        d.line((ox - 6, oy, ox + 6, oy), fill=(255, 0, 0, 255))
        d.line((ox, oy - 6, ox, oy + 6), fill=(255, 0, 0, 255))
    return canvas, origin


def _draw_mesh(canvas, anm: AnmFile, it: DrawItem, variant: int, origin, scale: float, cache: dict,
               apply_color: bool) -> None:
    """one quad as the game draws it: four triangles around the centre vertex, texture coordinates from the
    cell corners plus the node's UV offsets, then normal or additive blending.  One colour per quad (TL's)."""
    from PIL import Image, ImageDraw
    c = it.cell
    key = ("sheet", it.tex_global, it.pal_local, variant, it.block)
    if key not in cache:
        whole = Cell(c.tex, c.pal, 0, 0, 0, 0, anm.textures[it.tex_global].width,
                     anm.textures[it.tex_global].height, 0)
        cache[key] = _cell_image(anm, DrawItem(it.node, 0, it.key, whole, it.quad, it.color, it.tex_global,
                                               it.pal_local, it.block), variant, {})
    sheet = cache[key]
    corners = np.array([[0, 0], [c.w, 0], [c.w, c.h], [0, c.h]], float)
    if it.ext is not None:
        uv = corners + it.ext[1][:4] + [c.x, c.y]
        uvc = np.array([c.w / 2.0, c.h / 2.0]) + it.ext[1][4] + [c.x, c.y]
        centre = it.ext[0]
    else:
        uv, uvc, centre = corners + [c.x, c.y], np.array([c.x + c.w / 2.0, c.y + c.h / 2.0]), it.quad.mean(axis=0)
    dst = (it.quad - origin) * scale
    dc = (np.asarray(centre) - origin) * scale
    pts = np.vstack([dst, dc[None]])
    bx0, by0 = np.floor(pts.min(axis=0)).astype(int)
    bx1, by1 = np.ceil(pts.max(axis=0)).astype(int)
    bx0, by0 = max(0, bx0), max(0, by0)
    bx1, by1 = min(canvas.width, bx1), min(canvas.height, by1)
    if bx1 <= bx0 or by1 <= by0:
        return
    size = (int(bx1 - bx0), int(by1 - by0))
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    for i in range(4):
        j = (i + 1) % 4
        tri = np.array([dst[i], dst[j], dc]) - [bx0, by0]
        M = np.c_[tri, np.ones(3)]
        if abs(np.linalg.det(M)) < 1e-6:
            continue
        coef = np.linalg.solve(M, np.array([uv[i], uv[j], uvc]))     # output pixel -> texel
        part = sheet.transform(size, Image.AFFINE, (coef[0, 0], coef[1, 0], coef[2, 0],
                                                    coef[0, 1], coef[1, 1], coef[2, 1]), resample=Image.BILINEAR)
        mask = Image.new("L", size, 0)
        ImageDraw.Draw(mask).polygon([tuple(p) for p in tri], fill=255, outline=255)
        layer.paste(part, (0, 0), mask)
    src = np.asarray(layer, np.float32).copy()
    if apply_color:
        src[..., :3] *= np.array(it.color[:3], np.float32) / 128.0
        src[..., 3] *= it.color[3] / 255.0
    src = np.clip(src, 0, 255)
    if blend_mode(c) in (2, 3):
        box = (int(bx0), int(by0), int(bx1), int(by1))
        under = np.asarray(canvas.crop(box), np.float32).copy()
        under[..., :3] = np.clip(under[..., :3] + src[..., :3] * src[..., 3:4] / 255.0, 0, 255)
        canvas.paste(Image.fromarray((under + 0.5).astype(np.uint8), "RGBA"), box[:2])
    else:
        canvas.alpha_composite(Image.fromarray((src + 0.5).astype(np.uint8), "RGBA"), (int(bx0), int(by0)))


def render_frame(anm: AnmFile, anim_index, frame_index: int = 0, palette_index: int = 0,
                 time: Optional[float] = None, **kw):
    """Render the pose of animation `anim_index` at its `frame_index`-th key time (or at an
    explicit `time` in frames) as a PIL RGBA image cropped to the sprite (+2px).
    palette_index = colour variant (0 = default).  anim_index: flat index (see
    list_animations), ('id', 1001) or (block, anim).  kw -> render_items (scale, bounds,
    background, show_origin)."""
    if time is None:
        ts = frame_times(anm, anim_index)
        time = ts[min(frame_index, len(ts) - 1)]
    items = evaluate(anm, anim_index, time)
    img, origin = render_items(anm, items, palette_index, **kw)
    return img


def render_animation_strip(anm: AnmFile, anim_index, palette_index: int = 0, step: Optional[int] = None,
                           max_frames: int = 24, background=(0, 96, 0, 255)):
    """Horizontal strip of frames sharing common bounds (red cross = origin)."""
    from PIL import Image
    ts = frame_times(anm, anim_index)
    if step:
        ts = list(range(0, max(ts) + 1, step))
    ts = ts[:max_frames]
    all_items = [evaluate(anm, anim_index, t) for t in ts]
    b = item_bounds([it for items in all_items for it in items])
    frames = [render_items(anm, items, palette_index, bounds=b, background=background,
                           show_origin=True)[0] for items in all_items]
    W = sum(f.width for f in frames)
    strip = Image.new("RGBA", (max(1, W), frames[0].height if frames else 1), background)
    x = 0
    for f in frames:
        strip.paste(f, (x, 0))
        x += f.width
    return strip


# --------------------------------------------------------------------------------------
# character lookup
# --------------------------------------------------------------------------------------

@dataclass
class CharSprite:
    record: int            # char.dat record index
    name: str              # EN name
    title: str             # EN class / title
    graphics_id: int       # char.dat +0xDE (u16) (+0xD0 = same except for NPC/special records)
    base_id: int           # char.dat +0xF6 (u16) "base character" id (faces/portraits, fallback)
    anm: int               # sprite file number = graphics_id - graphics_id % 10  (anmNNNN0)
    anm_light: int         # anm + 1: reduced copy (same sheets/palettes, fewer anims)
    palette: int           # colour variant = graphics_id % 10 (generic class tier)
    motion_set: Optional[str] = None   # 'resident:1' if the file has no standard motions

    @property
    def exists(self):
        from . import util
        return os.path.exists(os.path.join(util.EXTRACTED, "Anime", "ANM_HI_JP", "anm%05d.dat" % self.anm))


CHAR_REC_SIZE = 908
CHAR_NAME_OFFSETS = [0xF8, 0x12C, 0x160, 0x194, 0x1C8]     # JP, EN, FR, zh-TW, KO (52 bytes each)
CHAR_TITLE_OFFSETS = [0x1FC, 0x240, 0x284, 0x2C8, 0x30C]    # 68 bytes each
CHAR_GRAPHICS_OFFSET = 0xDE
CHAR_BASE_OFFSET = 0xF6


def read_char_table(path: Optional[str] = None) -> List[CharSprite]:
    from . import util
    p = path or os.path.join(util.EXTRACTED, "Database", "Database_0", "char.dat")
    d = open(p, "rb").read()
    count = struct.unpack_from("<I", d, 0)[0]
    rec = (len(d) - 4) // count
    out = []
    for i in range(count):
        r = d[4 + i * rec:4 + (i + 1) * rec]
        gid = struct.unpack_from("<H", r, CHAR_GRAPHICS_OFFSET)[0]
        base = struct.unpack_from("<H", r, CHAR_BASE_OFFSET)[0]
        out.append(CharSprite(i, _cstr(r, CHAR_NAME_OFFSETS[1], 52), _cstr(r, CHAR_TITLE_OFFSETS[1], 68),
                              gid, base, gid - gid % 10, gid - gid % 10 + 1, gid % 10))
    return out


def find_character_anm(name: str) -> List[CharSprite]:
    """Search char.dat (EN name or title, case-insensitive substring; exact matches first) and
    return CharSprite entries: which anmNNNNN file draws the character and which palette
    (colour variant) it uses.  e.g. find_character_anm('Killia')[0].anm == 10."""
    q = name.lower()
    hits = [c for c in read_char_table() if q in c.name.lower() or q in c.title.lower()]
    hits.sort(key=lambda c: (c.name.lower() != q and c.title.lower() != q, c.record))
    for c in hits:
        c.motion_set = None
        try:
            if c.exists:
                from . import util
                f = os.path.join(util.EXTRACTED, "Anime", "ANM_HI_JP", "anm%05d.dat" % c.anm)
                with open(f, "rb") as fh:
                    head = fh.read(0x2C)
                nanim = struct.unpack_from("<H", head, 0x26)[0]
                if nanim < 20:
                    c.motion_set = "resident:1"
        except OSError:
            pass
    return hits


def bind_motion_set(motion: AnmFile, block_index: int, sprite: AnmFile) -> AnmFile:
    """Combine a shared motion block (e.g. anm_resident block with id 1 = humanoid motions)
    with a character's sprite file (textures + palettes).  The result is a view for
    rendering only (do not save it).  Cells of the motion block index the sprite's textures."""
    import copy
    b = copy.copy(motion.blocks[block_index])
    b.tex_base = 0
    b.pal_base = 0
    b.palette_infos = list(sprite.blocks[0].palette_infos)
    return AnmFile([b], sprite.textures, sprite.palettes)


def _cstr(b, o, n=60):
    s = b[o:o + n].split(b"\0")[0]
    return s.decode("utf-8", "replace")
