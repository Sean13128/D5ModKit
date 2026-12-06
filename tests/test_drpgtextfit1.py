"""DRPGTEXTFIT1: description lines fitted by drawn width (the game's advances), the dangling-sentence rule, the width gate.

Offline.  No game text: Japanese strings are spelled from code points, English strings are synthetic."""
import json
import tempfile
from pathlib import Path

from d5lib import importcore
from d5lib.importers import _drpg_langtext as L
from d5lib.importers import _drpg_textwidth as W
from tools import drpg_text_stage as S
from tools import drpg_text_width as TW

from tests.test_drpgtext1 import END, KA, MASTER, TITLES, desc_doc, make_pack

BANG = chr(0xff01)
NODE = chr(0x306e) + chr(0x3067)                  # "node": the particle meaning "because", a connective
LIM = W.load_limits()["limits"]


def jp_sentence(n, tail=END):
    return KA[:n] + tail


# ------------------------------------------------------------------------------------------------ width
def test_width_uses_the_games_advances():
    assert W.advance(" ") == 8 and W.advance(KA[0]) == 26 and W.advance(chr(0xff21)) == 26     # space, kana, full-width A
    assert W.advance("A") == round(33 * 0.67) == 22 and W.advance("i") == round(10 * 0.67) == 7
    assert W.width("A A") == 22 + 8 + 22 and W.width(KA[:5]) == 130 and W.width("") == 0
    assert W.advance(chr(0xe9)) == W.advance("e")                                               # accents: the base letter


def test_table_has_95_entries_and_the_ascii_advances_follow_it():
    assert len(W.TABLE) == 95 and len(W.ASCII) == 95
    assert W.ASCII[ord("@") - 0x20] == 23 and W.ASCII[ord("B") - 0x20] == 19                    # Sorrow's reconstructed examples


def test_limits_are_the_vanilla_maxima_per_language_and_record_their_evidence():
    doc = W.load_limits()
    assert set(doc["limits"]) == set(L.LANGS) and all(500 < v < 700 for v in doc["limits"].values())
    assert doc["evidence_class"].startswith("game font data") and "panel_right_edge_px" in doc["calibration"]
    assert "text" not in json.dumps(doc["survey"]).lower().replace("context", "")                # numbers only


# ------------------------------------------------------------------------------------------------ fit_jp by width
def test_byte_mode_is_unchanged_by_the_new_parameters():
    text = "".join(KA[:7] * 2 + END for _ in range(12))
    assert L.fit_jp(text) == L.fit_jp(text, 3, L.LINE_MAX, L.nbytes, False)


def test_width_fit_keeps_every_line_within_the_limit():
    text = "".join(KA[:9] + chr(0x3001) + KA[:9] + END for _ in range(10))
    lines, cut = L.fit_jp(text, size=LIM["JP"], measure=W.width, dangling=True)
    assert 1 <= len(lines) <= 3 and all(W.width(x) <= LIM["JP"] for x in lines) and cut > 0
    assert "".join(lines).endswith(END)


def test_a_sentence_ending_on_a_connective_is_not_a_cut_point():
    s1, s2, s3 = jp_sentence(8), KA[:5] + NODE + BANG, jp_sentence(9)
    text = s1 + s2 + s3
    size = L.nbytes(s1 + s2) + 1                      # the first two sentences fit one line, the third does not
    old, _ = L.fit_jp(text, lines=1, size=size)
    new, _ = L.fit_jp(text, lines=1, size=size, dangling=True)
    assert "".join(old).endswith(NODE + BANG)         # the old rule cut after the lead-in: the Majolene case
    assert not "".join(new).endswith(NODE + BANG) and "".join(new).startswith(s1)
    assert L.is_dangling(s2) and not L.is_dangling(s1)


def test_a_dangling_end_the_source_itself_has_is_kept():
    text = jp_sentence(4) + KA[:3] + NODE + BANG
    assert "".join(L.fit_jp(text, dangling=True)[0]) == text


# ------------------------------------------------------------------------------------------------ English
def test_wrap_en_respects_the_limit():
    text = " ".join(["Alpha"] * 40)
    lines = L.wrap_en(text, 300)
    assert len(lines) > 1 and all(W.width(x) <= 300 for x in lines) and " ".join(lines) == text


def test_fit_en_cuts_at_a_sentence_or_at_a_clause_with_an_ellipsis():
    sents = " ".join("Word " * 6 + "end." for _ in range(8))
    lines, cut = L.fit_en(sents, 400)
    assert len(lines) <= 3 and lines[-1].endswith(".") and cut > 0 and all(W.width(x) <= 400 for x in lines)
    one = "Some words, " * 30 + "end."
    lines, _ = L.fit_en(one, 400)
    assert len(lines) <= 3 and lines[-1].endswith("…") and not lines[-1].endswith(",…") and all(W.width(x) <= 400 for x in lines)
    assert L.fit_en("Short text.", 400) == (["Short text."], 0)


def test_en_sentences_do_not_split_at_an_ellipsis_inside_a_sentence():
    assert L.en_sentences("He is strong... apparently. Really! Yes.") == ["He is strong... apparently.", "Really!", "Yes."]


# ------------------------------------------------------------------------------------------------ fit_description / plan
def long_profile():
    return "".join(KA[:10] + chr(0x3001) + KA[:10] + END for _ in range(8))


def en_lines_for(src):
    """a translation of the old byte-fitted lines: one English sentence per Japanese sentence, wrapped like the shipped ones"""
    import textwrap
    old, _ = L.fit_jp(src)
    done, rest = L.jp_sentences("".join(old))
    n = len(done) + (1 if rest else 0)
    return textwrap.wrap(" ".join(f"Sentence {i} has some words in it." for i in range(n)), 80)


def test_fit_description_aligns_the_english_to_the_japanese_sentences_that_remain():
    src = long_profile()
    old, _ = L.fit_jp(src)
    n_old = len(L.jp_sentences("".join(old))[0]) + (1 if L.jp_sentences("".join(old))[1] else 0)
    en = [" ".join(f"Sentence {i} has some words." for i in range(n_old))]
    jp_lines, en_out, info = L.fit_description(src, en, LIM)
    assert info["aligned"] and all(W.width(x) <= LIM["JP"] for x in jp_lines)
    for lang in ("EN",) + L.FALLBACK_LANGS:
        assert len(en_out[lang]) <= 3 and all(W.width(x) <= LIM[lang] for x in en_out[lang])
    shown = info["jp_sentences"] + (1 if info["jp_partial"] else 0)
    assert info["en_sentences_kept"] <= shown


def test_fit_description_says_so_when_the_sentence_counts_differ():
    _, _, info = L.fit_description(long_profile(), ["One sentence only, and nothing else of the profile."], LIM)
    assert info["aligned"] is False


def test_plan_without_the_fit_is_what_it_was_and_with_it_fits_every_slot():
    intro = dict(id=1, description=long_profile())
    old_lines, _ = L.fit_jp(intro["description"])
    doc = desc_doc(old_lines)
    doc["descriptions"]["7001"]["lines"] = en_lines_for(intro["description"])
    base = L.plan(7001, MASTER[7001], intro, TITLES["titles"]["7001"], "Testname", "DRPG", doc)
    assert base["desc"]["JP"][:len(old_lines)] == old_lines and base["fit"] is None and "desc_fit" not in base["labels"]
    fit = L.plan(7001, MASTER[7001], intro, TITLES["titles"]["7001"], "Testname", "DRPG", doc, fit=True)
    for lang in L.LANGS:
        assert all(W.width(x) <= LIM[lang] for x in fit["desc"][lang]), lang
    assert fit["labels"]["desc_fit"].startswith("rule: description lines fitted by drawn width") and fit["fit"]["aligned"]
    assert fit["name"] == base["name"] and fit["title"] == base["title"]                 # only the description lines change


def test_a_gap_description_is_the_same_with_the_fit_on():
    a = L.plan(7002, dict(id=7002, name=KA[:4]), None, None, "Testname", "DRPG", {"descriptions": {}})
    b = L.plan(7002, dict(id=7002, name=KA[:4]), None, None, "Testname", "DRPG", {"descriptions": {}}, fit=True)
    assert a == {**b, "fit": None}


# ------------------------------------------------------------------------------------------------ apply / check / gate
def _doc(intro):
    old_lines, _ = L.fit_jp(intro[0]["description"])
    d = desc_doc(old_lines)
    d["descriptions"]["7001"]["lines"] = en_lines_for(intro[0]["description"])
    return d


def test_apply_with_the_fit_passes_check_and_the_width_check_fails_the_old_output():
    intro = [dict(id=1, img_id=7001, name=KA[:4], description=long_profile())]
    doc = _doc(intro)
    old, new = make_pack(), make_pack()
    L.apply(old, 7001, MASTER, intro, {L.TAG_OPTION: "DRPG"}, TITLES, doc)
    fit_opts = {L.TAG_OPTION: "DRPG", L.FIT_OPTION: L.FIT_WIDTH}
    L.apply(new, 7001, MASTER, intro, fit_opts, TITLES, doc)
    assert L.check(new, 7001, MASTER, intro, fit_opts, TITLES, doc) == []
    assert L.check(old, 7001, MASTER, intro, {L.TAG_OPTION: "DRPG"}, TITLES, doc) == []                # byte rule alone passes
    bad = L.check(old, 7001, MASTER, intro, {L.TAG_OPTION: "DRPG"}, TITLES, doc, widths=True)          # the width gate does not
    assert any("drawn width" in b for b in bad)
    assert json.loads((new / "mod.json").read_text())["source_import"]["text_labels"]["desc_fit"]
    assert not any("desc_fit" in k for k in json.loads((old / "mod.json").read_text())["source_import"]["text_labels"])
    assert (old / "patches/db/char.dat.json").read_bytes() == (new / "patches/db/char.dat.json").read_bytes()


def test_width_report_counts_lines_over_the_limit():
    intro = [dict(id=1, img_id=7001, name=KA[:4], description=long_profile())]
    doc = _doc(intro)
    mods = Path(tempfile.mkdtemp())
    p = make_pack()
    L.apply(p, 7001, MASTER, intro, {L.TAG_OPTION: "DRPG"}, TITLES, doc)
    (mods / p.name).mkdir()
    for rel in ("patches/db/charhelp.dat.json",):
        (mods / p.name / "patches/db").mkdir(parents=True)
        (mods / p.name / rel).write_bytes((p / rel).read_bytes())
    rep = TW.report(mods, LIM)
    assert rep["over"] and rep["worst10"][0]["over_by"] > 0 and rep["packs_over"] == 1
    q = make_pack()
    L.apply(q, 7001, MASTER, intro, {L.TAG_OPTION: "DRPG", L.FIT_OPTION: L.FIT_WIDTH}, TITLES, doc)
    mods2 = Path(tempfile.mkdtemp())
    (mods2 / q.name / "patches/db").mkdir(parents=True)
    (mods2 / q.name / "patches/db/charhelp.dat.json").write_bytes((q / "patches/db/charhelp.dat.json").read_bytes())
    assert TW.report(mods2, LIM)["over"] == {} and TW.main(["--mods", str(mods2), "--gate"]) == 0
    assert TW.main(["--mods", str(mods), "--gate"]) == 1 and TW.main(["--mods", str(mods / "none"), "--gate"]) == 2


def test_stage_records_the_option_only_when_asked(tmp_path):
    for fit in (False, True):
        p = make_pack()
        meta = json.loads((p / "mod.json").read_text())
        meta["source_import"]["importer_options"] = {"drpg_stats": "source", "entry": "e"}
        (p / "mod.json").write_text(json.dumps(meta, indent=2) + "\n")
        S.record_options(p, "DRPG", fit)
        opts = json.loads((p / "mod.json").read_text())["source_import"]["importer_options"]
        assert (opts.get("drpg_text_fit") == "width") is fit and opts["drpg_text"] == "source" and opts["entry"] == "e"
        assert ((p / "mod.json").read_text().startswith('{\n  "')) is fit               # fit keeps the file's layout; the old path wrote indent 1


def test_option_is_a_recorded_value_option_and_off_by_default():
    assert "drpg_text_fit" in importcore.RECORDED_OPTIONS["drpg"] and "drpg_text_fit" in importcore.VALUE_OPTIONS
    d = Path(tempfile.mkdtemp())
    (d / "mod.json").write_text("{}")
    assert "drpg_text_fit" not in importcore.record_importer_options(d, "drpg", {"drpg_text": "source"})
    assert importcore.record_importer_options(d, "drpg", {"drpg_text": "source", "drpg_text_fit": "width"})["drpg_text_fit"] == "width"


def test_an_english_cut_does_not_end_on_a_weak_word_and_a_hyphen_wrap_is_rejoined():
    text = "Her best friend; when it comes to her, she turns hot-blooded and loud and quite a handful of trouble."
    lines, _ = L.fit_en(text, 330, lines=2)
    assert lines[0].startswith("Her best")
    assert lines[-1].endswith("…") and not L._weak_end(lines[-1].rstrip("…").split())
    assert L.join_en(["A gentle-", "looking man.", "Next."]) == "A gentle-looking man. Next."
    assert L.join_en(["one two", "three"]) == "one two three"
