"""Bank staging on temporary numbered-save copies only (synthetic roster records)."""

import json
import os
import struct
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from d5lib import savegame
from d5lib.bankstage import stage
from test_unitbank import FakeSave


BASE = 150
OUTFIT = 151
ROW = {
    "id": BASE,
    "quest": 8001,
    "slot": 150,
    "name": "Imported",
    "source": "D1C",
    "pack": "D1C_Imported",
    "outfits": [OUTFIT],
    "aliases": ["Alternate look"],
    "level": 100,
}
INSTALLED = {BASE: "Imported", OUTFIT: "Imported alternate", 10: "Killia"}
VANILLA = {10: "Killia"}
SKILLS = list(range(1, 1201))


def write_save(path, units=(), *, quest_done=True, uid=100, army=None, reserve=0):
    fake = FakeSave(
        slots=list(units),
        army=len(units) if army is None else army,
        reserve=reserve,
        uid=uid,
    )
    if quest_done:
        fake.state[savegame.QUEST_COMPLETED + ROW["slot"]] = 1
    target = savegame.Save.__new__(savegame.Save)
    target.path = str(path)
    target.header = bytearray(savegame.MAGIC.ljust(savegame.HEADER, b"\0"))
    target.state = fake.state
    target.write()
    return path


def unit(slot=0, cls=BASE, serial=7, name="Imported"):
    return slot, {"name": name, "cls": cls, "level": 88, "serial": serial}


def test_deposit_and_withdrawal_round_trip_in_temporary_saves(tmp_path):
    source = write_save(
        tmp_path / "source.sav", [unit(1), unit(0, 10, 1, "Killia")], uid=20
    )
    data = stage(source, ROW, 7, None, INSTALLED, VANILLA, SKILLS)
    after_deposit = savegame.Save(str(source))
    assert after_deposit.army_count == 1
    assert json.loads(data)["units"][0]["class"] == BASE
    assert not list(tmp_path.glob(".d5bank-stage-*"))

    target = write_save(tmp_path / "target.sav", [unit(0, 10, 1, "Killia")], uid=12)
    assert stage(target, ROW, 0, data, INSTALLED, VANILLA, SKILLS) is None
    after_withdrawal = savegame.Save(str(target))
    assert after_withdrawal.army_count == 2
    restored = after_withdrawal.army()[1]
    assert (restored.cls, restored.name, restored.serial) == (BASE, "Imported", 13)
    assert not list(tmp_path.glob(".d5bank-stage-*"))


def test_refuses_incomplete_quest_and_wrong_or_stale_serial(tmp_path):
    incomplete = write_save(tmp_path / "incomplete.sav", [unit()], quest_done=False)
    with pytest.raises(Exception, match="not completed"):
        stage(incomplete, ROW, 7, None, INSTALLED, VANILLA, SKILLS)

    stale = write_save(tmp_path / "stale.sav", [unit(1), unit(0, 10, 1, "Killia")])
    with pytest.raises(Exception, match="does not identify"):
        stage(stale, ROW, 8, None, INSTALLED, VANILLA, SKILLS)


def test_refuses_outfit_duplicate_for_deposit_and_withdrawal(tmp_path):
    outfit_save = write_save(
        tmp_path / "outfit.sav",
        [unit(1, OUTFIT, 8, "Imported alternate"), unit(0, 10, 1, "Killia")],
    )
    data = stage(outfit_save, ROW, 8, None, INSTALLED, VANILLA, SKILLS)
    assert json.loads(data)["units"][0]["class"] == OUTFIT

    restore = write_save(tmp_path / "restore.sav", [unit(0, 10, 1, "Killia")])
    assert stage(restore, ROW, 0, data, INSTALLED, VANILLA, SKILLS) is None
    assert savegame.Save(str(restore)).army()[1].cls == OUTFIT

    mixed = write_save(tmp_path / "mixed.sav", [unit(0, BASE, 7), unit(1, OUTFIT, 8)])
    with pytest.raises(Exception, match="expected one representative"):
        stage(mixed, ROW, 7, None, INSTALLED, VANILLA, SKILLS)


def test_refuses_duplicate_base_and_wrong_bank_identity(tmp_path):
    duplicate = write_save(
        tmp_path / "duplicate.sav", [unit(0, BASE, 7), unit(1, BASE, 8)]
    )
    with pytest.raises(Exception, match="expected one representative"):
        stage(duplicate, ROW, 7, None, INSTALLED, VANILLA, SKILLS)

    source = write_save(tmp_path / "source.sav", [unit(1), unit(0, 10, 1, "Killia")])
    data = stage(source, ROW, 7, None, INSTALLED, VANILLA, SKILLS)
    doc = json.loads(data)
    record = bytearray(bytes.fromhex(doc["units"][0]["record"]))
    struct.pack_into("<I", record, savegame.U_CLASS, 152)
    doc["units"][0].update({"class": 152, "record": record.hex()})
    wrong = write_save(tmp_path / "wrong.sav", [unit(0, 10, 1, "Killia")])
    with pytest.raises(Exception, match="catalogue identity"):
        stage(wrong, ROW, 0, json.dumps(doc).encode(), INSTALLED, VANILLA, SKILLS)


def test_refuses_unusable_sidecar_without_changing_copy(tmp_path):
    path = write_save(tmp_path / "sidecar.sav", [unit(1), unit(0, 10, 1, "Killia")])
    before = path.read_bytes()
    (tmp_path / "sidecar.sav.d5learn.json").write_text("{broken")
    with pytest.raises(Exception, match="sidecar is unusable"):
        stage(path, ROW, 7, None, INSTALLED, VANILLA, SKILLS)
    assert path.read_bytes() == before


def test_refuses_reserve_and_last_army_member(tmp_path):
    reserve = write_save(tmp_path / "reserve.sav", [unit(127)], army=0, reserve=1)
    with pytest.raises(Exception, match="reserve cannot be deposited"):
        stage(reserve, ROW, 7, None, INSTALLED, VANILLA, SKILLS)

    last = write_save(tmp_path / "last.sav", [unit()])
    with pytest.raises(Exception, match="last army member"):
        stage(last, ROW, 7, None, INSTALLED, VANILLA, SKILLS)
