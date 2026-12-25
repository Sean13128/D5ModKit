import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtCore import QEvent


def _key(k):
    return QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier)


def test_stage_keys():
    from d5gui import stage3d

    class Fake:
        calls = []
        key_pressed = type("S", (), {"emit": lambda self, e: None})()
        zoom = lambda self, f, at=None: self.calls.append(("zoom", f))
        orbit = lambda self, dx, dy: self.calls.append(("orbit", dx, dy))

    f = Fake()
    stage3d.Stage3DView.keyPressEvent(f, _key(Qt.Key.Key_Plus))
    stage3d.Stage3DView.keyPressEvent(f, _key(Qt.Key.Key_Minus))
    stage3d.Stage3DView.keyPressEvent(f, _key(Qt.Key.Key_Left))
    assert f.calls[0][1] < 1 < f.calls[1][1]
    assert f.calls[2] == ("orbit", -25, 0)
