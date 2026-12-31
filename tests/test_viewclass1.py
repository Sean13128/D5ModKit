"""VIEWCLASS1: the offline viewer draws a summoned character with its class's sprite.

cmd_6402 names a class (char.dat id).  The skill editor turned it into the class's sprite, tools/d5view.py did not: an
imported class (Spirit (D4): 14550, sprite 2260) was drawn from whatever sprite 14550 is."""
import types
import unittest
from unittest import mock

from d5gui.skilledit import glview, headless
from d5lib import database, dbpatch, skills, stage


class _Table:
    def __init__(self):
        self.rows = [{"id": 10, "sprite_id": 10}, {"id": 2010, "sprite_id": 2010}]


class _Mod:
    def __init__(self, patch):
        self.patch = patch

    def load_patch(self, *_a):
        if isinstance(self.patch, Exception):
            raise self.patch
        return self.patch


FS = types.SimpleNamespace(read=lambda _name: b"")
MODS = [_Mod({"added": [{"id": 14550, "sprite_id": 2260}]}), _Mod(ValueError("broken")), _Mod(None)]


def _patched():
    return (mock.patch.object(database, "load_table", lambda *_a: _Table()),
            mock.patch.object(dbpatch, "apply_patch", lambda t, p: t.rows.extend(p["added"])))


class ClassSpritesTest(unittest.TestCase):
    def test_the_mods_rows_are_in_the_table_and_a_broken_mod_does_not_stop_it(self):
        a, b = _patched()
        with a, b:
            self.assertEqual(headless.class_sprites(FS, MODS), {10: 10, 2010: 2010, 14550: 2260})

    def test_the_viewer_hands_the_table_to_the_stage(self):
        class Stop(Exception):
            pass

        seen = {}

        class Renderer:
            class_sprites = {}

            def __init__(self, *_a):
                pass

            def set_stage(self, *_a):
                seen.update(self.class_sprites)
                raise Stop

        a, b = _patched()
        sc = types.SimpleNamespace(ev={1: None})
        with a, b, mock.patch.object(skills, "with_mods", lambda *_a: sc), \
                mock.patch.object(glview, "StageRenderer", Renderer), self.assertRaises(Stop):
            headless.SkillView(None, FS, MODS, owner_read=lambda _p: None, event=1)
        self.assertEqual(seen.get(14550), 2260)

    def test_the_stage_draws_the_class_with_that_sprite(self):
        actor = types.SimpleNamespace()
        for table, sprite in (({14550: 2260}, 2260), ({}, 14550)):
            st = types.SimpleNamespace(actor=lambda _n: actor,
                                       setup=types.SimpleNamespace(class_sprites=table, event_sheets={}))
            stage._h_sprite(st, (1009, 14550), 0, None)
            self.assertEqual(actor.sprite, sprite)


if __name__ == "__main__":
    unittest.main()
