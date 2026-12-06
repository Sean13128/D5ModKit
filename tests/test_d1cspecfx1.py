"""D1CSPECFX1: effect colour and direction rules of the D1C -> D5 scene translation (offline, synthetic + one source check)."""
import sys
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))

from d5lib import d1cscene, d1ceffects  # noqa: E402


class SpecFx(unittest.TestCase):
    def test_negative_speed_is_reversed_not_dropped(self):
        self.assertTrue(d1cscene.effect_reversed(dict(speed=0xFF9C)))        # -100 %
        self.assertFalse(d1cscene.effect_reversed(dict(speed=100)))
        self.assertFalse(d1cscene.effect_reversed(dict(speed=0)))


if __name__ == "__main__":
    unittest.main()
