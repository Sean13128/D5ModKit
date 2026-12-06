"""DRPGTEXTFIT1: the drawn width of a text line, as Disgaea 5 measures it.

The game draws every UI string with a per-character advance that does not depend on the font file: ``0x1402C8110``
(``ui_text_advances_advance``) returns 8 for a space, ``round(entry * 0.67)`` from a 95-entry table (``0x1402C8310``) for
ASCII, and 26 for every other character the importer writes (kana, kanji, full-width forms).  ``0x1403F91E0`` sums them
(plus a kerning table gated on a flag whose state is not known; the kerning is left out here).  Evidence class: game code
(Sorrow's Ghidra export in ``/Volumes/Data/Decomp/d5/functions``), not a pixel measurement.  The unit is the 26 px layout
unit; the on-screen scale (23/26 for EN and FR, see ``fonts_skits_audio.md`` A.3) cancels because the limit is a per-language
vanilla maximum measured with the same function.

The limit of a language slot is the widest vanilla ``charhelp`` line in that slot (``drpg-text-width-limits.json``: numbers
only, measured by ``tools/drpg_text_width.py --survey`` on a clean Disgaea 5 copy).  Accented Latin letters are measured as
their base letter (``0x1402C84D0``'s table is not decoded); this only touches the vanilla French survey.
"""
import json
import math
import unicodedata
from pathlib import Path

HERE = Path(__file__).parent
LIMITS = HERE / 'drpg-text-width-limits.json'
# the 95 entries of 0x1402C8310 for ' '..'~' (read from the decompile, 2026-11-27)
TABLE = (13, 9, 14, 26, 26, 40, 33, 7, 14, 14, 17, 25, 9, 20, 9, 16, 28, 17, 25, 26, 28, 25, 26, 25, 27, 26, 12, 10, 22,
         26, 21, 22, 35, 33, 28, 31, 31, 26, 25, 30, 30, 10, 22, 28, 26, 35, 29, 33, 29, 34, 30, 27, 30, 30, 32, 39, 32,
         31, 28, 13, 18, 13, 24, 23, 14, 24, 23, 23, 25, 23, 17, 24, 24, 10, 16, 22, 10, 34, 24, 25, 25, 25, 16, 20, 17,
         22, 24, 36, 25, 24, 21, 13, 6, 13, 25)
SPACE = 8
WIDE = 26
SCALE = 0.67


def _round(x):
    return math.floor(x + 0.5)


ASCII = tuple(_round(e * SCALE) for e in TABLE)


def advance(ch):
    """the advance of one character in layout units"""
    if ch == ' ' or ch == ' ':
        return SPACE
    o = ord(ch)
    if 0x20 < o < 0x7f:
        return ASCII[o - 0x20]
    if 0xc0 <= o <= 0x17f:                       # accented Latin: the base letter (approximation, see module doc)
        base = unicodedata.normalize('NFD', ch)[0]
        if 0x20 < ord(base) < 0x7f:
            return ASCII[ord(base) - 0x20]
    return WIDE


def width(text):
    """the drawn width of a line in layout units (sum of advances, no kerning)"""
    return sum(advance(c) for c in text)


def load_limits(path=None):
    """{'EN': int, ...} (the vanilla maximum per language slot) plus the provenance record"""
    return json.loads(Path(path or LIMITS).read_text(encoding='utf-8'))


def limit(lang, limits=None):
    return (limits or load_limits())['limits'][lang]
