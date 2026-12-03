"""Outfits › Own values: "Copy values from" fills every group with another character's char.dat values."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt6")
from PyQt6.QtWidgets import QApplication  # noqa: E402

from d5lib import database, outfits  # noqa: E402
from d5gui import outfitown  # noqa: E402

FIELDS = [f for _l, fs in outfits.OWN_GROUPS.values() for f in fs]


class Row(dict):
    pass


def _row(cid, k):
    r = Row({f: 0 for f in FIELDS})
    r.update(id=cid, **{f"base_{s}": 10 * k for s in outfitown.STATS}, MOV=k, JMP=k, res_fire=-k,
             mastery_sword=40 * k, mastery_gun=k, evility1=k, evility2=0, overload_id=k, learn1_skill=k,
             learn1_level=5 * k)
    return r


class Svc:
    def __init__(self, rows):
        self.rows = rows

    def table(self, name):
        return type("T", (), {"rows": self.rows})()

    def ref_choices(self, member):
        return [(0, "None"), (1, "Ev one"), (2, "Ev two"), (3, "Ev three")]

    def ref_tooltips(self, member):
        return {}


class Mod:
    def __init__(self):
        self.data = {"pairs": [[10, 470]]}

    def load_patch(self, *a, **k):
        return self.data

    def save_patch(self, kind, name, data):
        self.data = data


APP = QApplication.instance() or QApplication([])


@pytest.fixture
def dlg(monkeypatch):
    rows = [_row(10, 1), _row(470, 1), _row(20, 2)]
    monkeypatch.setattr(outfitown, "char_names", lambda svc: {10: "Killia", 470: "Killia (Awakened)", 20: "Laharl"})
    monkeypatch.setattr(outfits, "_data", lambda mod: mod.data)
    return outfitown.OwnFieldsDialog(Svc(rows), Mod(), 10, 470, "Killia", "Awakened")


def test_nothing_ticked_until_copy(dlg):
    assert dlg.values() == {}
    assert dlg.source.value() == 10


def test_copy_fills_and_ticks_every_group(dlg):
    assert dlg.copy_from(20)
    v = dlg.values()
    assert set(v) == set(outfits.OWN_GROUPS)
    assert v["base_stats"]["base_ATK"] == 20
    assert v["movement"]["MOV"] == 2 and v["resistances"]["res_fire"] == -2
    assert v["evilities"]["evility1"] == 2
    assert v["weapon_mastery"]["mastery_sword"] == 80 and v["weapon_mastery"]["mastery_gun"] == 2
    assert v["overload"] == {"overload_id": 2}
    assert v["skills"]["learn1_skill"] == 2 and v["skills"]["learn1_level"] == 10
    dlg.groups["aptitudes"].setChecked(False)          # unticked: follows the character again
    assert "aptitudes" not in dlg.values()


def test_copy_unknown_character_changes_nothing(dlg):
    assert not dlg.copy_from(999)
    assert dlg.values() == {}
