"""D1CCUTINPAD1: every one of a class's ten cut-in slots carries an authored picture.

Synthetic banks and stubbed source pictures only: no game data.
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

from d5lib import anm
from d5lib.importers import d1c as d1c_importer
from d5lib.importers import d1c_art

BODY, PHYSICAL, FAMILY = 2180, 2750, 11930
SIZE = (8, 16)


def picture(block):
    """One flat colour per source block, so a bank's texture names the block it came from."""
    shade = (int(block) - BODY) * 20
    return Image.new('RGBA', SIZE, (shade, 255 - shade, 7, 255))


def derived_bank(number):
    """What the build writes before the art step: an RGBA cut-in bank with a sprite-made picture."""
    f = anm.AnmFile([anm.AnmBlock(number)], [], [])
    anm.add_texture(f, SIZE[0], SIZE[1], indexed=False)
    anm.image_to_texture(f, 0, Image.new('RGBA', SIZE, (1, 2, 3, 255)))
    return f.to_bytes()


class CutinSlots(unittest.TestCase):
    def setUp(self):
        self.mod = Path(tempfile.mkdtemp(prefix='d1ccutinpad-'))
        self.anime = self.mod / d1c_importer.BANK_DIR
        self.anime.mkdir(parents=True)
        for colour in range(10):
            (self.anime / f'anm{10000 + PHYSICAL + colour:05d}.lzs').write_bytes(derived_bank(10000 + PHYSICAL + colour))
        patches = [
            mock.patch.object(d1c_art, 'resolve_block', lambda body, palette, cid=None: (body + 1 + palette, False)),
            mock.patch.object(d1c_art, 'has_cutin', lambda block: BODY < int(block) <= BODY + 6),
            mock.patch.object(d1c_art, 'cutin_picture', picture),
            mock.patch.object(d1c_art, 'hd_face_picture', lambda cid, colour=None, cutout=False: (1, Image.new('RGBA', (4, 4)))),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def install(self):
        return d1c_art.install_authored(self.mod, kind='class', target=FAMILY, physical=PHYSICAL, body=BODY,
                                        palettes=6, character_id=BODY, face_source='hd')

    def block_of(self, colour):
        t = anm.load(self.anime / f'anm{10000 + PHYSICAL + colour:05d}.lzs').textures[0]
        for block in range(BODY + 1, BODY + 7):
            if t.data == anm._rgba_to_argb(np.asarray(picture(block))).tobytes():
                return block
        return None

    def test_all_ten_slots_hold_a_source_cutin_and_padding_repeats_colour_0(self):
        written = self.install()
        self.assertEqual([self.block_of(c) for c in range(10)],
                         [BODY + 1 + c for c in range(6)] + [BODY + 1] * 4)
        self.assertEqual(len(written['cutin_slots']), 10)
        self.assertEqual(written['cutin_slots'][f'anm{10000 + PHYSICAL + 7:05d}.lzs'],
                         dict(colour=7, source_colour=0, block=BODY + 1))
        self.assertEqual(len([f for f in written['face'] if not f.startswith('classes/')]), 6)   # faces unchanged: 6

    def test_gate_passes_then_fails_on_a_sprite_made_slot_and_on_a_missing_slot(self):
        written = self.install()
        gate = d1c_importer.Importer._cutin_slots_ok
        self.assertTrue(gate(self.mod, written['cutin_slots']))
        name = f'anm{10000 + PHYSICAL + 8:05d}.lzs'
        (self.anime / name).write_bytes(derived_bank(10000 + PHYSICAL + 8))
        self.assertFalse(gate(self.mod, written['cutin_slots']))
        six = {k: v for k, v in written['cutin_slots'].items() if v['colour'] < 6}      # the old loop's result
        self.assertFalse(gate(self.mod, six))


if __name__ == '__main__':
    unittest.main()
