"""COPYBANK1: a caster copy binds anm (char row sprite + 1 / 2 by the caster's last anm digit) and that bank must hold
the motions the script plays on it (d5lib/copybank.py, importcore.copy_bank_gate)."""
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from d5lib import copybank, importcore, skillmotions  # noqa: E402

pytestmark = pytest.mark.skipif(not skillmotions.CLEAN_GAME.is_dir(), reason="clean D5 copy not present")

FULL = {0, 1, 7, 1001, 1007, 1521, 1527, 1571, 1577, 1611, 1617}
STUB = {0, 1, 7}


def test_rule_matches_the_decompile():
    cb = copybank.copy_bank
    assert cb(922) == (924, 922) and cb(862) == (864, 862) and cb(901) == (902, 901) and cb(941) == (942, 941)
    assert cb(923) == (923, 923) and cb(920) == (920, 920) and cb(850) == (850, 850)
    assert cb(2010) == (2011, 2011)                  # native: caster bound 2011, copy 2010 + 1 = the same bank
    assert cb(17050) == (17050, 17051)               # 3000 and above: offset 0, the copy binds the main bank
    assert copybank.copy_offset(2999) == 0 and copybank.copy_offset(2991) == 1 and copybank.copy_offset(3001) == 0


def _mod(tmp, sprite, body, text, kind=1):
    (tmp / "patches/db").mkdir(parents=True)
    (tmp / "patches/skills").mkdir(parents=True)
    row = {"id": 10230, "sprite_id": sprite, "body_type": kind, "learn_count": 1, "learn1_skill": 29999}
    (tmp / "patches/db/char.dat.json").write_text(json.dumps({"added": [row]}))
    (tmp / "patches/skills/skills.json").write_text(json.dumps(
        {"skills": {"29999": {"choreography": 15990001}}, "events": {"15990001": "event 15990001\n" + text}}))
    return tmp


CAST = "    cmd_6410 1000, 1256\n    cmd_6510 1000, 152, 20\n    cmd_6500 1001, 1611\n    wait 5\n    wait_children\n"


class _Sv(copybank.CopyBankSurvey):
    """banks given as {number: animation id set}"""
    def __init__(self, banks):
        super().__init__()
        self.banks = banks

    def bank_ids(self, mod, body):
        return self.banks.get(body)


def _gate(tmp, sprite, banks, text=CAST):
    mod = _mod(tmp, sprite, banks, text)
    sv = _Sv(banks)
    return importcore.copy_bank_gate(mod, sv), sv.check_mod(mod)


def test_kurtis_layout_fails(tmp_path):
    # art 922: caster bank 922 is full, the copy lands on 924, a stub
    (ok, why), recs = _gate(tmp_path, 922, {922: FULL, 923: FULL, 924: STUB})
    assert not ok and "anm00924" in why and "1521" in why
    assert {r["status"] for r in recs} == {"broken"}
    assert {r["bank"] for r in recs} == {924}


def test_a_free_digit_passes(tmp_path):
    (ok, why), recs = _gate(tmp_path, 923, {923: FULL, 924: FULL, 925: STUB})
    assert ok, why
    assert recs == []                                  # offset 0: the copy binds the caster's own bank


def test_a_filled_offset_bank_passes(tmp_path):
    (ok, why), recs = _gate(tmp_path, 922, {922: FULL, 923: FULL, 924: FULL})
    assert ok and recs and {r["status"] for r in recs} == {"ok"}


def test_native_layout_passes(tmp_path):
    # base ending in 0 above 2000: the caster binds the +1 companion, the copy binds the same bank
    (ok, why), recs = _gate(tmp_path, 2010, {2010: FULL, 2011: FULL, 2012: STUB})
    assert ok and recs == []


def test_motion_absent_from_both_banks_is_not_this_gates_business(tmp_path):
    (ok, why), recs = _gate(tmp_path, 922, {922: STUB | {1001, 1007}, 924: STUB})
    assert ok
    assert {r["status"] for r in recs} == {"absent"}   # 152 / 1611 are in neither bank: skill_motion_gate's


def test_missing_bank_fails_when_the_caster_has_the_motion(tmp_path):
    (ok, why), recs = _gate(tmp_path, 862, {862: FULL})
    assert not ok and "anm00864" in why


def test_copies_of_other_units_and_rebound_slots(tmp_path):
    text = ("    cmd_6410 1000, 3600\n    cmd_6510 1000, 152, 20\n"                  # copy of the target: unbound
            "    cmd_6410 1001, 1256\n    cmd_6402 1001, 9100\n    cmd_6510 1001, 152, 0\n"    # own sprite after the copy
            "    wait 5\n    wait_children\n")
    (ok, why), recs = _gate(tmp_path, 922, {922: FULL, 924: STUB}, text)
    assert ok, why
    st = sorted(r["status"] for r in recs)
    assert st == ["ok", "unbound"]


def test_copy_of_a_copy_follows_the_binding(tmp_path):
    # the first copy is bound to 924 (anm id 924, digit 4 -> offset 0): the second copy requests 922 + 0
    text = "    cmd_6410 1000, 1256\n    cmd_6410 1001, 1000\n    cmd_6510 1001, 152, 0\n    wait 5\n    wait_children\n"
    (ok, why), recs = _gate(tmp_path, 922, {922: FULL, 924: STUB}, text)
    by = {r["dest"]: r for r in recs}
    assert by[1001]["bank"] == 922 and by[1001]["status"] == "ok"


# --- the packs themselves (skipped where the install or the stage is not on this machine)
INSTALLED = Path(os.environ.get("D5_INSTALLED_MODS", "/Volumes/Data/Projects/D5/Local/Installed D5ModKit/mods"))


@pytest.mark.skipif(not (INSTALLED / "D4_Unique_190").is_dir(), reason="installed packs not present")
def test_installed_kurtis_and_maderas_fail():
    sv = copybank.CopyBankSurvey(skill_roots=[INSTALLED / "D4_Unique_190", INSTALLED / "D1C_Unique_2550"])
    ok, why = importcore.copy_bank_gate(INSTALLED / "D4_Unique_190", sv)
    assert not ok and "anm00924" in why
    ok, why = importcore.copy_bank_gate(INSTALLED / "D1C_Unique_2550", sv)
    assert not ok and "anm00864" in why and "1611" in why


@pytest.mark.skipif(not (INSTALLED / "D1C_Unique_3050").is_dir(), reason="installed packs not present")
def test_installed_packs_with_full_plus_one_banks_pass():
    sv = copybank.CopyBankSurvey()
    for name in ("D1C_Unique_3050", "D1C_Unique_3130", "D1C_Unique_2903", "DD2_Unique_941"):
        ok, why = importcore.copy_bank_gate(INSTALLED / name, sv)
        assert ok, (name, why)


def test_preview_binds_the_copy_to_the_bank_the_game_picks():
    """the kit's scene simulator (the skill preview) drew a copy with the caster's bank; the game binds B + 1 / 2"""
    from types import SimpleNamespace
    import numpy as np
    from d5lib import stage
    assert stage.copy_sprite(922) == 924 and stage.copy_sprite(923) == 923 and stage.copy_sprite(2011) == 2011
    assert stage.copy_sprite(17051) == 17051 and stage.copy_sprite(None) is None
    src = SimpleNamespace(sprite=922, palette=0, dir=np.zeros(3))
    made = {}

    class St:
        actors = {1256: src}

        def actor(self, k):
            made[k] = SimpleNamespace()
            return made[k]
    stage._h_copy(St(), [1000, 1256], 0, 0)
    assert made[1000].sprite == 924 and made[1000].copy == 1256
