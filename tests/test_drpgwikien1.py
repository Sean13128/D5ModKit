"""DRPGWIKIEN1: community English titles and descriptions from the Disgaea RPG Wiki, stored as hashes in git and as text in one
local file.  Offline.  No game text and no wiki text: every English string here is synthetic."""
import hashlib
import json
import tempfile
from pathlib import Path

import pytest

from d5lib import importcore
from d5lib.importers import _drpg_langtext as L
from d5lib.importers import _drpg_textwidth as TW
from d5lib.importers import _drpg_wikien as WK
from tools import drpg_text_stage as S

from tests.test_drpgtext1 import END, KA, MASTER, TITLES, desc_doc, make_pack

LIM = TW.load_limits()["limits"]
TEXT = "Synthetic wiki profile one. " + "Another synthetic sentence about nothing at all, with a clause. " * 4
SRC = dict(retrieved="2026-11-27", translators="Test Translators", bios_template_rev=1, titles_template_rev=2)


def sha(t):
    return hashlib.sha256(t.encode()).hexdigest()


def doc(texts=None):
    texts = TEXT if texts is None else texts
    return {"schema": 1, "source": SRC,
            "titles": {"7001": dict(en={"@authored": "Synthetic Title"}, rarity=4, key=70014, page="JP/Character/7001", page_rev=9, match="translation"),
                       "7003": dict(en={"@authored": "Other Title"}, rarity=4, key=70034, page="JP/Character/7003", page_rev=9, match="loose")},
            "title_withheld": {"7005": dict(reason="not a translation", wiki_sha256="0", key=70054)},
            "descriptions": {"7001": dict(sha256=sha(texts), chars=len(texts), page="JP/Character/7001", page_rev=9, section="intro paragraph",
                                          match="overlap", note="synthetic note")},
            "not_found": {"7002": dict(pack="x", description=True, title=True)}}


def wiki(texts=None):
    return WK.Wiki(doc(texts), {"7001": TEXT if texts is None else texts})


def intro_row():
    return dict(id=1, description=("".join(KA[:9] + chr(0x3001) + KA[:9] + END for _ in range(10))))


def plan(**kw):
    i = intro_row()
    old_lines, _ = L.fit_jp(i["description"])
    d = desc_doc(old_lines)
    return L.plan(7001, MASTER[7001], i, TITLES["titles"]["7001"], "Testname", "DRPG", d, fit=True, **kw)


# ------------------------------------------------------------------------------------------------ the tracked table
def test_tracked_table_holds_hashes_and_short_titles_only():
    t = json.loads(WK.TABLE.read_text(encoding="utf-8"))
    assert t["schema"] == 1 and t["descriptions"] and t["titles"]
    for base, rec in t["descriptions"].items():
        assert set(rec) >= {"sha256", "page", "page_rev", "section", "match"} and len(rec["sha256"]) == 64
        assert not any(isinstance(v, str) and len(v) > 400 for v in rec.values()), base      # no description text, only the hash
        assert rec["match"] in ("overlap", "other-card", "no-jp-profile")
    for base, rec in t["titles"].items():
        assert len(rec["en"]["@authored"].encode()) <= L.TITLE_MAX and rec["match"] in ("translation", "adapted", "loose")
        assert rec["page"] == f"JP/Character/{base}" and rec["key"] == int(base) * 10 + rec["rarity"]
    assert not set(t["titles"]) & set(t["title_withheld"])
    assert t["counts"]["descriptions"] == len(t["descriptions"]) and t["counts"]["not_found"] == len(t["not_found"])
    for base, rec in t["not_found"].items():
        assert rec["description"] or rec["title"]


# ------------------------------------------------------------------------------------------------ loading and verification
def test_load_verifies_every_text_against_its_hash(tmp_path):
    table = tmp_path / "t.json"
    table.write_text(json.dumps(doc()))
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"texts": {"7001": TEXT}}))
    assert WK.load(good, table).description(7001)[0] == TEXT
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"texts": {"7001": TEXT + " changed"}}))
    with pytest.raises(ValueError):
        WK.load(bad, table)
    miss = tmp_path / "miss.json"
    miss.write_text(json.dumps({"texts": {}}))
    with pytest.raises(FileNotFoundError):
        WK.load(miss, table)
    with pytest.raises(FileNotFoundError):
        WK.load(tmp_path / "none.json", table)
    assert WK.load(tmp_path / "none.json", table, need_texts=False).texts == {}


def test_option_is_off_by_default_and_recorded_by_the_importer():
    assert not WK.enabled({}) and not WK.enabled({"drpg_wiki_en": None}) and WK.enabled({"drpg_wiki_en": "on"})
    assert WK.of({}) is None
    assert "drpg_wiki_en" in importcore.RECORDED_OPTIONS["drpg"] and "drpg_wiki_en" in importcore.VALUE_OPTIONS
    d = Path(tempfile.mkdtemp())
    (d / "mod.json").write_text("{}")
    assert "drpg_wiki_en" not in importcore.record_importer_options(d, "drpg", {"drpg_text": "source"})
    assert importcore.record_importer_options(d, "drpg", {"drpg_text": "source", "drpg_wiki_en": "on"})["drpg_wiki_en"] == "on"


# ------------------------------------------------------------------------------------------------ the plan
def test_without_the_wiki_the_plan_is_unchanged():
    assert plan()["title_kind"] == "provisional" and plan()["desc_kind"] == "source" and "desc_en_kind" not in plan()


def test_the_wiki_replaces_the_english_slots_only_and_labels_them_community():
    base, w = plan(), plan(wiki=wiki())
    assert w["title"]["JP"] == base["title"]["JP"] and w["desc"]["JP"] == base["desc"]["JP"] and w["name"] == base["name"]
    for lang in ("EN",) + L.FALLBACK_LANGS:
        assert w["title"][lang] == "Synthetic Title"
        assert all(TW.width(x) <= LIM[lang] for x in w["desc"][lang]), lang
        assert w["desc"][lang] != base["desc"][lang]
    assert w["title_kind"] == "community" and w["labels"]["title_EN"].startswith("community: https://disgaea-rpg.fandom.com/wiki/JP/Character/7001")
    assert w["labels"]["desc_EN"].startswith("community: https://disgaea-rpg.fandom.com/wiki/JP/Character/7001 (rev 9)")
    assert "synthetic note" in w["labels"]["desc_EN"] and "overlap" in w["labels"]["desc_EN"] and sha(TEXT)[:16] in w["labels"]["desc_EN"]
    assert w["labels"]["desc_FR_CHN_KOR"].startswith("fallback") and w["wiki"]["match"] == "overlap"
    assert L.slot_kinds(w)[("desc", "EN")] == "community" and L.slot_kinds(w)[("desc", "FR")] == "fallback"
    assert L.slot_kinds(w)[("title", "EN")] == "community"


def test_the_wiki_text_is_cut_like_the_provisional_one():
    w = plan(wiki=wiki())
    assert 1 <= len([x for x in w["desc"]["EN"] if x]) <= 3 and w["wiki"]["cut"] > 0
    assert [x for x in w["desc"]["EN"] if x][-1].endswith((".", "!", "?", chr(0x2026)))
    short = plan(wiki=wiki("A short synthetic line."))
    assert " ".join(x for x in short["desc"]["EN"] if x) == "A short synthetic line." and short["wiki"]["cut"] == 0


def test_a_character_the_wiki_lacks_keeps_the_provisional_text_and_says_not_found_yet():
    i = intro_row()
    d = desc_doc(L.fit_jp(i["description"])[0], base=7002)
    d["descriptions"]["7002"]["lines"] = ["Provisional text one.", "Line two."]
    p = L.plan(7002, dict(id=7002, name=KA[:4]), i, TITLES["titles"]["7001"], "Testname", "DRPG", d, fit=True, wiki=wiki())
    assert p["title"]["EN"] == "Test Title" and p["title_kind"] == "provisional"
    assert p["labels"]["title_EN"].startswith("provisional: not found yet") and p["labels"]["desc_EN"].startswith("provisional: not found yet")
    assert L.slot_kinds(p)[("desc", "EN")] == "provisional"


def test_a_withheld_title_stays_provisional_with_the_reason():
    i = intro_row()
    d = desc_doc(L.fit_jp(i["description"])[0], base=7005)
    d["descriptions"]["7005"]["lines"] = ["x"]
    p = L.plan(7005, dict(id=7005, name=KA[:4]), i, TITLES["titles"]["7001"], "Testname", "DRPG", d, fit=True, wiki=wiki())
    assert p["title_kind"] == "provisional" and "not a translation" in p["labels"]["title_EN"]


def test_a_gap_character_with_wiki_text_gets_it_in_english_only():
    w = L.plan(7001, MASTER[7001], None, TITLES["titles"]["7001"], "Testname", "DRPG", {"descriptions": {}}, fit=True, wiki=wiki())
    assert w["desc_kind"] == "gap" and L.slot_kinds(w)[("desc", "JP")] == "gap" and L.slot_kinds(w)[("desc", "EN")] == "community"
    assert w["desc"]["JP"][0] and TEXT.split(".")[0] in " ".join(w["desc"]["EN"])


def test_the_wiki_needs_the_width_fit():
    i = intro_row()
    d = desc_doc(L.fit_jp(i["description"])[0])
    with pytest.raises(ValueError):
        L.plan(7001, MASTER[7001], i, TITLES["titles"]["7001"], "Testname", "DRPG", d, fit=False, wiki=wiki())


# ------------------------------------------------------------------------------------------------ writing, checking, staging
def _setup(monkeypatch, tmp_path):
    table, texts = tmp_path / "t.json", tmp_path / "texts.json"
    table.write_text(json.dumps(doc()))
    texts.write_text(json.dumps({"texts": {"7001": TEXT}}))
    monkeypatch.setattr(WK, "TABLE", table)
    WK.use_texts(texts)
    return texts


def test_apply_and_check_through_the_option(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path)
    try:
        i = intro_row()
        intro = [dict(id=1, img_id=7001, name=KA[:4], description=i["description"])]
        d = desc_doc(L.fit_jp(i["description"])[0])
        opts = {L.TAG_OPTION: "DRPG", L.FIT_OPTION: L.FIT_WIDTH, WK.OPTION: WK.ON}
        p = make_pack()
        L.apply(p, 7001, MASTER, intro, opts, TITLES, d)
        assert L.check(p, 7001, MASTER, intro, opts, TITLES, d) == []
        char = json.loads((p / "patches/db/char.dat.json").read_text())["added"][0]
        assert char["title_EN"] == "Synthetic Title" and char["title_FR"] == "Synthetic Title" and char["title_CHN"] == "Synthetic Title"
        labels = json.loads((p / "mod.json").read_text())["source_import"]["text_labels"]
        assert labels["desc_EN"].startswith("community:") and "desc_wiki_en" in labels
        # the rule check without the option does not accept the wiki output
        plain = {L.TAG_OPTION: "DRPG", L.FIT_OPTION: L.FIT_WIDTH}
        assert L.check(p, 7001, MASTER, intro, plain, TITLES, d)
        # a build that asks for the option without the local file is refused
        WK.use_texts(tmp_path / "gone.json")
        with pytest.raises(FileNotFoundError):
            L.check(p, 7001, MASTER, intro, opts, TITLES, d)
    finally:
        WK.use_texts(None)


def test_stage_records_the_option_only_when_asked():
    for wk in (False, True):
        p = make_pack()
        meta = json.loads((p / "mod.json").read_text())
        meta["source_import"]["importer_options"] = {"drpg_stats": "source", "entry": "e"}
        (p / "mod.json").write_text(json.dumps(meta, indent=2) + "\n")
        S.record_options(p, "DRPG", True, wk)
        opts = json.loads((p / "mod.json").read_text())["source_import"]["importer_options"]
        assert (opts.get("drpg_wiki_en") == "on") is wk and opts["drpg_text_fit"] == "width"
        if wk:
            assert list(opts).index("drpg_text_fit") < list(opts).index("drpg_wiki_en") < list(opts).index("drpg_name_tag")


def test_the_tracked_table_holds_no_description_texts_pool():
    assert '"texts"' not in WK.TABLE.read_text(encoding="utf-8")
