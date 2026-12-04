"""1.6.7: delete a custom voice, delete a set of your own DRPG sheets (numbers never reused), and the 'Moves like'
template of a DRPG outfit for a character a mod adds."""
import json
import os

from d5lib import drpgsource, outfits, voices


class Mod:
    def __init__(self, root):
        self.patches_dir = str(root)
        self.name = "test mod"


def test_delete_voice_removes_entry_and_its_recordings(tmp_path):
    mod = Mod(tmp_path)
    d = os.path.join(voices.folder(mod))
    os.makedirs(d)
    for fn in ("9002_0001.vag", "9002_0002.vag", "9003_0001.vag"):
        open(os.path.join(d, fn), "wb").write(b"x")
    voices.save(mod, {"voices": {
        "9002": {"name": "mine", "template": [400, 1], "lines": [{"kind": 0, "cats": [0], "file": "9002_0001.vag"},
                                                                 {"kind": 0, "cats": [1], "file": "9002_0002.vag"}]},
        "9003": {"name": "other", "template": [10, 0], "lines": [{"kind": 0, "cats": [0], "file": "9003_0001.vag"}]}}})
    assert voices.delete_voice(mod, 9002) == 400                # its characters get the voice it was made from
    assert set(voices.load(mod)["voices"]) == {"9003"}
    assert sorted(f for f in os.listdir(d) if f.endswith(".vag")) == ["9003_0001.vag"]
    try:
        voices.delete_voice(mod, 9002)
    except KeyError:
        pass
    else:
        raise AssertionError("deleting a voice twice must fail")


def test_delete_custom_sheets_never_reuses_the_number(tmp_path, monkeypatch):
    monkeypatch.setattr(drpgsource, "CUSTOM_DIR", str(tmp_path / "drpg_custom"))
    files = {}
    for k, *_ in drpgsource.SHEETS:
        p = tmp_path / f"{k}.png"
        p.write_bytes(b"png")
        files[k] = str(p)
    a, _ = drpgsource.stage_custom(files, "one")
    b, _ = drpgsource.stage_custom(files, "two")
    assert (a, b) == (drpgsource.CUSTOM_FIRST, drpgsource.CUSTOM_FIRST + 1)
    drpgsource.delete_custom(b)
    assert not os.path.exists(os.path.join(drpgsource.CUSTOM_DIR, str(b)))
    c, _ = drpgsource.stage_custom(files, "three")
    assert c == b + 1                                           # not b again
    drpgsource.delete_custom(a)
    drpgsource.delete_custom(c)
    d, _ = drpgsource.stage_custom(files, "four")              # every set gone: still a new number
    assert d == c + 1
    assert [os.path.basename(r) for r in drpgsource.custom_roots()] == [str(d)]
    for bad in (5, 12345678):
        try:
            drpgsource.delete_custom(bad)
        except ValueError:
            pass
        else:
            raise AssertionError("only an existing own sheet set can be deleted")


class Row(dict):
    def keys(self):
        return list(super().keys())


def _row(cid, sprite, body, mastery):
    r = Row(id=cid, sprite_id=sprite, body_type=body, size_radius=1, height=2, height2=3, magichange_type=0,
            magichange_weapon=0, overload_id=0, unk_0CA=0, mastery_sword=mastery, mastery_bow=0)
    return r


def test_template_for_a_character_a_mod_adds(monkeypatch):
    T = type("T", (), {})
    van, ed = T(), T()
    van.rows = [_row(10, 10, 0, 50), _row(20, 20, 0, 90), _row(300, 300, 0, 0)]      # 300: a reserved dummy
    ed.rows = [_row(10, 10, 0, 50), _row(20, 20, 0, 90), _row(300, 9012, 0, 90)]     # the mod's 300 moves like 20
    monkeypatch.setattr(outfits, "_char_tables", lambda fs, mod: (van, ed))
    assert outfits.needs_template(None, None, 300)
    assert not outfits.needs_template(None, None, 10)          # a game character: its own moves
    assert not outfits.needs_template(None, None, 1010)        # a class
    assert outfits.guess_template(None, None, 300, [10, 20]) == 20
    assert outfits.guess_template(None, None, 300, []) is None


def test_voices_json_keeps_valid_after_delete(tmp_path):
    mod = Mod(tmp_path)
    voices.save(mod, {"voices": {"9000": {"name": "a", "template": [1, 0], "lines": []}}})
    voices.delete_voice(mod, 9000)
    with open(os.path.join(voices.folder(mod), voices.FILE), encoding="utf-8") as f:
        assert json.load(f) == {"voices": {}}
