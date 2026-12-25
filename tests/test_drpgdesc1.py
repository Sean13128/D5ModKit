"""DRPGDESC1: the description slot's source text (importer option drpg_desc_source) and the source-versus-pack gate.

Offline.  No game text: Japanese strings are spelled from code points, texts and tables are synthetic."""
import json

import pytest

from d5lib import importcore
from d5lib.importers import _drpg_langtext as L
from tests.test_drpgtext1 import KA, END, TITLES, jp, make_pack

NAME = KA[:4]
PROFILE = KA[5:9] * 4 + END                      # the master's short profile
CARD = KA[9:14] * 5 + END                        # a story card
OTHER = KA[14:19] * 5 + END                      # another character's text


def master(desc=PROFILE):
    return {7001: dict(id=7001, name=NAME, description=desc)}


def card(cid=1, img=7001, name=NAME, text=CARD):
    return dict(id=cid, img_id=img, name=name, description=text)


def tr(lines):
    return {"descriptions": {"7001": dict(jp_sha256=L.jp_key(lines), lines=["Provisional text."])}}


# ------------------------------------------------------------------------------------------------ the rule
def test_default_is_the_old_rule_cards_by_img_id_only():
    assert L.desc_mode({}) == L.DESC_INTRO
    got, _a, _w = L.pick_text(7001, master()[7001], [], {})
    assert got is None                                                                   # a profile text alone is not used
    got, _a, _w = L.pick_text(7001, master()[7001], [card()], {})
    assert got["description"] == CARD and got["table"] == L.T_CARD_IMG


def test_fill_keeps_the_card_and_fills_the_gap_with_the_profile():
    opts = {L.DESC_OPTION: "fill"}
    assert L.pick_text(7001, master()[7001], [card()], opts)[0]["table"] == L.T_CARD_IMG
    got = L.pick_text(7001, master()[7001], [], opts)[0]
    assert got["table"] == L.T_PROFILE and got["description"] == PROFILE


def test_profile_prefers_the_profile_then_the_card_then_the_card_by_exact_name():
    opts = {L.DESC_OPTION: "profile"}
    assert L.pick_text(7001, master()[7001], [card()], opts)[0]["table"] == L.T_PROFILE
    assert L.pick_text(7001, master("")[7001], [card()], opts)[0]["table"] == L.T_CARD_IMG
    got = L.pick_text(7001, master("")[7001], [card(img=90001)], opts)[0]            # another img_id (a story-only image), same name
    assert got["table"] == L.T_CARD_NAME and got["description"] == CARD
    assert L.pick_text(7001, master("")[7001], [card(img=90001, name=OTHER[:3])], opts)[0] is None   # a different name is not matched
    assert L.pick_text(7001, master(KA[0] * 20)[7001], [], opts)[0] is None             # a placeholder is not a profile


def test_unknown_mode_is_refused():
    with pytest.raises(ValueError):
        L.desc_mode({L.DESC_OPTION: "everything"})


def test_option_is_recorded_in_mod_json():
    assert "drpg_desc_source" in importcore.RECORDED_OPTIONS["drpg"] and "drpg_desc_source" in importcore.VALUE_OPTIONS


# ------------------------------------------------------------------------------------------------ English and labels
def test_profile_text_uses_the_profile_translation_table_and_says_so():
    lines, _ = L.fit_jp(PROFILE)
    row = L.pick_text(7001, master()[7001], [], {L.DESC_OPTION: "profile"})[0]
    p = L.plan(7001, master()[7001], row, TITLES["titles"]["7001"], "Testname", "DRPG", tr(lines))
    assert p["desc_kind"] == "source" and p["desc"]["JP"][0] == lines[0] and p["desc"]["EN"][0] == "Provisional text."
    assert "character.description" in p["labels"]["desc_JP"] and "characterintroduction (character" not in p["labels"]["desc_JP"]


def test_a_translation_for_another_text_is_refused_for_the_profile_too():
    row = L.pick_text(7001, master()[7001], [], {L.DESC_OPTION: "profile"})[0]
    with pytest.raises(KeyError):
        L.plan(7001, master()[7001], row, None, "X", "", tr(["something else"]))


def test_shipped_profile_table_is_well_formed():
    doc = json.loads(L.PROFILE_TABLE.read_text(encoding="utf-8"))
    assert doc["schema"] == "drpg-descriptions-profile/1" and len(doc["descriptions"]) >= 20
    for rec in doc["descriptions"].values():
        assert len(rec["jp_sha256"]) == 64 and rec["en_kind"] == "provisional" and rec["lines"] and rec["source"] in (L.T_PROFILE, L.T_CARD_NAME)


def test_apply_and_check_with_the_profile_rule():
    lines, _ = L.fit_jp(PROFILE)
    pack = make_pack()
    opts = {L.TAG_OPTION: "DRPG", L.DESC_OPTION: "profile"}
    L.apply(pack, 7001, master(), [card()], opts, TITLES, tr(lines))
    assert L.check(pack, 7001, master(), [card()], opts, TITLES, tr(lines)) == []
    helps = json.loads((pack / "patches/db/charhelp.dat.json").read_text())["added"][0]
    assert helps["line1_JP"] == lines[0]
    label = json.loads((pack / "mod.json").read_text())["source_import"]["text_labels"]["desc_source_row"]
    assert label.startswith("masters/character.description of id 7001")


# ------------------------------------------------------------------------------------------------ the gate
def shipped(pack, text_lines):
    p = pack / "patches/db/charhelp.dat.json"
    doc = json.loads(p.read_text())
    for i, t in enumerate(text_lines, 1):
        doc["added"][0][f"line{i}_JP"] = t
    p.write_text(json.dumps(doc, indent=1) + "\n")


def gap_pack():
    pack = make_pack()
    shipped(pack, [KA[5:9] + L.ORIGIN_JP, "", ""])
    return pack


def test_gate_fails_a_pack_that_ships_the_gap_line_while_the_source_has_a_description():
    bad = L.description_problems(gap_pack(), 7001, master()[7001], [])
    assert len(bad) == 1 and "ships the gap line" in bad[0] and "character.description" in bad[0]
    assert len(L.description_problems(gap_pack(), 7001, master("")[7001], [card(img=90001)])) == 1       # a card by exact name counts


def test_gate_passes_the_gap_line_when_the_source_has_nothing():
    assert L.description_problems(gap_pack(), 7001, master("")[7001], [card(img=7002, name=OTHER[:3])]) == []


def test_gate_fails_another_characters_text():
    pack = make_pack()
    shipped(pack, [OTHER, "", ""])
    bad = L.description_problems(pack, 7001, master()[7001], [card()])
    assert len(bad) == 1 and "not the start of any source text" in bad[0]


def test_gate_passes_every_own_source_text_and_a_cut_of_it():
    for text in (PROFILE, CARD):
        pack = make_pack()
        lines, _ = L.fit_jp(text)
        shipped(pack, L.pad3(lines))
        assert L.description_problems(pack, 7001, master()[7001], [card()]) == []
    pack = make_pack()
    shipped(pack, [PROFILE[:6] + "\u2026", "", ""])                                     # a cut with an ellipsis
    assert L.description_problems(pack, 7001, master()[7001], []) == []


def test_gate_fails_text_shipped_for_a_character_the_source_has_no_text_for():
    pack = make_pack()
    shipped(pack, [OTHER, "", ""])
    assert "holds none" in L.description_problems(pack, 7001, master("")[7001], [])[0]
