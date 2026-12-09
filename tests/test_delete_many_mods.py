"""Home › Delete mod deletes every selected mod after one question (Discord 2026-12-09, Tec: "delete multiple mods
at once").  The saves are checked once for all of them, and mods deleted together don't guard each other's quests."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QMessageBox

from d5gui import savecleanup
from d5gui.pages import home

app = QApplication.instance() or QApplication([])


class Sig:
    def __init__(self):
        self.n = 0

    def emit(self, *a):
        self.n += 1


class Mod:
    def __init__(self, i):
        self.id, self.name = i, f"Mod {i}"


class Mods:
    def __init__(self, d):
        self.mods_dir, self.deleted = d, []

    def delete(self, i):
        self.deleted.append(i)


class WS:
    def __init__(self, d, active):
        self.mods, self.active_mod, self.mods_changed, self.lines = Mods(d), active, Sig(), []

    def set_active_mod(self, m):
        self.active_mod = m

    def log(self, s):
        self.lines.append(s)


class Page:
    delete_mod = home.HomePage.delete_mod

    def __init__(self, ws, mods):
        self.ws, self._mods = ws, mods

    def _mods_to_delete(self):
        return self._mods


def _run(tmp_path, monkeypatch, mods, answer, info):
    asked, offered = [], []
    monkeypatch.setattr(QMessageBox, "question", lambda parent, title, text, *a: asked.append(text) or answer)
    monkeypatch.setattr(savecleanup, "mod_info", lambda ws, m: info[m.id])
    monkeypatch.setattr(savecleanup, "offer", lambda *a, **k: offered.append((a, k)))
    ws = WS(str(tmp_path), mods[0])
    Page(ws, mods).delete_mod()
    return ws, asked, offered


def test_several_selected_mods_go_after_one_question(tmp_path, monkeypatch):
    mods = [Mod("a"), Mod("b"), Mod("c")]
    info = {"a": {"classes": {600: "A"}, "outfits": {}, "quests": {}, "guard": {7: {700}}},
            "b": {"classes": {700: "B"}, "outfits": {471: 600}, "quests": {7: "B joins"}, "guard": {}},
            "c": {"classes": {}, "outfits": {}, "quests": {}, "guard": {}}}
    ws, asked, offered = _run(tmp_path, monkeypatch, mods, QMessageBox.StandardButton.Yes, info)
    assert len(asked) == 1 and "these 3 mods" in asked[0] and "Mod b" in asked[0]
    assert ws.mods.deleted == ["a", "b", "c"] and ws.active_mod is None and ws.mods_changed.n == 1
    (args, kw), = offered
    assert args[3] == {600: "A", 700: "B"} and args[4] == {471: 600}
    assert not kw.get("guard")          # 700 is deleted too: it guards nothing


def test_no_means_nothing_is_deleted(tmp_path, monkeypatch):
    mods = [Mod("a"), Mod("b")]
    info = {m.id: {} for m in mods}
    ws, asked, offered = _run(tmp_path, monkeypatch, mods, QMessageBox.StandardButton.No, info)
    assert ws.mods.deleted == [] and not offered


def test_one_mod_keeps_the_old_question(tmp_path, monkeypatch):
    ws, asked, _ = _run(tmp_path, monkeypatch, [Mod("a")], QMessageBox.StandardButton.Yes,
                        {"a": {"classes": {}, "outfits": {}, "quests": {}}})
    assert asked == ["Permanently delete the mod 'Mod a' and all its files?"] and ws.mods.deleted == ["a"]
