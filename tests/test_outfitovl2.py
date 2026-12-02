"""OUTFITOVL2: a new DRPG character starts with no Overload, not its motion donor's (same rule as
outfits.look_own_overload).  Offline, synthetic rows; create_drpg_character is stopped right after its char.dat row.

Prior art: tests/test_outfitovl1.py, d5lib/outfits.look_own_overload / create_drpg_outfit.
"""
import os
import unittest
from unittest import mock

from d5lib import outfits


class Row(dict):
    def set(self, key, value, **kw):
        self[key] = value

    def copy(self):
        return Row(self)


class Table:
    def __init__(self, rows):
        self.rows = rows


class Stop(Exception):
    pass


def build(overload=None, donor_overload=2):
    src = Row(id=20, sprite_id=20, overload_id=7, name_EN="src", learn_count=0)
    tpl = Row(id=40, sprite_id=40, overload_id=donor_overload, body_type=0, name_EN="tpl")
    put = []
    from d5lib import drpgmap, slots
    with mock.patch.object(outfits, "_char_tables", return_value=(Table([src, tpl]), Table([src, tpl]))), \
         mock.patch.object(outfits, "HUMANOID_FIELDS", ("body_type", "overload_id")), \
         mock.patch.object(outfits, "LANGS", ("EN",)), \
         mock.patch.object(outfits, "used_slots", return_value=set()), \
         mock.patch.object(outfits, "_free_sprite", return_value=900), \
         mock.patch.object(outfits, "put_row", side_effect=lambda ed, r: put.append(r)), \
         mock.patch.object(outfits.dbpatch, "diff_table", return_value={}), \
         mock.patch.object(outfits.dbpatch, "default_help", return_value=[]), \
         mock.patch.object(outfits.sprites, "motion_block", side_effect=Stop), \
         mock.patch.object(slots, "free_unique_ids", return_value=[500]), \
         mock.patch.object(drpgmap, "own_map_path", return_value=os.devnull):
        with mock.patch.object(os.path, "exists", return_value=True):
            try:
                outfits.create_drpg_character(None, mock.MagicMock(), 20, 40, 1, "Zed", overload=overload,
                                              log=lambda *a: None)
            except Stop:
                pass
    return put[0]


class NewCharacterOverloadTests(unittest.TestCase):
    def test_rule(self):
        self.assertEqual(outfits.new_character_overload(), 0)
        self.assertEqual(outfits.new_character_overload(None), 0)
        self.assertEqual(outfits.new_character_overload(300), 300)

    def test_new_character_does_not_inherit_the_donor_overload(self):
        r = build()
        self.assertEqual(r["id"], 500)
        self.assertEqual(r["overload_id"], 0)            # not the donor's 2, not the copied source's 7

    def test_a_mapped_special_gives_its_overload(self):
        self.assertEqual(build(overload=300)["overload_id"], 300)

    def test_other_humanoid_fields_still_come_from_the_template(self):
        r = build()
        self.assertEqual(r["body_type"], 0)


if __name__ == "__main__":
    unittest.main()
