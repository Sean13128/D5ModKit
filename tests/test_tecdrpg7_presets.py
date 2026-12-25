"""TECDRPG7: the part-following extra colours work on a NumPy that refuses float() of a 1-element array, and a failure there is never silent:
tools stop, the kit's window keeps the work and says so.  No game data."""
import os
import sys
import types
from pathlib import Path

import numpy as np
import pytest

from d5lib import colorvariants as cv, outfits, recolor, sprites

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT / "tools"))


def test_ramp_transfer_returns_the_parts_new_colour():
    b0 = np.array([[30.0, 40.0, 10.0], [60.0, 50.0, 12.0], [85.0, 20.0, 6.0]])
    bk = np.array([[30.0, 5.0, -40.0], [60.0, 6.0, -50.0], [85.0, 2.0, -20.0]])
    out = recolor.ramp_transfer(b0[1], b0, bk, np.array([1.0, 30.0, 1.0]))
    assert out.shape == (3,) and abs(out[0] - 60) < 3 and out[2] < -35           # red part -> blue, lightness kept


def test_ramp_transfer_same_numbers_as_the_scalar_formula():
    rng = np.random.default_rng(1)
    for _ in range(50):
        c = rng.uniform(-60, 60, 3) + [60, 0, 0]
        b0 = rng.uniform(-60, 60, (5, 3)) + [60, 0, 0]
        same = recolor.ramp_transfer(c, b0, b0, None)
        assert np.all(np.isfinite(same)) and same[0] == pytest.approx(min(100, max(0, c[0])), abs=1e-9)


@pytest.fixture
def broken(monkeypatch):
    """derive_parts whose part-following method fails; the hue matching gives nothing"""
    def fail(*a, **k):
        raise TypeError("only 0-dimensional arrays can be converted to Python scalars")
    monkeypatch.setattr(recolor, "derive", fail)
    monkeypatch.setattr(sprites, "preview_file", lambda fs, a: a)
    monkeypatch.setattr(cv.anm, "get_palette", lambda s, v: np.zeros((256, 4), np.uint8))
    used = []
    monkeypatch.setattr(cv, "derive_palettes", lambda *a, **k: used.append("hue") or [])
    monkeypatch.setattr(cv, "on_preset_error", None)
    sprite = types.SimpleNamespace(blocks=[types.SimpleNamespace(id=14120)], palettes=[0] * 5)
    return sprite, used


def test_a_failure_stops_a_build_with_the_look_and_the_error(broken):
    sprite, used = broken
    with pytest.raises(cv.PresetError, match=r"anm14120.*TypeError: only 0-dimensional"):
        cv.derive_parts(sprite, sprite, {"entries": {}, "skin_checked": True}, fs=object())
    assert used == []


def test_a_failed_skin_check_stops_a_build_too(broken, monkeypatch):
    sprite, _ = broken
    monkeypatch.setattr(recolor, "refine_skin", lambda *a, **k: 1 / 0)
    with pytest.raises(cv.PresetError, match="skin check.*ZeroDivisionError"):
        cv.derive_parts(sprite, sprite, {"entries": {}}, fs=object())


def test_the_window_keeps_the_work_and_is_told(broken, monkeypatch):
    sprite, used = broken
    told, log, info = [], [], {"entries": {}, "skin_checked": True}
    monkeypatch.setattr(cv, "on_preset_error", told.append)
    assert cv.derive_parts(sprite, sprite, info, fs=object(), log=log.append) is sprite
    assert used == ["hue"] and len(told) == 1 and "anm14120" in told[0]
    assert info["preset_fallback"] == told[0] and "WARNING" in log[0]
    with pytest.raises(cv.PresetError):                                         # a sprite that has presets keeps them
        cv.derive_parts(sprite, sprite, info, fs=object(), strict=True)


def test_a_good_run_clears_the_mark(broken, monkeypatch):
    sprite, used = broken
    monkeypatch.setattr(recolor, "derive", lambda *a, **k: ([], {}))
    info = {"entries": {}, "skin_checked": True, "preset_fallback": "old"}
    cv.derive_parts(sprite, sprite, info, fs=object())
    assert "preset_fallback" not in info and used == []


def test_regenerating_presets_is_strict(monkeypatch):
    seen = {}
    monkeypatch.setattr(outfits, "outfit_sprite", lambda *a: 14120)
    monkeypatch.setattr(outfits, "base_of", lambda *a: 1)
    monkeypatch.setattr(outfits, "_char_tables", lambda *a: (None, types.SimpleNamespace(rows=[{"id": 1, "sprite_id": 710}])))
    monkeypatch.setattr(outfits.sprites, "sprite_vpath", lambda *a: "x")
    monkeypatch.setattr(outfits.anm, "parse", lambda b: "base")
    monkeypatch.setattr(outfits.anm, "load", lambda b: "bank")
    monkeypatch.setattr(outfits, "_load_parts", lambda *a: {"entries": {"1": {}}})

    def derive(*a, **k):
        seen.update(k)
        raise cv.PresetError("x")
    monkeypatch.setattr(cv, "derive_parts", derive)
    written = []
    mod = types.SimpleNamespace(read_file=lambda p: b"", write_file=lambda *a: written.append(a))
    with pytest.raises(cv.PresetError):
        outfits.regenerate_presets(types.SimpleNamespace(read=lambda p: b""), mod, 1)
    assert seen["strict"] is True and written == []


def test_the_stage_tool_exits_with_the_failed_look(monkeypatch, tmp_path):
    import json
    import drpg_outfits as O
    from d5lib import anm, database, drpgmap
    pack = tmp_path / "mods" / "DRPG_Outfits_X"
    (pack / "patches/outfits").mkdir(parents=True)
    (pack / "patches/db").mkdir()
    (pack / "files/Anime/ANM_HI_JP.dat").mkdir(parents=True)
    (pack / "patches/outfits/drpg_units.json").write_text('{"212": 5}')
    (pack / "patches/db/char.dat.json").write_text(json.dumps({"added": [{"id": 5, "sprite_id": 14120}]}))
    (pack / "files/Anime/ANM_HI_JP.dat/anm14120.lzs").write_bytes(b"x")
    monkeypatch.setattr(O, "game_fs", lambda: types.SimpleNamespace(read=lambda p: b""))
    monkeypatch.setattr(database, "load_table", lambda *a: types.SimpleNamespace(rows=[{"id": 1, "sprite_id": 710}]))
    monkeypatch.setattr(anm, "parse", lambda b: None)
    monkeypatch.setattr(drpgmap, "load_timeline", lambda uid: {})

    def fail(*a):
        raise cv.PresetError("anm14120: the part-following colours failed (TypeError: x)")
    monkeypatch.setattr(O, "_source_true_files", fail)
    out = tmp_path / "out"
    with pytest.raises(SystemExit) as e:
        O.cmd_timeline([{"mod": "DRPG_Outfits_X", "name": "X", "class": 1}], None, str(tmp_path / "mods"), str(out), source_true=True)
    assert "212" in str(e.value) and "anm14120" in str(e.value) and "PresetError" in str(e.value)
    assert json.loads((out / "stage-report.json").read_text())[0]["result"].startswith("skipped: PresetError")
    assert not (out / "mods" / "DRPG_Outfits_X").exists()


def test_the_window_shows_the_message_once_at_a_time(monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PyQt6")
    from PyQt6.QtWidgets import QApplication, QMessageBox, QWidget
    from d5gui.app import MainWindow
    app = QApplication.instance() or QApplication([])
    opened = []
    monkeypatch.setattr(QMessageBox, "open", lambda self: opened.append(self))
    w = QWidget()
    w._preset_errors = set()
    MainWindow._preset_error(w, "anm14120: failed")
    MainWindow._preset_error(w, "anm14120: failed")
    assert len(opened) == 1 and "anm14120" in opened[0].text()
    opened[0].done(0)
    MainWindow._preset_error(w, "anm14120: failed")
    assert len(opened) == 2
    app.processEvents()
