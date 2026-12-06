"""DRPGTEXT1: one text per language slot on the Disgaea RPG Core / Sample packs (importer option ``drpg_text``).

Disgaea 5's char row holds a name and a title per language (JP, EN, FR, CHN, KOR) and ``charhelp.dat`` three description
lines per language (92-byte slots).  Until now every slot of every pack held the same text (name: English; title: Japanese
in JP/CHN/KOR and English in EN/FR; description: one filler).  With ``drpg_text='source'`` each slot gets this rule:

========  ===========================================  ==========================================  ====================
slot      name                                         title                                       description
========  ===========================================  ==========================================  ====================
JP        ``masters/character`` name (source)          ``masters/characterclassname`` (source)     ``masters/characterintroduction``
                                                                                                   (source), fitted to 3 lines
EN        the roster's English name (provisional)      ``drpg-titles.json`` (community: 9 wiki      provisional translation
                                                       pages, else provisional)                    (``drpg-descriptions.json``)
FR CHN    the EN text (fallback: the source holds no   the EN text (fallback)                      the EN text (fallback)
KOR       FR / CHN / KOR text)
========  ===========================================  ==========================================  ====================

Every name slot also carries the playtest tag ``<name> (DRPG)`` (Sean, 2026-11-24: "Tagging the game they are from is for
my benifit when playtesting. Once ready for production we will likey remove the (Gamehere)"), behind the one option
``drpg_name_tag`` (default ``DRPG``; empty = no tag).  A name that already ends in the tag is not tagged twice.

A character whose source holds no profile text (or whose profile row names somebody else) gets one honest short line
(the title and "From Disgaea RPG.") and is labelled a gap.  Every slot is labelled in ``mod.json``
``source_import.text_labels``.  Slot sizes: char name 52 bytes, title 68, charhelp line 92, each with its NUL
(``database.encode_str``), so 51 / 67 / 91 usable bytes.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path

HERE = Path(__file__).parent
OPTION = 'drpg_text'
SOURCE = 'source'
TAG_OPTION = 'drpg_name_tag'
FIT_OPTION = 'drpg_text_fit'                         # DRPGTEXTFIT1: description lines fitted by drawn width, not by bytes
FIT_WIDTH = 'width'
DEFAULT_TAG = 'DRPG'
LANGS = ('JP', 'EN', 'FR', 'CHN', 'KOR')
FALLBACK_LANGS = ('FR', 'CHN', 'KOR')
NAME_MAX, TITLE_MAX, LINE_MAX = 51, 67, 91          # usable UTF-8 bytes (slot size - 1 for the NUL)
INTRO = 'masters/characterintroduction.json'
TABLE = HERE / 'drpg-descriptions.json'
GROUP_LABEL = 'Disgaea RPG'                          # drpg_titles.PLACEHOLDER: the title of a character with no source title
ORIGIN_EN = 'From Disgaea RPG.'
ORIGIN_JP = '\u30c7\u30a3\u30b9\u30ac\u30a4\u30a2RPG\u3088\u308a'      # "from Disgaea RPG" (authored here; spelled by code point: no Japanese literals in DRPG kit code)
FILLER = ('A visitor from Disgaea RPG.', 'D5 donor stats, skills adapted from RPG', 'mapping. DRPG specials remain...')

LABELS = {
    'name_JP': 'source: masters/character name (the Japanese name)',
    'name_EN': 'provisional: the roster\'s English name (drpg-roster; no citation recorded for it)',
    'name_other': 'fallback: no FR / CHN / KOR name exists in the source or in any translation; the EN name',
    'title_JP': 'source: masters/characterclassname (the Japanese class title)',
    'title_EN_community': 'community: Disgaea RPG Wiki page cited in drpg-titles.json en_source',
    'title_EN_provisional': 'provisional: literal translation of the Japanese title (drpg-titles.json)',
    'title_other': 'fallback: no FR / CHN / KOR title exists; the EN title',
    'desc_JP': 'source: masters/characterintroduction (character profile text), fitted to 3 lines of 91 bytes at clause breaks',
    'desc_EN': 'provisional: literal translation of the fitted Japanese lines (drpg-descriptions.json)',
    'desc_other': 'fallback: no FR / CHN / KOR description exists; the EN lines',
    'desc_gap': 'gap: the source holds no profile text for this character; one short line (title + origin) instead',
    'desc_JP_fit': 'source: masters/characterintroduction (character profile text), fitted to 3 lines no wider than the vanilla maximum '
                   'drawn width of the JP slot, at clause breaks; a sentence ending on a connective is not a cut point',
    'desc_EN_fit': 'provisional: translation of the Japanese text (drpg-descriptions.json), cut to the sentences the Japanese keeps and '
                   'fitted to 3 lines no wider than the vanilla maximum drawn width of the EN slot',
    'desc_other_fit': 'fallback: the EN text, fitted to 3 lines no wider than the vanilla maximum drawn width of that slot',
    'fit': 'rule: description lines fitted by drawn width (DRPGTEXTFIT1, option drpg_text_fit=width); English %s',
    'tag': 'rule: playtest tag " (%s)" after every name slot (Sean 2026-11-24); one option, drpg_name_tag',
}


def enabled(options):
    return (options or {}).get(OPTION) == SOURCE


def fit_enabled(options):
    """DRPGTEXTFIT1: ``drpg_text_fit='width'`` (default off: every old output unchanged)"""
    return (options or {}).get(FIT_OPTION) == FIT_WIDTH


def _wiki_of(options):
    """DRPGWIKIEN1: the community wiki text of a build (option ``drpg_wiki_en='on'``), else None"""
    from . import _drpg_wikien
    return _drpg_wikien.of(options)


def tag_of(options):
    """the name tag of a build (``drpg_name_tag``: default DRPG, '' or None-from-the-CLI-flag means none)"""
    t = (options or {}).get(TAG_OPTION)
    return DEFAULT_TAG if t is None else str(t)


def nbytes(text):
    return len(text.encode('utf-8'))


# ------------------------------------------------------------------------------------------------ tag
def strip_tag(name, tag):
    if tag and name.endswith(f' ({tag})'):
        return name[:-len(tag) - 3]
    return name


def tagged(name, tag):
    """``name (TAG)``, never twice"""
    name = strip_tag(name, tag)
    return f'{name} ({tag})' if tag else name


# ------------------------------------------------------------------------------------------------ source rows
def intro_rows(data):
    """[row] of the verified ``masters/characterintroduction.json`` ([] when the prepared folder predates it)"""
    return json.loads(data.read(INTRO)) if data.have(INTRO) else []


def _norm(s):
    return unicodedata.normalize('NFKC', s).replace('XENO', '').strip()


def related(a, b):
    """the profile row's name belongs to the character: one NFKC-normalised name contains the other"""
    a, b = _norm(a), _norm(b)
    return bool(a) and bool(b) and (a in b or b in a)


def pick_intro(base_id, master_name, rows):
    """(row, alternatives, why): the profile row of a character.  The table's ``img_id`` is the character id; a character
    has one row per card (up to 4).  The lowest-id row whose name is related to the character's is used.  A row whose name
    is another character's (id 20096 -> a different name) is refused."""
    mine = sorted((r for r in rows if int(r['img_id']) == int(base_id)), key=lambda r: int(r['id']))
    if not mine:
        return None, 0, 'no characterintroduction row with img_id = character id'
    ok = [r for r in mine if related(r['name'], master_name)
          and len(set(re.sub(r'\s+', '', r['description']))) > 2]      # placeholder rows (one repeated kana) are not a profile
    if not ok:
        if all(related(r['name'], master_name) for r in mine):
            return None, 0, 'the profile row holds placeholder text only'
        return None, 0, 'the row(s) with this img_id name another character (%s)' % ', '.join(sorted({r['name'] for r in mine}))
    return ok[0], len(ok) - 1, ''


# ------------------------------------------------------------------------------------------------ fitting
# Characters of the profile text that no D5 Japanese text column uses (measured over the 54 tables of the install: 6,778
# characters), so the D5 fonts may not draw them: replaced by the nearest character that is used.
SUBST = {'《': '『', '》': '』', '★': '☆', '♥': '☆', '㎝': 'cm'}
JP_RE = re.compile(r'[\u3040-\u30ff\u4e00-\u9fff]')      # any kana / kanji
_PIECE = re.compile(r'[^。！？!?、]*[。！？!?、]|[^。！？!?、]+')
_END = '。！？!?」』'


# Connectives a Japanese sentence can end on while the sentence it leads into is left out: "... node!" (the particle meaning "because") is "because ...!", the next
# sentence says what follows.  A cut after such a sentence leaves a lead-in with no consequence (Majolene: "she looks like a
# cute magical girl, but she is a witch!" and then nothing).  DRPGTEXTFIT1: such a sentence is not a clean place to cut.
DANGLING = ('\u306e\u3067', '\u306e\u306b', '\u304b\u3089', '\u3051\u3069', '\u3051\u308c\u3069', '\u3051\u308c\u3069\u3082', '\u3082\u306e\u306e', '\u306a\u304c\u3089', '\u305f\u3081\u306b', '\u305f\u3081')      # node noni kara kedo keredo keredomo monono nagara tameni tame (by code point: no Japanese literals in DRPG kit code)


def _split_long(piece, size=LINE_MAX, measure=nbytes):
    out = []
    cur = ''
    for ch in piece:
        if measure(cur + ch) > size:
            out.append(cur)
            cur = ''
        cur += ch
    if cur:
        out.append(cur)
    return out


def is_dangling(sentence):
    """the sentence (with its end mark) ends on a connective: its consequence is the next sentence"""
    return sentence.rstrip(_END).endswith(DANGLING)


def _clean_end(kept, dangling):
    """index of the last character of ``kept`` that ends a sentence (a sentence that is not dangling when ``dangling``), or -1"""
    best, start = -1, 0
    for i, ch in enumerate(kept):
        if ch in _END:
            if not (dangling and is_dangling(kept[start:i + 1])):
                best = i
            start = i + 1
    return best


def fit_jp(text, lines=3, size=LINE_MAX, measure=nbytes, dangling=False):
    """(lines, cut): the profile text as at most ``lines`` lines of ``size`` (bytes by default; DRPGTEXTFIT1: drawn width with
    ``measure=_drpg_textwidth.width``).  The source's own line breaks are for a narrower window and are dropped; the text is packed
    clause by clause (after 。！？、) and, when it does not all fit, cut after the last sentence end that does (``…`` instead when
    even the first sentence overflows).  With ``dangling`` a sentence that ends on a connective is not a place to cut (see
    DANGLING).  ``cut`` is the number of source characters left out."""
    flat = re.sub(r'\s+', '', text.replace('\n', '')).translate(str.maketrans(SUBST))
    pieces = []
    for p in _PIECE.findall(flat):
        pieces += _split_long(p, size, measure) if measure(p) > size else [p]
    out, cur, dropped = [], '', False
    for p in pieces:
        if measure(cur + p) <= size:
            cur += p
        elif len(out) == lines - 1:
            dropped = True
            break
        else:
            out.append(cur)
            cur = p
    if cur:
        out.append(cur)
    kept = ''.join(out)
    if not dropped:
        return out, 0
    cut_at = _clean_end(kept, dangling)
    if cut_at != len(kept) - 1:
        # A: back to the last sentence end; B: all whole clauses, ending in an ellipsis.  B only when it shows more than half
        # a line more than A (a 2-line text beats a 3-line one that stops mid-sentence only when A is nearly empty).
        a_txt = kept[:cut_at + 1] if cut_at >= 0 else ''
        b_txt = kept.rstrip('、')
        while b_txt and len(_wrap(b_txt + '…', lines, size, strict=False, measure=measure)) > lines:
            b_txt = b_txt[:-1].rstrip('、')
        b_txt += '…'
        kept = b_txt if (not a_txt or measure(b_txt) - measure(a_txt) > size // 2) else a_txt
    return _wrap(kept, lines, size, measure=measure), len(flat) - len(kept.rstrip('…'))


def _wrap(text, lines, size, strict=True, measure=nbytes):
    out, cur = [], ''
    for p in [q for p in _PIECE.findall(text) for q in (_split_long(p, size, measure) if measure(p) > size else [p])]:
        if measure(cur + p) <= size:
            cur += p
        else:
            out.append(cur)
            cur = p
    if cur:
        out.append(cur)
    assert not strict or len(out) <= lines, (text, out)
    return out


# ------------------------------------------------------------------------------------------------ fitting by drawn width (DRPGTEXTFIT1)
_SENT_JP = re.compile(r'[^。！？!?]*[。！？!?]')
_SENT_EN = re.compile(r'\S.*?(?:[.!?]+["\')\]\u201d\u2019]*(?=\s+[A-Z"\'(\[\u201c\u2018]|\s*$)|$)')   # an end mark followed by a capital (not "... apparently")


def jp_sentences(text):
    """(whole sentences, rest): ``rest`` is the unfinished tail (a clause cut with an ellipsis), '' when none"""
    done = _SENT_JP.findall(text)
    return done, text[len(''.join(done)):]


def en_sentences(text):
    return [m.group(0).strip() for m in _SENT_EN.finditer(text) if m.group(0).strip()]


# words an English cut must not end on ("... who died in the..." reads as cut off); a cut backs up past them
WEAK = frozenset('the a an of to and but or who whom whose that which in on at for with by as is was are were his her their its from '
                 'she he they it because since while when if so than then into onto over under about after before'.split())


def _weak_end(words):
    return bool(words) and re.sub(r"[^\w']", '', words[-1]).lower() in WEAK


def join_en(lines):
    """the translation's lines as one text: a line that ends on a hyphen is joined to the next without a space"""
    out = ''
    for line in lines:
        line = line.strip()
        out += (line if not out or out.endswith('-') else ' ' + line)
    return re.sub(r'\s+', ' ', out).strip()


def wrap_en(text, limit, measure=None):
    """greedy word wrap of ``text`` into lines no wider than ``limit`` (a single word wider than the limit gets its own line)"""
    from ._drpg_textwidth import width
    measure = measure or width
    lines, cur = [], ''
    for word in text.split():
        trial = f'{cur} {word}' if cur else word
        if cur and measure(trial) > limit:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def fit_en(text, limit, lines=3):
    """(lines, cut): English ``text`` as at most ``lines`` lines no wider than ``limit`` (drawn width).  Same rule as ``fit_jp``:
    when it does not fit, cut after the last whole sentence that does; or, when that leaves less than half a line less than a cut
    at a clause (comma, semicolon, colon) it takes the clause cut plus an ellipsis; with no clause, at a word.  ``cut`` is the number of
    characters left out."""
    from ._drpg_textwidth import width
    text = ' '.join(text.split())
    got = wrap_en(text, limit)
    if len(got) <= lines:
        return got, 0
    sents = en_sentences(text)
    a_txt = ''
    for n in range(len(sents), 0, -1):
        cand = ' '.join(sents[:n])
        if len(wrap_en(cand, limit)) <= lines:
            a_txt = cand
            break
    words = text.split()
    b_txt = ''
    for n in range(len(words), 0, -1):
        cand = ' '.join(words[:n])
        if cand[-1] in ',;:' and not _weak_end(cand.rstrip(',;:').split()) and len(wrap_en(cand + '…', limit)) <= lines:
            b_txt = cand.rstrip(',;:')
            break
    if not b_txt:                                  # no clause boundary fits: cut at a word
        for n in range(len(words), 0, -1):
            cand = ' '.join(words[:n])
            if not _weak_end(cand.split()) and len(wrap_en(cand + '…', limit)) <= lines:
                b_txt = cand.rstrip(',;:')
                break
    b_txt = (b_txt + '…') if b_txt else ''
    kept = b_txt if (not a_txt or width(b_txt) - width(a_txt) > limit // 2) else a_txt
    return wrap_en(kept, limit), len(text) - len(kept.rstrip('…'))


def fit_description(source_text, en_lines, limits):
    """DRPGTEXTFIT1: ``(jp_lines, {lang: en_lines}, info)`` fitted by drawn width.  ``limits`` = {'JP': n, 'EN': n, ...} (per language
    slot, ``_drpg_textwidth.load_limits()['limits']``).  The English is the provisional translation of the OLD byte-fitted Japanese
    lines (``en_lines``, one text wrapped at will); it is cut to the Japanese sentences that remain when the sentence counts
    agree (``aligned``), otherwise it is fitted on its own and the pack says so.  FR, CHN and KOR carry the English text, each fitted
    to its own slot's limit."""
    from ._drpg_textwidth import width
    jp_lines, cut = fit_jp(source_text, size=limits['JP'], measure=width, dangling=True)
    old_lines, _ = fit_jp(source_text)
    old_done, old_rest = jp_sentences(''.join(old_lines))
    new_done, new_rest = jp_sentences(''.join(jp_lines))
    en_text = join_en(en_lines)
    en_sents = en_sentences(en_text)
    aligned = len(old_done) + (1 if old_rest else 0) == len(en_sents)
    if aligned:
        take = len(new_done) + (1 if new_rest else 0)
        en_text = ' '.join(en_sents[:take])
    en_out = {}
    cuts = {}
    for lang in ('EN',) + FALLBACK_LANGS:
        en_out[lang], cuts[lang] = fit_en(en_text, limits[lang])
    info = dict(aligned=aligned, jp_sentences=len(new_done), jp_partial=bool(new_rest), en_sentences_kept=len(en_sentences(en_text)),
                en_sentences_translated=len(en_sents), jp_cut=cut, en_cut_chars=cuts['EN'],
                en_ends_clean=en_out['EN'][-1].rstrip().endswith(('.', '!', '?', '…')))
    return jp_lines, en_out, info


def jp_key(lines):
    """the key an English translation is stored under: SHA-256 of the fitted Japanese lines (a source change voids it)"""
    return hashlib.sha256('\n'.join(lines).encode('utf-8')).hexdigest()


# ------------------------------------------------------------------------------------------------ English text
def load_descriptions(path=None):
    return json.loads(Path(path or TABLE).read_text(encoding='utf-8'))


def pad3(lines):
    lines = list(lines)[:3]
    return lines + [''] * (3 - len(lines))


def plan(base_id, master_row, intro, title_rec, row_en_name, tag, descriptions=None, fit=False, wiki=None):
    """Everything one pack's text slots hold: ``{'name': {lang: str}, 'title': {...}, 'desc': {lang: [3 lines]}, 'labels': {...},
    'desc_kind': 'source'|'gap', 'cut': int}``.  ``intro`` is the pick_intro row or None; ``title_rec`` the drpg-titles record
    (None = no source title: the group label stays); ``row_en_name`` the English name the pack carries now (tag stripped).
    ``fit`` (DRPGTEXTFIT1): fit the description lines by drawn width instead of bytes (``fit_description``).
    ``wiki`` (DRPGWIKIEN1): a ``_drpg_wikien.Wiki``; its community titles and descriptions replace the provisional English (needs ``fit``)."""
    descriptions = descriptions or load_descriptions()
    en_name = strip_tag(row_en_name, tag)
    jp_name = master_row['name']
    name = {'JP': tagged(jp_name, tag)}
    for lang in ('EN',) + FALLBACK_LANGS:
        name[lang] = tagged(en_name, tag)
    if title_rec is None:
        title = {lang: GROUP_LABEL for lang in LANGS}
        title_kind = 'group'
    else:
        title = {'JP': title_rec['jp']}
        for lang in ('EN',) + FALLBACK_LANGS:
            title[lang] = title_rec['en']
        title_kind = 'community' if str(title_rec.get('en_source', '')).startswith('community') else 'provisional'
    cut = 0
    subst = ''
    fit_info = None
    if intro is not None:
        jp_lines, cut = fit_jp(intro['description'])
        subst = ''.join(c for c in SUBST if c in intro['description'])
        rec = descriptions['descriptions'].get(str(int(base_id)))
        if rec is None or rec['jp_sha256'] != jp_key(jp_lines):
            raise KeyError(f'no English description for base id {base_id} that matches the fitted Japanese lines '
                           f'(jp_sha256 {jp_key(jp_lines)}); run tools/drpg_text_lines.py and add the translation')
        en_lines = rec['lines']
        kind = 'source'
        if fit:
            from ._drpg_textwidth import load_limits
            jp_lines, en_fit, fit_info = fit_description(intro['description'], rec['lines'], load_limits()['limits'])
            cut = fit_info['jp_cut']
    else:
        t_jp = title['JP'] if title_kind != 'group' else None
        t_en = title['EN'] if title_kind != 'group' else None
        jp_lines = [x for x in (t_jp, ORIGIN_JP) if x] if t_jp else [ORIGIN_JP]
        en_lines = [x for x in (t_en, ORIGIN_EN) if x] if t_en else [ORIGIN_EN]
        kind = 'gap'
    desc = {'JP': pad3(jp_lines), 'EN': pad3(en_lines)}
    for lang in FALLBACK_LANGS:
        desc[lang] = desc['EN']
    if fit_info:
        for lang in ('EN',) + FALLBACK_LANGS:
            desc[lang] = pad3(en_fit[lang])
    labels = {'name_JP': LABELS['name_JP'], 'name_EN': LABELS['name_EN'], 'name_FR_CHN_KOR': LABELS['name_other'],
              'title_JP': LABELS['title_JP'] if title_kind != 'group' else 'group label: the source holds no class title for this character',
              'title_EN': LABELS['title_EN_' + title_kind] if title_kind != 'group' else 'group label (no source title)',
              'title_FR_CHN_KOR': LABELS['title_other'] if title_kind != 'group' else 'group label (no source title)',
              'desc_JP': LABELS['desc_JP'] if kind == 'source' else LABELS['desc_gap'],
              'desc_EN': LABELS['desc_EN'] if kind == 'source' else LABELS['desc_gap'],
              'desc_FR_CHN_KOR': LABELS['desc_other'] if kind == 'source' else LABELS['desc_gap']}
    if fit_info:
        labels['desc_JP'] = LABELS['desc_JP_fit']
        labels['desc_EN'] = LABELS['desc_EN_fit']
        labels['desc_FR_CHN_KOR'] = LABELS['desc_other_fit']
        labels['desc_fit'] = LABELS['fit'] % ('aligned to the Japanese sentences kept' if fit_info['aligned'] else
                                              'NOT aligned: the sentence counts differ, so the English was fitted on its own')
    if subst:
        labels['desc_glyph_substitution'] = 'source text has characters no D5 Japanese text uses (%s); replaced by %s' % (
            ' '.join(subst), ' '.join(SUBST[c] for c in subst))
    if tag:
        labels['name_tag'] = LABELS['tag'] % tag
    out = dict(name=name, title=title, desc=desc, labels=labels, desc_kind=kind, title_kind=title_kind, cut=cut,
               intro_id=intro['id'] if intro else None, fit=fit_info)
    if wiki is not None:
        if not fit:
            raise ValueError('drpg_wiki_en needs drpg_text_fit=width (the wiki text is fitted by drawn width)')
        from . import _drpg_wikien
        from ._drpg_textwidth import load_limits
        _drpg_wikien.overlay(out, base_id, wiki, load_limits()['limits'], fit_en)
    return out


# ------------------------------------------------------------------------------------------------ writing
def _paths(mod_dir):
    mod_dir = Path(mod_dir)
    return mod_dir / 'patches/db/char.dat.json', mod_dir / 'patches/db/charhelp.dat.json', mod_dir / 'mod.json'


def _load(path):
    """(document, writer): the writer puts a changed document back in the file's own layout (indent, final newline)"""
    text = Path(path).read_text(encoding='utf-8')
    doc = json.loads(text)
    style = next(((i, nl) for i in (1, 2) for nl in ('', '\n')
                  if json.dumps(doc, indent=i, ensure_ascii=False) + nl == text), (1, '\n'))

    def write(new):
        Path(path).write_text(json.dumps(new, indent=style[0], ensure_ascii=False) + style[1], encoding='utf-8')
    return doc, write


def apply(mod_dir, base_id, master, intro_table, options, title_doc=None, descriptions=None, notes=None):
    """Write the planned text into the pack's char rows, its charhelp row and the labels into mod.json.  Idempotent.
    Returns the plan (None for a character with no master row)."""
    from . import drpg_titles
    tag = tag_of(options)
    row = master.get(int(base_id))
    char_p, help_p, mod_p = _paths(mod_dir)
    if row is None or not char_p.is_file():
        if notes is not None:
            notes.append(f'Text by language: unchanged (no RPG master row {base_id})')
        return None
    chars, write_chars = _load(char_p)
    en_now = chars['added'][0]['name_EN']
    pick, _alts, _why = pick_intro(base_id, row['name'], intro_table)
    p = plan(base_id, row, pick, drpg_titles.title_of(base_id, title_doc), en_now, tag, descriptions, fit=fit_enabled(options),
             wiki=_wiki_of(options))
    for r in chars['added']:
        for lang in LANGS:
            r[f'name_{lang}'] = p['name'][lang]
            r[f'title_{lang}'] = p['title'][lang]
    write_chars(chars)
    helps, write_helps = _load(help_p)
    for r in helps['added']:
        for lang in LANGS:
            for i in range(3):
                r[f'line{i + 1}_{lang}'] = p['desc'][lang][i]
    write_helps(helps)
    meta, write_meta = _load(mod_p)
    si = meta.setdefault('source_import', {})
    labels = dict(p['labels'])
    if pick is not None:
        labels['desc_source_row'] = f"masters/characterintroduction id {pick['id']} (img_id {int(base_id)}); " \
                                    f"{_alts} other card row(s) not used; {p['cut']} source characters not shown"
    si['text_labels'] = labels
    si['adaptations'] = [a for a in si.get('adaptations', []) if not a.startswith('text_')] + \
        [f'text_{k}: {v}' for k, v in labels.items()]
    write_meta(meta)
    if notes is not None:
        notes.append(f"Text by language (DRPGTEXT1): description {p['desc_kind']}, title {p['title_kind']}, tag {tag or 'none'}")
    return p


def check(mod_dir, base_id, master, intro_table, options, title_doc=None, descriptions=None, charset=None, widths=False):
    """[problem]: every slot of the pack against the rule (empty = the pack carries exactly what ``apply`` writes).  ``widths`` (always
    on with the fit option): also every description line against its language slot's drawn-width limit (DRPGTEXTFIT1)."""
    from . import drpg_titles
    tag = tag_of(options)
    row = master.get(int(base_id))
    char_p, help_p, _ = _paths(mod_dir)
    if row is None:
        return []
    chars = json.loads(char_p.read_text(encoding='utf-8'))['added']
    helps = json.loads(help_p.read_text(encoding='utf-8'))['added']
    pick, _a, _w = pick_intro(base_id, row['name'], intro_table)
    fit = fit_enabled(options)
    p = plan(base_id, row, pick, drpg_titles.title_of(base_id, title_doc), strip_tag(chars[0]['name_EN'], tag), tag, descriptions, fit=fit,
             wiki=_wiki_of(options))
    bad = []
    limits = None
    if fit or widths:
        from ._drpg_textwidth import load_limits, width
        limits = load_limits()['limits']

    def slot(table, rid, field, got, want, limit):
        if nbytes(got) > limit:
            bad.append(f'{table} {rid}.{field}: {nbytes(got)} bytes > {limit}')
        if got != want:
            bad.append(f'{table} {rid}.{field}: {got!r} != rule {want!r}')
        if charset is not None and field.endswith('_JP'):
            miss = sorted({c for c in got if ord(c) > 127 and c not in charset})
            if miss:
                bad.append(f'{table} {rid}.{field}: glyphs not in the D5 Japanese text columns: {"".join(miss)}')
    for r in chars:
        for lang in LANGS:
            slot('char.dat', r['id'], f'name_{lang}', r[f'name_{lang}'], p['name'][lang], NAME_MAX)
            slot('char.dat', r['id'], f'title_{lang}', r[f'title_{lang}'], p['title'][lang], TITLE_MAX)
    if row['name'] and not JP_RE.search(chars[0]['name_JP']):
        bad.append('char.dat name_JP has no Japanese characters while the source name does')
    if p['title_kind'] != 'group' and not JP_RE.search(chars[0]['title_JP']):
        bad.append('char.dat title_JP has no Japanese characters while the source title does')
    for r in helps:
        lines = [r[f'line{i}_JP'] for i in (1, 2, 3)]
        if tuple(lines) == FILLER or tuple(r[f'line{i}_EN'] for i in (1, 2, 3)) == FILLER:
            bad.append(f'charhelp {r["id"]}: the old filler description')
        if pick is not None and not JP_RE.search(''.join(lines)):
            bad.append(f'charhelp {r["id"]}: JP lines have no Japanese characters while the source has a profile')
        for lang in LANGS:
            for i in range(3):
                slot('charhelp', r['id'], f'line{i + 1}_{lang}', r[f'line{i + 1}_{lang}'], p['desc'][lang][i], LINE_MAX)
                if limits is not None and width(r[f'line{i + 1}_{lang}']) > limits[lang]:
                    bad.append(f'charhelp {r["id"]}.line{i + 1}_{lang}: drawn width {width(r[f"line{i + 1}_{lang}"])} > limit {limits[lang]}')
    return bad


# ------------------------------------------------------------------------------------------------ tools
def load_inputs(prepared):
    """(master rows, profile rows, title document) of a prepared source folder, for the staging and audit tools (the title
    table's Japanese titles resolve against the verified masters alone; no Disgaea 5 install is read)."""
    from . import _drpg_fields, _drpg_roster, _drpg_source, _drpg_text, drpg_titles
    data = _drpg_source.data(prepared)
    _drpg_text.use(_drpg_roster.TextPool.from_sources(data))
    return _drpg_fields.master_rows(data), intro_rows(data), drpg_titles.load()


def base_id_of(mod_dir):
    return int(json.loads((Path(mod_dir) / 'mod.json').read_text(encoding='utf-8'))['source_import']['source']['row']['base_id'])


def slot_kinds(p):
    """{(table, lang): kind} of a plan: source | community | provisional | fallback | group | gap"""
    out = {('name', 'JP'): 'source', ('name', 'EN'): 'provisional'}
    out[('title', 'JP')] = 'group' if p['title_kind'] == 'group' else 'source'
    out[('title', 'EN')] = p['title_kind']
    gap = p['desc_kind'] == 'gap'
    out[('desc', 'JP')] = 'gap' if gap else 'source'
    out[('desc', 'EN')] = p.get('desc_en_kind') or ('gap' if gap else 'provisional')
    for lang in FALLBACK_LANGS:
        out[('name', lang)] = 'fallback'
        out[('title', lang)] = 'group' if p['title_kind'] == 'group' else 'fallback'
        out[('desc', lang)] = 'fallback' if p.get('desc_en_kind') == 'community' else ('gap' if gap else 'fallback')
    return out
