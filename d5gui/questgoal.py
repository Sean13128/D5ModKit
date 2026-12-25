"""Picking what a quest asks for: clear a stage (one of the game's, or a stage of your own from Stages & Maps),
defeat enemies of a class, or obtain an item (a chest drop can complete it).  Used by the Quests page, the New
character dialog and "How to get this character" on the Characters page (d5lib.questcheck does the table work)."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QComboBox, QCompleter, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
                             QSpinBox, QVBoxLayout, QWidget)

from d5lib import mapfile, questcheck
from .common import type_to_search
from .dbservice import char_names


def _searchable(cb):
    """an editable combo found by typing part of an entry's name"""
    cb.setEditable(True)
    cb.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    cb.completer().setFilterMode(Qt.MatchFlag.MatchContains)
    cb.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
    type_to_search(cb)


class ObjectiveWidget(QWidget):
    """goal (clear a stage / defeat enemies / obtain an item) + its target"""

    EDITABLE = (questcheck.CLEAR_STAGE, questcheck.DEFEAT, questcheck.OBTAIN_ITEM)

    def __init__(self, svc, parent=None, cond=None):
        super().__init__(parent)
        self.svc = svc
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.goal = QComboBox()
        self.goal.addItem("Clear a stage", questcheck.CLEAR_STAGE)
        self.goal.addItem("Defeat enemies of a class", questcheck.DEFEAT)
        self.goal.addItem("Obtain an item", questcheck.OBTAIN_ITEM)
        self.goal.setToolTip("What the player has to do before the quest can be turned in at the Quest shop")
        lay.addWidget(self.goal)
        self.stage = QComboBox()
        try:
            choices = questcheck.stage_choices(svc.table("dungeon.dat"), len(svc.vanilla("dungeon.dat").rows),
                                               mapfile.DungeonRecord)
        except Exception:
            choices = [("Dried Up Wasteland  (map00101)", 101, False)]
        for label, mid, mine in choices:
            self.stage.addItem(label, mid)
            if mine:
                self.stage.setItemData(self.stage.count() - 1, Qt.GlobalColor.cyan, Qt.ItemDataRole.ForegroundRole)
        self.stage.setToolTip("The stage to clear (your own stages from Stages & Maps are listed too; a quest that "
                              "asks for a stage of a mod needs that mod switched on)")
        _searchable(self.stage)
        lay.addWidget(self.stage)
        row = QWidget()
        hl = QHBoxLayout(row)
        hl.setContentsMargins(0, 0, 0, 0)
        self.count = QSpinBox()
        self.count.setRange(1, 999)
        self.count.setValue(5)
        self.klass = QComboBox()
        self.klass.addItem("any enemy", -1)
        try:
            for cid, name in sorted(char_names(svc).items()):
                if cid < 5000:
                    self.klass.addItem(f"{name}  ({cid})", cid)
        except Exception:
            pass
        _searchable(self.klass)
        hl.addWidget(self.count)
        hl.addWidget(QLabel("×"))
        hl.addWidget(self.klass, 1)
        self.defeat_row = row
        lay.addWidget(row)
        irow = QWidget()
        il = QHBoxLayout(irow)
        il.setContentsMargins(0, 0, 0, 0)
        self.item_count = QSpinBox()
        self.item_count.setRange(1, 999)
        self.item_count.setValue(1)
        self.item = QComboBox()
        self._item_table = None
        try:
            self._item_table = svc.table("item.dat")
            for r in sorted(self._item_table.rows, key=lambda r: int(r["id"])):
                iid = int(r["id"])
                self.item.addItem(f"{r['name_EN'] or f'item {iid}'}  ({iid})", iid)
        except Exception:
            pass
        _searchable(self.item)
        self.item.setToolTip("The item the player has to hold in the bag (a chest drop adds it to the bag, so the "
                             "quest can then be turned in at the Quest shop)")
        il.addWidget(self.item_count)
        il.addWidget(QLabel("×"))
        il.addWidget(self.item, 1)
        self.item_row = irow
        lay.addWidget(irow)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setObjectName("muted")
        lay.addWidget(self.hint)
        self.goal.currentIndexChanged.connect(self._goal_changed)
        self.item.currentIndexChanged.connect(self._item_hint)
        self._goal_changed()
        if cond:
            self.set_cond(cond)

    def _goal_changed(self, *_):
        goal = self.goal.currentData()
        self.stage.setVisible(goal == questcheck.CLEAR_STAGE)
        self.defeat_row.setVisible(goal == questcheck.DEFEAT)
        self.item_row.setVisible(goal == questcheck.OBTAIN_ITEM)
        self._item_hint()

    def _item_hint(self, *_):
        if self.goal.currentData() != questcheck.OBTAIN_ITEM:
            self.hint.setText("")
            self.hint.setVisible(False)
            return
        iid = self.item.currentData()
        text = ("The quest is offered from the start unless you set 'Needs the flag' under 'When it shows'. "
                "The item is only held, not taken (the bag, not the warehouse).")
        if self._item_table is not None and iid is not None:
            info = questcheck.chest_drop_info(self._item_table, iid)
            if info is None:
                text += " That item is not in item.dat."
            elif info["droppable"]:
                text += (f" Chests roll category {info['category']} and pick one of its {info['candidates']} "
                         f"candidate items at random: about 1 in {info['candidates']} when a chest rolls that "
                         f"category.")
            else:
                text += (" Chests cannot roll this item (its category or group is not in the chest roll, or its "
                         "rank is too high): the player has to get it another way.")
        self.hint.setText(text)
        self.hint.setVisible(True)

    def cond(self):
        goal = self.goal.currentData()
        if goal == questcheck.CLEAR_STAGE:
            return {"type": questcheck.CLEAR_STAGE, "target": int(self.stage.currentData() or 101), "count": 1}
        if goal == questcheck.DEFEAT:
            return {"type": questcheck.DEFEAT, "target": int(self.klass.currentData()), "count": self.count.value()}
        if goal == questcheck.OBTAIN_ITEM:
            return {"type": questcheck.OBTAIN_ITEM, "target": int(self.item.currentData()),
                    "count": self.item_count.value()}
        return None

    def set_cond(self, cond):
        t = int(cond.get("type", questcheck.CLEAR_STAGE))
        opt = int(cond.get("option", 0))
        if t == questcheck.CLEAR_STAGE:
            self.goal.setCurrentIndex(0)
            k = self.stage.findData(int(cond.get("target", 101)))
            if k < 0:
                self.stage.addItem(f"map{int(cond.get('target', 0)):05d}", int(cond.get("target", 0)))
                k = self.stage.count() - 1
            self.stage.setCurrentIndex(k)
        elif t == questcheck.DEFEAT:
            self.goal.setCurrentIndex(1)
            k = self.klass.findData(int(cond.get("target", -1)))
            self.klass.setCurrentIndex(max(0, k))
            self.count.setValue(max(1, int(cond.get("count", 1))))
        elif t == questcheck.OBTAIN_ITEM and opt == 0:
            self.goal.setCurrentIndex(2)
            tid = int(cond.get("target", -1))
            k = self.item.findData(tid)
            if k < 0:
                label = "(any item)" if tid < 0 else f"item {tid}"
                self.item.addItem(label, tid)
                k = self.item.count() - 1
            self.item.setCurrentIndex(k)
            self.item_count.setValue(max(1, int(cond.get("count", 1))))
        else:                       # another kind (category / level / rarity item goals, levels...): kept as is
            label = f"(objective type {t}" + (f", option {opt}" if opt else "") + ": kept)"
            self.goal.addItem(label, None)
            self.goal.setCurrentIndex(self.goal.count() - 1)
            self.stage.hide()
            self.defeat_row.hide()
            self.item_row.hide()
            self.hint.hide()
        self._goal_changed()

    def changed_from(self, cond):
        return self.goal.currentData() in self.EDITABLE and self.cond() != cond


class ObjectiveDialog(QDialog):
    def __init__(self, parent, svc, row, title="What the quest asks for"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(460, 240)
        f = QFormLayout(self)
        f.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        intro = QLabel(f"Quest <b>“{row['name_EN']}”</b>: the player has to…")
        intro.setWordWrap(True)
        f.addRow(intro)
        self.cond0 = questcheck.objective_of(row)
        self.obj = ObjectiveWidget(svc, self, self.cond0)
        f.addRow(self.obj)
        note = QLabel("A stage or item of one of your mods: that mod has to be switched on when you install, or the "
                      "quest can't be finished (Home warns you).")
        note.setWordWrap(True)
        note.setObjectName("muted")
        f.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def cond(self):
        return self.obj.cond() if self.obj.changed_from(self.cond0) else None
