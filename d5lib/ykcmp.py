"""YKCMP_V1 container: 'YKCMP_V1' u32 type, u32 total_size(incl. header), u32 raw_size.
type 7 = zlib stream, type 4 = Yukes LZ."""
import struct
import zlib

MAGIC = b"YKCMP_V1"


def is_ykcmp(data: bytes) -> bool:
    return data[:8] == MAGIC


def _yk_lz(src: bytes, pos: int, size: int) -> bytes:
    out = bytearray()
    n = len(src)
    while len(out) < size and pos < n:
        b = src[pos]; pos += 1
        if b < 0x80:
            out += src[pos:pos + b]; pos += b
            continue
        if b < 0xC0:
            length = ((b >> 4) & 0x3) + 1
            dist = (b & 0xF) + 1
        elif b < 0xE0:
            length = (b & 0x3F) + 2
            dist = src[pos] + 1; pos += 1
        else:
            b2 = src[pos]; b3 = src[pos + 1]; pos += 2
            length = (((b & 0x1F) << 4) | (b2 >> 4)) + 3
            dist = (((b2 & 0xF) << 8) | b3) + 1
        start = len(out) - dist
        if length <= dist:
            out += out[start:start + length]
        else:
            for k in range(length):
                out.append(out[start + k])
    return bytes(out)


def decompress(data: bytes) -> bytes:
    if not is_ykcmp(data):
        return data
    typ, total, raw = struct.unpack_from("<III", data, 8)
    if typ == 7:
        out = zlib.decompress(data[20:total])
    elif typ == 4:
        from . import lzs_native                  # ~100x faster (a big font texture: 1.5 s in Python)
        out = lzs_native.yk_lz(data, 20, raw)
        if out is None:
            out = _yk_lz(data, 20, raw)
    else:
        raise ValueError(f"unknown YKCMP type {typ}")
    if len(out) != raw:
        raise ValueError(f"YKCMP size mismatch {len(out)} != {raw}")
    return out


CACHE_MIN = 1 << 16        # smaller inputs compress in under a millisecond: not worth a cache file
_code = None


def _compress(raw: bytes, level: int = 9) -> bytes:
    z = zlib.compress(raw, level)
    return MAGIC + struct.pack("<III", 7, len(z) + 20, len(raw)) + z


def compress(raw: bytes, level: int = 9) -> bytes:
    """Always writes the zlib (type 7) variant, which the game accepts.  The result of a large input is kept in the
    build cache (d5lib.buildcache), keyed by the bytes, the level, this function and the zlib in use: the same effect
    models are compressed again by every install (INSTALLFAST1)."""
    global _code
    from . import buildcache
    if len(raw) < CACHE_MIN or buildcache.cache_dir() is None:
        return _compress(raw, level)
    if _code is None:
        _code = buildcache.code_hash(_compress, zlib.ZLIB_VERSION, zlib.ZLIB_RUNTIME_VERSION, MAGIC)
    return buildcache.cached("ykcmp", buildcache.make_key("ykcmp", _code, bytes(raw), level),
                             lambda: _compress(raw, level))
