"""CHESTQUEST2A: the Quests page's "Obtain an item" objective (Quest.dat cond_type 2).

Offline checks on synthetic tables (the real schemas, no game data): set_objective / objective_of for an item
goal, the chest drop hint used by the picker, questcheck.problems for item goals of switched-off mods, and the
ObjectiveWidget / ObjectiveDialog headless (offscreen Qt).
"""
import os

import pytest

from d5lib import database, questcheck

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _table(name, rows):
    schema = database.get_schema(name)
    t = database.Table(name, schema)
    t.header = database._read_header(schema, bytes(schema.header_size))
    for vals in rows:
        r = t.new_row()
        for k, v in vals.items():
            r.set(k, v)
        t.rows.append(r)
    return t


def _quest(qid, **kv):
    row = {"id": qid, "name_EN": f"Quest {qid}", "quest_kind": 0, "cond_type": 2, "cond_target1": 101,
           "cond_count1": 1, "reward_type": 5, "reward_value": 777}
    row.update(kv)
    return row


def _item(iid, name="Thing", category=1, group=1, rank=1, dlc=100):
    return {"id": iid, "name_EN": name, "category": category, "item_group": group, "rank": rank,
            "dlc_pct_456": dlc, "not_in_shop": 0}


ITEM_ROWS = [
    _item(101, "Thimble", 1, 1, 1),
    _item(102, "Rubber Gloves", 1, 1, 20),
    _item(103, "Too High", 1, 1, 45),
    _item(104, "Special Group", 1, 2, 1),
    _item(105, "Locked", 1, 1, 1, dlc=200),
    _item(1301, "Wrinkly Clothes", 10, 8, 1),
    _item(2201, "Mr. Gency Exit", 22, 10, 3),
]


# ------------------------------------------------------------------------------------------------ table fields
def test_set_objective_item_writes_type_target_count_and_clears_the_rest():
    t = _table("Quest.dat", [_quest(500, cond_type=4, cond_target1=101, cond_target2=5, cond_count2=2,
                                    cond_option=5, cond_option_value=3, cond_label1_EN="old", cond_label2_EN="old")])
    row = t.rows[0]
    questcheck.set_objective(row, {"type": questcheck.OBTAIN_ITEM, "target": 101, "count": 2})
    assert int(row["cond_type"]) == 2
    assert int(row["cond_target1"]) == 101
    assert int(row["cond_count1"]) == 2
    assert int(row["cond_target2"]) == 0 and int(row["cond_target3"]) == 0
    assert int(row["cond_count2"]) == 0 and int(row["cond_count3"]) == 0
    assert int(row["cond_option"]) == 0 and int(row["cond_option_value"]) == 0
    assert all(row[f] == "" for f in row.keys() if f.startswith("cond_label"))
    assert questcheck.objective_of(row) == {"type": 2, "target": 101, "count": 2}


def test_objective_of_carries_a_nonzero_option_only():
    t = _table("Quest.dat", [
        _quest(1, cond_option=0), _quest(2, cond_type=2, cond_target1=20, cond_option=5),
        _quest(3, cond_type=2, cond_target1=-1, cond_count1=3),
    ])
    assert questcheck.objective_of(t.rows[0]) == {"type": 2, "target": 101, "count": 1}
    assert questcheck.objective_of(t.rows[1]) == {"type": 2, "target": 20, "count": 1, "option": 5}
    assert questcheck.objective_of(t.rows[2]) == {"type": 2, "target": -1, "count": 3}


# ------------------------------------------------------------------------------------------------ chest hint
def test_chest_drop_info_counts_the_candidates_of_the_items_category():
    items = _table("item.dat", ITEM_ROWS)
    assert questcheck.chest_drop_info(items, 101) == {"category": 1, "droppable": True, "candidates": 2}
    assert questcheck.chest_drop_info(items, 1301) == {"category": 10, "droppable": True, "candidates": 1}
    assert questcheck.chest_drop_info(items, 2201) == {"category": 22, "droppable": False, "candidates": 0}
    # a row in a rolled category can still be undroppable: excluded group, rank above the cap, locked, id 2041
    for iid in (103, 104, 105):
        assert questcheck.chest_drop_info(items, iid)["droppable"] is False
    assert questcheck.chest_drop_info(items, 9999) is None


def test_id_2041_is_never_a_chest_candidate():
    items = _table("item.dat", [_item(101, "Thimble", 1, 1, 1), _item(2041, "Special", 1, 1, 1)])
    info = questcheck.chest_drop_info(items, 2041)
    assert info["droppable"] is False and info["candidates"] == 1


# ------------------------------------------------------------------------------------------------ install check
class _FS:
    def __init__(self, members):
        self.members = members

    def read(self, name):
        return self.members[name]

    def list_members(self, archive):
        return []


class _Mod:
    def __init__(self, mid, name=None, patches=None):
        self.id = mid
        self.name = name or mid
        self.patches = patches or {}

    def load_patch(self, handler, name, default=None):
        return self.patches.get(name, default)

    def list_files(self):
        return []


def _fs(quests, char_rows=None, item_rows=None):
    char_rows = char_rows if char_rows is not None else [{"id": 777, "name_EN": "Hero"}]
    item_rows = item_rows if item_rows is not None else [_item(101, "Thimble")]
    return _FS({
        "Database/Database_0.dat/Quest.dat": _table("Quest.dat", quests).to_bytes(),
        "Database/Database_0.dat/char.dat": _table("char.dat", char_rows).to_bytes(),
        "Database/Database_0.dat/item.dat": _table("item.dat", item_rows).to_bytes(),
        "Database/Database_0.dat/dungeon.dat": _table("dungeon.dat", []).to_bytes(),
    })


def _mod_with_quest(mid, name, *quests):
    return _Mod(mid, name, {"Quest.dat.json": {"added": list(quests)}})


def _mod_with_item(mid, name, *items):
    return _Mod(mid, name, {"item.dat.json": {"added": list(items)}})


def test_item_objective_of_a_vanilla_item_is_fine():
    mod = _mod_with_quest("Q1", "Quests", _quest(500, cond_target1=101))
    assert questcheck.problems(_fs([]), [mod], [mod]) == []


def test_item_objective_of_an_item_only_a_switched_off_mod_adds_is_reported():
    mod = _mod_with_quest("Q1", "Quests", _quest(500, cond_target1=999))
    off = _mod_with_item("Items", "Item Pack", _item(999, "Mod Blade"))
    out = questcheck.problems(_fs([]), [mod], [mod, off])
    assert len(out) == 1
    p = out[0]
    assert p["quest"] == 500 and p["item"] == 999 and p["mod"] is off and p["who"] == "Hero"
    assert "Item Pack" in p["text"] and "switched off" in p["text"]


def test_item_objective_of_an_item_no_mod_has_is_reported():
    mod = _mod_with_quest("Q1", "Quests", _quest(500, cond_target1=998))
    out = questcheck.problems(_fs([]), [mod], [mod])
    assert len(out) == 1
    assert out[0]["item"] == 998 and out[0]["mod"] is None and "can't be finished" in out[0]["text"]


def test_item_objective_is_fine_when_an_enabled_mod_adds_the_item():
    mod = _mod_with_quest("Q1", "Quests", _quest(500, cond_target1=999))
    on = _mod_with_item("Items", "Item Pack", _item(999, "Mod Blade"))
    assert questcheck.problems(_fs([]), [mod, on], [mod, on]) == []


def test_category_item_objective_and_any_item_are_not_checked_as_an_id():
    mod = _mod_with_quest("Q1", "Quests", _quest(500, cond_target1=20, cond_option=5),
                          _quest(501, cond_target1=-1, cond_count1=3))
    assert questcheck.problems(_fs([]), [mod], [mod]) == []


def test_stage_objectives_are_still_checked():
    mod = _mod_with_quest("Q1", "Quests", _quest(500, cond_type=4, cond_target1=123))
    out = questcheck.problems(_fs([]), [mod], [mod])
    assert len(out) == 1
    assert out[0]["quest"] == 500 and out[0]["map"] == 123 and out[0]["mod"] is None


# ------------------------------------------------------------------------------------------------ picker (Qt)
class _Svc:
    def __init__(self, items, dungeons):
        self._t = {"item.dat": items, "dungeon.dat": dungeons, "char.dat": _table("char.dat", [])}

    def table(self, member):
        return self._t[member]

    def vanilla(self, member):
        return _table(member, [])


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def svc():
    return _Svc(_table("item.dat", ITEM_ROWS), _table("dungeon.dat", []))


def test_widget_makes_an_item_objective(qapp, svc):
    from d5gui.questgoal import ObjectiveWidget
    w = ObjectiveWidget(svc)
    k = w.goal.findData(questcheck.OBTAIN_ITEM)
    assert k >= 0
    w.goal.setCurrentIndex(k)
    assert w.item_row.isVisibleTo(w)
    assert not w.stage.isVisibleTo(w) and not w.defeat_row.isVisibleTo(w)
    w.item.setCurrentIndex(w.item.findData(101))
    w.item_count.setValue(2)
    assert w.cond() == {"type": 2, "target": 101, "count": 2}
    assert w.hint.isVisibleTo(w)
    assert "1 in 2" in w.hint.text()               # two candidates in category 1 (101, 102)
    w.item.setCurrentIndex(w.item.findData(2201))
    assert "cannot roll" in w.hint.text()


def test_widget_edits_an_existing_item_objective_and_reports_a_change(qapp, svc):
    from d5gui.questgoal import ObjectiveWidget
    old = {"type": 2, "target": 101, "count": 1}
    w = ObjectiveWidget(svc, cond=old)
    assert w.goal.currentData() == 2
    assert w.cond() == old
    assert w.changed_from(old) is False
    w.item_count.setValue(3)
    assert w.changed_from(old) is True
    assert w.cond() == {"type": 2, "target": 101, "count": 3}


def test_widget_keeps_an_item_objective_with_an_option_untouched(qapp, svc):
    from d5gui.questgoal import ObjectiveWidget
    cond = {"type": 2, "target": 20, "count": 1, "option": 5}
    w = ObjectiveWidget(svc, cond=cond)
    assert w.goal.currentData() is None
    assert w.cond() is None
    assert w.changed_from(cond) is False
    assert "option 5" in w.goal.currentText()


def test_widget_shows_an_item_id_the_table_lacks(qapp, svc):
    from d5gui.questgoal import ObjectiveWidget
    cond = {"type": 2, "target": 9998, "count": 1}
    w = ObjectiveWidget(svc, cond=cond)
    w.item.setCurrentIndex(w.item.findData(9998))
    assert w.cond() == cond


def test_dialog_returns_the_new_item_objective(qapp, svc):
    from d5gui.questgoal import ObjectiveDialog
    row = _table("Quest.dat", [_quest(1, cond_type=4, cond_target1=101)]).rows[0]
    dlg = ObjectiveDialog(None, svc, row)
    assert dlg.cond() is None                      # unchanged: stage objective left alone
    dlg.obj.goal.setCurrentIndex(dlg.obj.goal.findData(questcheck.OBTAIN_ITEM))
    dlg.obj.item.setCurrentIndex(dlg.obj.item.findData(1301))
    assert dlg.cond() == {"type": 2, "target": 1301, "count": 1}


def test_widget_objective_round_trips_through_the_quest_table_and_reads_back(qapp, svc):
    from d5gui import questinfo
    from d5gui.questgoal import ObjectiveWidget
    t = _table("Quest.dat", [_quest(500, cond_type=4, cond_target1=101)])
    row = t.rows[0]
    w = ObjectiveWidget(svc)
    w.goal.setCurrentIndex(w.goal.findData(questcheck.OBTAIN_ITEM))
    w.item.setCurrentIndex(w.item.findData(101))
    w.item_count.setValue(2)
    questcheck.set_objective(row, w.cond())
    assert questcheck.objective_of(row) == w.cond()
    assert questinfo.objective(svc, row) == "Obtain 2 × Thimble"
    assert "from the start" in questinfo.describe(svc, row)
