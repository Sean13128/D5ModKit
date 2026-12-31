"""cmd_3c30 picks one of several pictures of a texture: also for the ARGB ones that converted Disgaea 4 models carry (a claw that is blue
in set 0 and red in set 1 was drawn blue, 2026-12-28)."""
import struct

import numpy as np

from d5gui.skilledit import glrender
from d5lib import obf

W = H = 4


def texture(*argb, fmt=obf.FMT_ARGB, size=None):
    body = b"".join(bytes(c) * (W * H) for c in argb)
    head = bytes([fmt, 1, 1, 1]) + struct.pack(">HHII", W, H, 0x10000, len(body) if size is None else size)
    return obf.Texture(b"\x6c\0\0\0" + head + body)


def model(t):
    m = glrender.ModelGPU.__new__(glrender.ModelGPU)
    m.textures, m.tex_layers, m._rgba = [t], [glrender.tex_layers(t)], {}
    return m


BLUE, RED = (200, 10, 20, 250), (100, 240, 30, 40)          # A, R, G, B


def test_each_set_has_its_own_colours():
    m = model(texture(BLUE, RED))
    assert m.tex_layers == [2]
    assert m.rgba(0, 0).shape == m.rgba(0, 1).shape == (H, W, 4)
    assert m.rgba(0, 0)[0, 0].tolist() == [10, 20, 250, 200]
    assert m.rgba(0, 1)[0, 0].tolist() == [240, 30, 40, 100]


def test_one_set_stays_one():
    assert glrender.tex_layers(texture(BLUE)) == 1


def test_a_block_compressed_picture_is_never_split():
    """the game takes the whole data size as one picture there"""
    t = obf.Texture(b"\x6c\0\0\0" + bytes([obf.FMT_DXT5, 1, 1, 1]) + struct.pack(">HHII", W, H, 0x10000, 32) + bytes(32))
    assert glrender.tex_layers(t) == 1


def four_bit(*words, layers=1):
    body = b"".join(struct.pack(">H", w) * (W * H) for w in words)
    return obf.Texture(b"\x6c\0\0\0" + bytes([obf.FMT_4444, 1, 1, 1]) + struct.pack("<HHII", W, H, 1, len(body)) + body)


def test_the_games_own_effect_pictures_are_four_bit_colour():
    """0x0c: A R G B, four bits each (Burn Down's fire, effect 101: set 0 orange, set 1 white; read as grey until 2026-12-28)"""
    m = model(four_bit(0xF930, 0xF555))
    assert m.tex_layers == [2]
    assert m.rgba(0, 0)[0, 0].tolist() == [9 * 17, 3 * 17, 0, 255]
    assert m.rgba(0, 1)[0, 0].tolist() == [85, 85, 85, 255]


def test_four_bit_pictures_survive_a_replacement():
    t = four_bit(0xF930, 0x8ABC)
    before = t.txf
    t.replace_image(t.to_image())
    assert t.txf == before


def test_a_format_the_viewer_cannot_read_stays_a_white_square():
    """0x0a holds sets too (two bytes a pixel) but has no reader here: no crash, the same stand-in as for set 0"""
    m = model(obf.Texture(b"\x6c\0\0\0" + bytes([0x0A, 1, 1, 1]) + struct.pack(">HHII", W, H, 0x10000, W * H * 4) + bytes(W * H * 4)))
    assert m.tex_layers == [2]
    assert m.rgba(0, 1).tolist() == m.rgba(0, 0).tolist() == np.full((4, 4, 4), 255).tolist()


def test_the_byte_order_comes_from_the_mark_as_in_the_game():
    """1 at +8 says in which order the header is written (0x14030fff0).  1705, the rocks around Lilith's divine skill, is
    the one ARGB4444 model written the other way round: read as 16384 x 16384 it was drawn plain white.  It names four
    colour sets and holds two."""
    pixel = bytes([0xF6, 0x43])                                         # A 15, R 6, G 4, B 3: brown
    body = pixel * (W * H) + bytes([0xFF, 0x30]) * (W * H)
    size = 4 * W * H * 2
    little = bytes([obf.FMT_LA, 1, 1, 1]) + struct.pack("<HHII", W, H, 1, size) + body
    big = bytes([obf.FMT_LA, 1, 1, 1]) + struct.pack(">HHHHI", W, H, 1, 0, size) + body
    for blob, order in ((little, "<"), (big, ">")):
        t = obf.Texture(b"\0\0\0\0" + blob)
        assert (t.endian, t.width, t.height, t.layers) == (order, W, H, 2)
        assert t.decodable and t.to_image().getpixel((0, 0)) == (0x66, 0x44, 0x33, 0xFF)
