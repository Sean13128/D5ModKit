"""OUTFITVOICE1: Outfits › Own values › "Own voice" (outfits.json `own_voice` + the outfit row's voice_id)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtWidgets import QApplication  # noqa: E402

from d5lib import outfits  # noqa: E402
from d5gui import outfitown  # noqa: E402

FIELDS = [f for _l, fs in outfits.OWN_GROUPS.values() for f in fs]


class Row(dict):
    def set(self, k, v):
        self[k] = v


def _row(cid, voice):
    r = Row({f: 0 for f in FIELDS})
    r.update(id=cid, voice_id=voice)
    return r


class Svc:
    def __init__(self, rows):
        self.rows = rows

    def table(self, name):
        return type("T", (), {"rows": self.rows})()

    def ref_choices(self, member):
        return [(0, "None")]

    def ref_tooltips(self, member):
        return {}


class Mod:
    """outfits.json and char.dat.json of one outfit pack, in memory"""

    def __init__(self, own_voice=None, row_voice=10):
        self.files = {"outfits.json": {"pairs": [[10, 473]]},
                      "char.dat.json": {"table": "char.dat", "added": [{"id": 473, "voice_id": row_voice}]}}
        if own_voice is not None:
            self.files["outfits.json"]["own_voice"] = own_voice

    def load_patch(self, kind, name):
        return self.files.get(name)

    def save_patch(self, kind, name, data):
        if data in (None, {}, []):
            self.files.pop(name, None)
        else:
            self.files[name] = data


class Voices:
    """the VoiceService the dialog lists voices from"""
    played = []

    def refresh_choices(self):
        return [(10, "Killia"), (510, "Laharl"), (7236, "custom voice (DRPG Outfits Killia)")]

    def bank(self, lang="EN"):
        return type("B", (), {"lines_in": lambda self, s: [s * 10 + 1, s * 10 + 2]})()

    def play_line(self, line):
        self.played.append(line)


APP = QApplication.instance() or QApplication([])


def make(mod, rows=None):
    rows = rows or [_row(10, 10), _row(473, mod.files["char.dat.json"]["added"][0]["voice_id"])]
    return outfitown.OwnFieldsDialog(Svc(rows), mod, 10, 473, "Killia", "Awakened", voices=Voices()), rows


@pytest.fixture(autouse=True)
def names(monkeypatch):
    monkeypatch.setattr(outfitown, "char_names", lambda svc: {10: "Killia", 473: "Killia (Awakened)"})


def test_unticked_by_default_shows_the_characters_voice_and_saves_nothing():
    mod = Mod()
    dlg, _ = make(mod)
    assert not dlg.voice_box.isChecked()
    assert dlg.voice_combo.value() == 10 and dlg.voice_value() is None
    assert dlg.save_voice() == ""
    assert "own_voice" not in mod.files["outfits.json"]


def test_ticking_declares_the_outfit_and_writes_its_row():
    mod = Mod()
    dlg, rows = make(mod)
    dlg.voice_box.setChecked(True)
    dlg.voice_combo.set_value(510)
    dlg.save()
    assert mod.files["outfits.json"]["own_voice"] == [473]
    assert mod.files["char.dat.json"]["added"][0]["voice_id"] == 510
    assert rows[1]["voice_id"] == 510                     # the editors' view of the row agrees
    assert dlg.voice_saved == "own voice 510"
    assert outfitown.summary(mod, 473).startswith("own voice")


def test_a_declared_outfit_opens_ticked_on_its_own_voice_and_unticking_follows_again():
    mod = Mod(own_voice=[473], row_voice=7236)
    dlg, _ = make(mod)
    assert dlg.voice_box.isChecked() and dlg.voice_combo.value() == 7236
    assert dlg.save_voice() == ""                          # unchanged: nothing written
    dlg.voice_box.setChecked(False)
    assert dlg.save_voice() == "voice follows the character"
    assert "own_voice" not in mod.files["outfits.json"]


def test_hear_plays_a_battle_line_of_the_chosen_voice():
    mod = Mod()
    dlg, _ = make(mod)
    Voices.played.clear()
    dlg.voice_combo.set_value(510)
    dlg._hear()
    assert Voices.played and Voices.played[0] // 10 == 5100      # voice set of kind 0, voice 510


def test_own_values_still_independent_of_the_voice():
    mod = Mod()
    dlg, _ = make(mod)
    dlg.voice_box.setChecked(True)
    assert dlg.values() == {}                              # the voice is not an own_fields group


def test_set_own_voice_id_refuses_a_slot_of_another_pack_and_a_reserved_row_without_files():
    mod = Mod()
    with pytest.raises(ValueError):
        outfits.set_own_voice_id(mod, 999, 510)
    mod.files["char.dat.json"]["added"] = []
    with pytest.raises(ValueError):
        outfits.set_own_voice_id(mod, 473, 510)
