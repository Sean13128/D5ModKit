"""DRPGTEXT1: one text per language slot on the DRPG packs (name / title / description), the name tag, the audit gate.

Offline.  No game text: Japanese strings are spelled from code points, the title table and descriptions are synthetic."""
import json
import tempfile
from pathlib import Path

import pytest

from d5lib import importcore
from d5lib.importers import _drpg_langtext as L
from tools import drpg_text_audit as A

KA = "".join(map(chr, range(0x30a2, 0x30a2 + 20)))        # katakana stand-ins
END, COMMA = chr(0x3002), chr(0x3001)


def jp(n, tail=END):
    return KA[:n % 20 + 1] * 3 + tail


MASTER = {7001: dict(id=7001, name=KA[:4])}
TITLES = {"titles": {"7001": dict(jp=KA[4:9], en="Test Title", en_source="provisional literal translation"),
                     "7003": dict(jp=KA[5:9], en="Wiki Title", en_source="community: Disgaea RPG Wiki page")},
          "no_source_title": ["7002"]}


def desc_doc(jp_lines, base=7001):
    return {"descriptions": {str(base): dict(jp_sha256=L.jp_key(jp_lines), lines=["Provisional text one.", "Line two."])}}


def make_pack(base=7001, en="Testname"):
    d = Path(tempfile.mkdtemp()) / ("DRPG_Core_Test_%d" % base)
    (d / "patches/db").mkdir(parents=True)
    row = {"id": 162, "help_id": 4033, **{f"{k}_{lg}": en for k in ("name", "title") for lg in L.LANGS}}
    (d / "patches/db/char.dat.json").write_text(json.dumps({"table": "char.dat", "added": [row]}, indent=1) + "\n")
    help_row = {"id": 4033, "char_id": 4033}
    for lg in L.LANGS:
        for i, t in enumerate(L.FILLER, 1):
            help_row[f"line{i}_{lg}"] = t
    (d / "patches/db/charhelp.dat.json").write_text(json.dumps({"table": "charhelp.dat", "added": [help_row]}, indent=1))
    (d / "mod.json").write_text(json.dumps({"name": "x", "source_import": {"source": {"row": {"base_id": base}},
                                                                          "importer_options": {"entry": "e"}}}, indent=1) + "\n")
    return d


# ------------------------------------------------------------------------------------------------ fitting
def test_short_text_is_kept_whole_without_the_source_line_breaks():
    lines, cut = L.fit_jp(jp(3) + "\n" + jp(4))
    assert cut == 0 and "".join(lines) == jp(3) + jp(4)


def test_long_text_fits_three_lines_of_the_slot_size():
    text = COMMA.join(KA[:7] * 2 for _ in range(30)) + END
    lines, cut = L.fit_jp(text)
    assert 1 <= len(lines) <= 3 and all(L.nbytes(x) <= L.LINE_MAX for x in lines) and cut > 0


def test_a_cut_ends_at_a_sentence_or_an_ellipsis_never_mid_clause():
    sentences = "".join(KA[:8] * 3 + END for _ in range(20))
    lines, cut = L.fit_jp(sentences)
    assert "".join(lines).endswith(END) and cut > 0
    one_long = COMMA.join(KA[:9] for _ in range(40))
    lines, _ = L.fit_jp(one_long)
    assert "".join(lines).endswith("…") and len(lines) <= 3


def test_an_unbroken_run_is_split_at_the_byte_limit():
    lines, _ = L.fit_jp(KA[0] * 200)
    assert all(L.nbytes(x) <= L.LINE_MAX for x in lines) and len(lines) <= 3


def test_glyphs_d5_does_not_use_are_replaced():
    lines, _ = L.fit_jp(chr(0x300a) + KA[:2] + chr(0x300b) + chr(0x2605) + END)
    assert not set("".join(lines)) & set(L.SUBST)


# ------------------------------------------------------------------------------------------------ tag
def test_tag_is_appended_once():
    assert L.tagged("Name", "DRPG") == "Name (DRPG)"
    assert L.tagged("Name (DRPG)", "DRPG") == "Name (DRPG)"
    assert L.tagged("Name", "") == "Name" and L.strip_tag("Name (DRPG)", "DRPG") == "Name"
    assert L.tag_of({}) == "DRPG" and L.tag_of({L.TAG_OPTION: ""}) == ""


# ------------------------------------------------------------------------------------------------ source row choice
def test_profile_row_choice():
    rows = [dict(id=9, img_id=7001, name=KA[:4], description=jp(1)), dict(id=3, img_id=7001, name=KA[:4], description=jp(2)),
            dict(id=4, img_id=7002, name=KA[10:14], description=jp(1)), dict(id=5, img_id=7003, name=KA[:4], description=KA[0] * 30)]
    pick, alts, _ = L.pick_intro(7001, KA[:4], rows)
    assert pick["id"] == 3 and alts == 1                              # the lowest id of the character's cards
    assert L.pick_intro(7002, KA[:4], rows)[0] is None                # a row naming somebody else
    assert "another character" in L.pick_intro(7002, KA[:4], rows)[2]
    assert "placeholder" in L.pick_intro(7003, KA[:4], rows)[2]       # one repeated kana is not a profile
    assert L.pick_intro(9999, KA[:4], rows)[0] is None


def test_xeno_and_width_variants_count_as_the_same_name():
    assert L.related(KA[:3] + "XENO", KA[:3] + "ＸＥＮＯ")


# ------------------------------------------------------------------------------------------------ plan / apply / check
def test_plan_follows_the_language_rule():
    intro = dict(id=1, description=jp(2))
    lines, _ = L.fit_jp(intro["description"])
    p = L.plan(7001, MASTER[7001], intro, TITLES["titles"]["7001"], "Testname", "DRPG", desc_doc(lines))
    assert p["name"]["JP"] == KA[:4] + " (DRPG)" and p["name"]["EN"] == "Testname (DRPG)"
    assert p["name"]["FR"] == p["name"]["CHN"] == p["name"]["KOR"] == p["name"]["EN"]
    assert p["title"]["JP"] == KA[4:9] and p["title"]["CHN"] == p["title"]["EN"] == "Test Title"      # CHN / KOR no longer Japanese
    assert p["desc"]["JP"][0] == lines[0] and p["desc"]["KOR"] == p["desc"]["EN"] and p["desc_kind"] == "source"
    kinds = L.slot_kinds(p)
    assert kinds[("name", "JP")] == "source" and kinds[("title", "EN")] == "provisional" and kinds[("desc", "CHN")] == "fallback"


def test_community_title_is_labelled_community():
    p = L.plan(7003, dict(id=7003, name=KA[:4]), None, TITLES["titles"]["7003"], "X", "DRPG", {"descriptions": {}})
    assert p["title_kind"] == "community" and "community" in p["labels"]["title_EN"]


def test_no_profile_gives_one_honest_line_not_the_filler():
    p = L.plan(7002, dict(id=7002, name=KA[:4]), None, None, "Testname", "DRPG", {"descriptions": {}})
    assert p["desc_kind"] == "gap" and p["title"]["JP"] == L.GROUP_LABEL
    assert p["desc"]["EN"][0] == L.ORIGIN_EN and "donor" not in " ".join(p["desc"]["EN"]).lower()
    assert tuple(p["desc"]["EN"]) != L.FILLER


def test_a_translation_for_other_lines_is_refused():
    with pytest.raises(KeyError):
        L.plan(7001, MASTER[7001], dict(id=1, description=jp(2)), None, "X", "", desc_doc(["something else"]))


def test_apply_writes_every_slot_and_check_passes_and_is_idempotent():
    intro = [dict(id=1, img_id=7001, name=KA[:4], description=jp(2))]
    lines, _ = L.fit_jp(intro[0]["description"])
    pack = make_pack()
    opts = {L.TAG_OPTION: "DRPG"}
    for _ in range(2):
        L.apply(pack, 7001, MASTER, intro, opts, TITLES, desc_doc(lines))
    assert L.check(pack, 7001, MASTER, intro, opts, TITLES, desc_doc(lines)) == []
    row = json.loads((pack / "patches/db/char.dat.json").read_text())["added"][0]
    assert row["name_EN"] == "Testname (DRPG)" and row["name_JP"].endswith(" (DRPG)") and row["title_KOR"] == "Test Title"
    labels = json.loads((pack / "mod.json").read_text())["source_import"]["text_labels"]
    assert labels["name_FR_CHN_KOR"].startswith("fallback") and labels["desc_JP"].startswith("source")


def test_check_catches_filler_overflow_missing_japanese_and_rule_breaks():
    intro = [dict(id=1, img_id=7001, name=KA[:4], description=jp(2))]
    lines, _ = L.fit_jp(intro[0]["description"])
    pack = make_pack()
    opts = {L.TAG_OPTION: "DRPG"}
    bad = L.check(pack, 7001, MASTER, intro, opts, TITLES, desc_doc(lines))               # an unprocessed pack: filler, English in JP
    assert any("old filler" in b for b in bad) and any("no Japanese characters" in b for b in bad)
    L.apply(pack, 7001, MASTER, intro, opts, TITLES, desc_doc(lines))
    p = pack / "patches/db/char.dat.json"
    doc = json.loads(p.read_text())
    doc["added"][0]["name_CHN"] = "x" * 60                                                # over the 51-byte name slot and off the rule
    doc["added"][0]["title_KOR"] = KA[4:9]                                               # the old Japanese-in-KOR title
    p.write_text(json.dumps(doc, indent=1) + "\n")
    bad = L.check(pack, 7001, MASTER, intro, opts, TITLES, desc_doc(lines))
    assert any("name_CHN: 60 bytes > 51" in b for b in bad) and any("title_KOR" in b and "rule" in b for b in bad)


def test_check_flags_glyphs_outside_the_d5_set():
    intro = [dict(id=1, img_id=7001, name=KA[:4], description=jp(2))]
    lines, _ = L.fit_jp(intro[0]["description"])
    pack = make_pack()
    opts = {L.TAG_OPTION: ""}
    L.apply(pack, 7001, MASTER, intro, opts, TITLES, desc_doc(lines))
    assert L.check(pack, 7001, MASTER, intro, opts, TITLES, desc_doc(lines), charset=set(KA) | {END}) == []
    assert any("glyphs not in" in b for b in L.check(pack, 7001, MASTER, intro, opts, TITLES, desc_doc(lines), charset=set()))


def test_no_tag_option_writes_bare_names():
    pack = make_pack()
    L.apply(pack, 7001, MASTER, [], {L.TAG_OPTION: ""}, TITLES, {"descriptions": {}})
    assert json.loads((pack / "patches/db/char.dat.json").read_text())["added"][0]["name_EN"] == "Testname"


# ------------------------------------------------------------------------------------------------ shipped table
def test_every_shipped_translation_fits_three_lines_and_is_keyed_to_its_source_lines():
    doc = L.load_descriptions()
    assert doc["schema"] == "drpg-descriptions/1" and len(doc["descriptions"]) >= 100
    for base, rec in doc["descriptions"].items():
        assert 1 <= len(rec["lines"]) <= 3 and all(L.nbytes(x) <= L.LINE_MAX for x in rec["lines"]), base
        assert len(rec["jp_sha256"]) == 64 and rec["en_kind"] == "provisional"
        assert not set("".join(rec["lines"])) & set("《》"), base


# ------------------------------------------------------------------------------------------------ options
def test_option_is_recorded_only_when_on_so_the_old_path_is_unchanged():
    assert "drpg_text" in importcore.RECORDED_OPTIONS["drpg"] and "drpg_name_tag" in importcore.VALUE_OPTIONS
    d = Path(tempfile.mkdtemp())
    (d / "mod.json").write_text("{}")
    assert "drpg_text" not in importcore.record_importer_options(d, "drpg", {"drpg_fields": "source"})
    rec = importcore.record_importer_options(d, "drpg", {"drpg_fields": "source", "drpg_text": "source", "drpg_name_tag": "DRPG"})
    assert rec["drpg_text"] == "source" and rec["drpg_name_tag"] == "DRPG"


def test_audit_gate_exit_codes(tmp_path, monkeypatch):
    assert A.main(["--mods", str(tmp_path), "--prepared", str(tmp_path), "--gate"]) == 2           # no charset: cannot look
    cs = tmp_path / "cs.txt"
    cs.write_text(KA)
    assert A.main(["--mods", str(tmp_path), "--prepared", str(tmp_path / "none"), "--charset", str(cs), "--gate"]) == 2   # no source
