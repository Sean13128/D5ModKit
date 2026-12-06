"""The status panel says which files keep the mods "not in the game yet", and a finished Install & Play starts the
game instead of asking to install again (d5gui.status)."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QObject, pyqtSignal          # noqa: E402
from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from d5gui import status                              # noqa: E402

APP = QApplication.instance() or QApplication([])


class FakeWs(QObject):
    file_changed = pyqtSignal(str)
    mods_changed = pyqtSignal()
    log_message = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.state, self.pending_changes, self.logs = "pending", [("A/patches/db/char.dat.json", "changed")], []
        self.launch_game = Mock()
        self.mods = SimpleNamespace(load_order=lambda: ["A"])
        self.installer = SimpleNamespace(pending_recovery=lambda: [])

    def install_state(self):
        if isinstance(self.state, Exception):
            raise self.state
        return self.state

    def is_game_running(self):
        return False

    def describe_changes(self, changes, limit=4):
        return "; ".join(f"Mod {k} ({kind})" for k, kind in changes[:limit])

    def log(self, msg):
        self.logs.append(msg)


class StatusPendingTests(unittest.TestCase):
    def setUp(self):
        self.ws = FakeWs()
        self.st = status.GameStatus(self.ws, None)
        self.st._timer.stop()

    def test_pending_names_the_files_once(self):
        self.assertIn("Mod A/patches/db/char.dat.json (changed)", self.st.view()[2])
        said = [l for l in self.ws.logs if "Not in the game yet" in l]
        self.assertEqual(len(said), 1)
        self.st.refresh()
        self.assertEqual(len([l for l in self.ws.logs if "Not in the game yet" in l]), 1)

    def test_check_error_is_shown_and_logged(self):
        self.ws.state = OSError("disk went away")
        self.st.refresh()
        self.assertEqual(self.st.state, "pending")
        self.assertIn("disk went away", self.st.view()[2])
        self.assertTrue(any("could not check" in l and "disk went away" in l for l in self.ws.logs))

    def test_play_after_install_does_not_ask_again(self):
        with patch.object(QMessageBox, "question") as ask:
            self.st.play(just_installed=True)
        ask.assert_not_called()
        self.ws.launch_game.assert_called_once()

    def test_play_button_still_asks_when_pending(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel) as ask:
            self.st.play(False)                        # a button's clicked(bool)
        ask.assert_called_once()
        self.ws.launch_game.assert_not_called()


if __name__ == "__main__":
    unittest.main()
