"""D1CTEXT1: a Disgaea 1 Complete character's own description as the pack's ``charhelp`` lines.

The source holds one description per character row (``_d1c_source.description``): English text (Shift-JIS, folded to ASCII
by NFKC) and, when SUBDATA_FR.DAT is beside the source, French.  There is no Japanese, Chinese or Korean description in
either file, so those three slots carry the English text, the same rule the pack's names follow (``slot-holds-english``).
Five records in the English file are untranslated Japanese (the "shadow" characters, ids 3060, 3130-3160); they are carried
as written, in every slot except French, which has a real translation.

Fitting is by drawn width, per language slot (``_drpg_textwidth``: the limit is the widest vanilla Disgaea 5 charhelp line
of that slot, Sean's "keep vanilla limit").  English and French text is wrapped by words, Japanese by clauses
(``_drpg_langtext``).  A text that does not fit in three lines is cut at a sentence or clause with an ellipsis; the cut is
recorded in the receipt (accepted difference type ``width-cut``).  No D1C description is that long today (the longest takes
two lines), so the cut is a guard, not a measured case.

A character whose row has no description (24 of the 38 in scope) gets no such packet key: its charhelp keeps the importer's
own provenance lines, labelled by the receipt.
"""
from __future__ import annotations

from . import _d1c_source as src

LANGS = ('JP', 'EN', 'FR', 'CHN', 'KOR')
SOURCE_LANG = {'JP': 'EN', 'EN': 'EN', 'FR': 'FR', 'CHN': 'EN', 'KOR': 'EN'}   # which source text each slot carries
LINE_BYTES = 91                                                                   # charhelp line: 92-byte slot, NUL
LINES = 3


def is_cjk(text):
    return any(ord(c) >= 0x2E80 for c in text)


def fit(text, limit):
    """(lines, cut) for one slot: at most three lines, none wider than ``limit`` (drawn width) or 91 bytes."""
    from ._drpg_langtext import fit_en, fit_jp
    from ._drpg_textwidth import width
    if is_cjk(text):
        lines, cut = fit_jp(text, lines=LINES, size=limit, measure=width, dangling=True)
    else:
        lines, cut = fit_en(text, limit, lines=LINES)
    lines = list(lines)
    for line in lines:
        if width(line) > limit or len(line.encode('utf-8')) > LINE_BYTES:
            raise ValueError(f'D1C description line does not fit its slot ({limit}): {line!r}')
    return lines + [''] * (LINES - len(lines)), cut


def slots(character_id, limits=None):
    """The description of one character row as ``dict(id, lines={slot: [3 lines]}, cut={slot: n}, source={slot: lang},
    french=bool)``; None when the source row has no description."""
    from ..nativeimports import ascii_latin
    from ._drpg_textwidth import load_limits
    found = src.description(character_id)
    if found is None:
        return None
    # the importer's one fold of source punctuation (Shift-JIS decodes "－" as U+2212; "Astro-One", "- ever!")
    found = {k: (ascii_latin(v) if isinstance(v, str) else v) for k, v in found.items()}
    limits = (limits or load_limits())['limits']
    lines, cuts, used = {}, {}, {}
    for slot in LANGS:
        lang = SOURCE_LANG[slot]
        text = found.get(lang)
        if not text:                     # FR file absent: the English text, said in the receipt
            lang, text = 'EN', found['EN']
        lines[slot], cuts[slot] = fit(text, limits[slot])
        used[slot] = lang
    return dict(id=found['id'], lines=lines, cut=cuts, source=used, french=found.get('FR') is not None)


def help_lines(by_slot):
    """The EN slot's non-empty lines: the packet's ``help_lines`` (what the receipt records as the source text)."""
    return [t for t in by_slot['EN'] if t.strip()]
