"""DRPGWIKIEN1: community English titles and descriptions for the Disgaea RPG packs (importer option ``drpg_wiki_en``).

Sean, 2026-11-27: only the Japanese Disgaea RPG game is a source; the English titles and descriptions come from the
community wiki and say so.  The Disgaea RPG Wiki (https://disgaea-rpg.fandom.com) has a ``JP/Character/<id>`` page per
Japanese character: the class title of each star rarity and an introduction paragraph.  Both come from two translation
tables, ``Template:Enum/JP/Titles`` (key id * 10 + rarity) and ``Template:Enum/JP/Bios`` (key id), written by community
translators (their names are on the template pages).  The tables cover 117 of the 146 packs.

Storage (the kit keeps game text out of git):

* ``drpg-wiki-en.json`` (tracked): per character the page, revision, section, match class and the SHA-256 of the
  description text; short class titles as ``@authored`` (the ``drpg-titles.json`` precedent); the characters the wiki does
  not cover, each with where it was looked.  No description text.
* the description texts live in one local file (``Local/DRPG wiki English/descriptions.json`` in the D5 workspace),
  found through the environment variable ``D5_DRPG_WIKI_TEXT`` or :func:`use_texts`.  Every text is checked against its hash;
  a build that asks for the option without the file is refused, never silently provisional.

The plan of ``_drpg_langtext`` is overlaid: EN, FR, CHN and KOR title and description lines (FR / CHN / KOR keep the fallback
rule: the English text) and their labels.  A pack the wiki does not cover keeps the provisional text and its label says
``not found yet``; the Japanese slots are never touched.  The description is fitted by drawn width like the provisional one.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

HERE = Path(__file__).parent
OPTION = 'drpg_wiki_en'
ON = 'on'
ENV = 'D5_DRPG_WIKI_TEXT'
TABLE = HERE / 'drpg-wiki-en.json'
_STATE = {'path': None}
_CACHE = {}


def enabled(options):
    return (options or {}).get(OPTION) == ON


def use_texts(path):
    """set the local description file for this process (tests, tools); ``None`` falls back to the environment variable"""
    _STATE['path'] = None if path is None else str(path)
    _CACHE.clear()


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


class Wiki:
    def __init__(self, doc, texts):
        self.doc, self.texts = doc, texts

    def title(self, base_id):
        rec = self.doc['titles'].get(str(int(base_id)))
        return None if rec is None else rec['en']['@authored']

    def description(self, base_id):
        """(text, record) or (None, None)"""
        rec = self.doc['descriptions'].get(str(int(base_id)))
        if rec is None:
            return None, None
        return self.texts[str(int(base_id))], rec

    def not_found(self, base_id):
        return self.doc['not_found'].get(str(int(base_id)))


def load(texts_path=None, table=None, need_texts=True):
    """the table with its description texts verified against their hashes.  ``need_texts``: refuse when the local file is
    missing or a text is missing / does not match (a build must not fall back to provisional text by accident)."""
    path = texts_path or _STATE['path'] or os.environ.get(ENV)
    key = (str(path), str(table or TABLE))
    if key in _CACHE:
        return _CACHE[key]
    doc = json.loads(Path(table or TABLE).read_text(encoding='utf-8'))
    texts = {}
    if path and Path(path).is_file():
        texts = json.loads(Path(path).read_text(encoding='utf-8'))['texts']
    if need_texts:
        if not texts:
            raise FileNotFoundError(f'{OPTION}: the local description file is missing (set {ENV} or call use_texts); it is game text and '
                                    f'is not kept in git')
        for base, rec in doc['descriptions'].items():
            if base not in texts:
                raise KeyError(f'{OPTION}: no local text for base id {base}')
            if sha(texts[base]) != rec['sha256']:
                raise ValueError(f'{OPTION}: the local text for base id {base} does not match its recorded SHA-256')
    wiki = Wiki(doc, texts)
    _CACHE[key] = wiki
    return wiki


def of(options):
    """the loaded Wiki for a build's options, or None when the option is off"""
    return load() if enabled(options) else None


def page_url(rec):
    return 'https://disgaea-rpg.fandom.com/wiki/' + rec['page']


def _src(doc):
    s = doc['source']
    return (f"Disgaea RPG Wiki (Fandom), retrieved {s['retrieved']}; {s['translators']}")


def overlay(p, base_id, wiki, limits, fit_en):
    """Apply the wiki text to a plan ``p`` of ``_drpg_langtext.plan`` (in place, also returned).  ``limits`` = the per-slot
    width limits, ``fit_en`` = the English fitter ``(text, limit) -> (lines, cut)``."""
    doc = wiki.doc
    labels = p['labels']
    from . import _drpg_langtext as L
    # ---- title
    t = wiki.title(base_id)
    rec = doc['titles'].get(str(int(base_id)))
    if t is not None and p['title_kind'] != 'group':
        for lang in ('EN',) + L.FALLBACK_LANGS:
            p['title'][lang] = t
        p['title_kind'] = 'community'
        labels['title_EN'] = (f"community: {page_url(rec)} (rev {rec['page_rev']}), class title at star rarity {rec['rarity']}, from "
                              f"Template:Enum/JP/Titles key {rec['key']} (rev {doc['source']['titles_template_rev']}); {_src(doc)}; "
                              f"match to the Japanese title: {rec['match']}")
    elif str(int(base_id)) in doc['title_withheld']:
        w = doc['title_withheld'][str(int(base_id))]
        labels['title_EN'] = f"provisional: the wiki has a title for this rarity but it is not a translation of the Japanese one ({w['reason']})"
    elif p['title_kind'] == 'provisional':
        nf = wiki.not_found(base_id)
        labels['title_EN'] = ('provisional: not found yet on the Disgaea RPG Wiki (no JP/Character page or no title row; '
                              'see the DRPGWIKIEN1 report for where it was looked)') if nf else labels['title_EN']
    if p['title_kind'] == 'community' and t is not None:
        labels['title_FR_CHN_KOR'] = L.LABELS['title_other']
    # ---- description
    text, drec = wiki.description(base_id)
    if text is not None:
        en = {}
        cuts = {}
        for lang in ('EN',) + L.FALLBACK_LANGS:
            en[lang], cuts[lang] = fit_en(text, limits[lang])
            p['desc'][lang] = L.pad3(en[lang])
        p['desc_en_kind'] = 'community'
        extra = f"; {drec['note']}" if drec.get('note') else ''
        labels['desc_EN'] = (f"community: {page_url(drec)} (rev {drec['page_rev']}), {drec['section']}, Template:Enum/JP/Bios (rev "
                             f"{doc['source']['bios_template_rev']}); {_src(doc)}; text SHA-256 {drec['sha256'][:16]}; fitted to 3 lines "
                             f"no wider than the vanilla maximum of the EN slot ({cuts['EN']} characters left out); match to the "
                             f"Japanese profile shown: {drec['match']}{extra}")
        labels['desc_FR_CHN_KOR'] = L.LABELS['desc_other_fit']
        labels['desc_wiki_en'] = f"description text from the community wiki (DRPGWIKIEN1, option {OPTION}); the text is kept outside git"
        p['wiki'] = dict(match=drec['match'], cut=cuts['EN'], sha256=drec['sha256'])
    else:
        nf = wiki.not_found(base_id)
        if nf:
            labels['desc_EN'] = ('provisional: not found yet on the Disgaea RPG Wiki (no JP/Character page and no Template:Enum/JP/Bios '
                                 'entry); the lane-made provisional translation stays, ' + ('cut to the Japanese sentences kept'
                                 if p['desc_kind'] == 'source' else 'or the one-line gap text'))
            p['desc_en_kind'] = 'provisional'
    return p
