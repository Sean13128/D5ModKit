"""An outfit worn by a character the kit adds copies that character's face, which is made in the same pass, later in
the list (_finalize adds outfit faces before new-character faces).  Discord 2026-12-08: an outfit on the imported D4
Ash (look 616, a lease the clean game has no face for) failed the install with KeyError 10616."""
import os

import pytest

from d5lib import facepatch, lzs

CLEAN = "/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)"   # as tests/d4rules.py D5_CLEAN


def test_a_face_made_from_another_new_face_comes_after_it():
    faces = [(10617, 10616, "pic"), (617, 616, "pic"), (10616, 10600, None), (616, 600, None)]
    out = facepatch.template_order(faces)
    pos = {e[0]: i for i, e in enumerate(out)}
    assert pos[10616] < pos[10617] and pos[616] < pos[617]
    assert sorted(out, key=str) == sorted(faces, key=str)


def test_order_is_kept_when_nothing_depends_and_a_cycle_does_not_hang():
    faces = [(5, 1), (6, 2), (7, 3)]
    assert facepatch.template_order(faces) == faces
    assert sorted(facepatch.template_order([(1, 2), (2, 1)])) == [(1, 2), (2, 1)]


@pytest.mark.skipif(not os.path.isdir(CLEAN), reason="clean Disgaea 5 data (Disgaea Source) not here")
def test_outfit_on_a_new_character_installs_on_the_clean_game():
    from PIL import Image
    from d5lib.gamefs import GameFS
    raw = GameFS(CLEAN).read_raw("Anime/ANM_HI_JP.dat/anm_resident.lzs")
    pic = Image.new("RGBA", (64, 64), (200, 30, 30, 255))
    faces = [(10617, 10616, pic), (617, 616, pic), (10616, 10600, None), (616, 600, None)]
    out = facepatch.add_faces(raw, faces, banners=[(617, 616), (616, 600)])
    data = lzs.decompress(out)
    ids = {a.id for a in facepatch._find_block(data, facepatch.FACE_BLOCK)[3].animations}
    assert {616, 617, 10616, 10617} <= ids
    assert {616, 617} <= {a.id for a in facepatch._find_block(data, facepatch.BANNER_BLOCK)[3].animations}
