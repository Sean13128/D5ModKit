"""VIEWOWN1 (2026-12-28): why the viewer drew Disgaea RPG attacks (one actor, one animation) as a brown tile.

1. cmd_6405 plays the picture file's own animations; only a unit whose char.dat row says so takes the shared humanoid
   motions (D5 unit_bind_anm_owner 0x14014dfd0).  The viewer preferred the shared motion of the same id, 21, for every
   file out of a mod, and looked the file number up among the class ids first.
2. A cell's blend mode: a glow is added to the picture, the viewer pasted it with its black background.
3. A mesh node's texture offsets and corner colours: a cropped ground was drawn whole and squeezed.
Checked against the game's recordings of skill 17084 and the other attacks of that batch."""
from types import SimpleNamespace

import numpy as np

from d5lib import anm, choreo, grips, script, stage
from d5gui.skilledit import glrender


def _actor(code, **setup):
    ev = {1: script.Event(1, [script.Ins(c, list(a)) for c, a in code] + [script.Ins(choreo.WAIT, [5]), script.Ins(0x0108)])}
    return stage.StageSim(choreo.simulate(ev, 1), stage.Setup(**setup)).at(3).actors


def test_6405_names_a_file_and_plays_its_own_animations():
    ac = _actor([(0x6405, (1001, 9083)), (0x640a, (1001,))], class_sprites={9083: 77})[1001]
    assert ac.sprite == 9083 and ac.own                     # was 77: a class that happens to have the file's number


def test_6402_names_a_class_when_there_is_one():
    rows = {14550: 2260}
    ac = _actor([(0x6402, (1001, 14550))], class_sprites=rows)[1001]
    assert ac.sprite == 2260 and not ac.own
    ac = _actor([(0x6402, (1001, 9105))], class_sprites=rows)[1001]
    assert ac.sprite == 9105 and ac.own                     # no such class: the picture file (vanilla scene sprites)
    assert not _actor([(0x6402, (1001, 9105))])[1001].own   # class table not loaded: unknown, as before


def test_a_new_look_forgets_the_old_one():
    ac = _actor([(0x6405, (1001, 9083)), (0x6402, (1001, 14550))], class_sprites={14550: 2260})[1001]
    assert ac.sprite == 2260 and not ac.own
    acs = _actor([(0x6405, (1001, 9083)), (0x6410, (1002, 1001))])
    assert acs[1002].sprite == acs[1001].sprite and acs[1002].own      # an after-image of it
    assert not _actor([(0x6405, (1001, 9083)), (0x6410, (1001, 59105))])[1001].own


def _assets(raw_ids, shared):
    raw = SimpleNamespace(all_animations=lambda: [(0, i, SimpleNamespace(id=n)) for i, n in enumerate(raw_ids)])
    bound = object()
    a = glrender.Assets.__new__(glrender.Assets)
    a.sprite_files, a.mod_sprites = {9083: (bound, set(raw_ids) | shared, raw, set(raw_ids), shared)}, {9083}
    return a, raw, bound


def test_own_look_never_takes_a_shared_motion():
    a, raw, bound = _assets([21], {1, 11, 21, 1001})
    assert a.file_of(9083, 21) is bound                     # a mod's character: unchanged (test_previewdiag1)
    look = glrender.sprite_look(SimpleNamespace(sprite=9083, own=True))
    assert a.file_of(look, 21) is raw
    assert a.sprite(look)[1] == {21}
    assert glrender.sprite_look(SimpleNamespace(sprite=9083, own=False)) == 9083
    assert glrender.sprite_look(SimpleNamespace(sprite=None, own=True)) is None


def test_unknown_id_shows_the_files_first_animation():
    a, _, _ = _assets([31, 21], {1, 11, 21, 1001})
    assert a.own_anim(("own", 9083), 21) == 21
    assert a.own_anim(("own", 9083), 1001) == 31            # anm_actor_select_motion 0x1402f4ba0


def _cell(mode=0):
    return anm.Cell(0, 0, mode << 8, 0, 10, 20, 40, 30, 0)


def test_glow_cells_are_added():
    assert [glrender.cell_blend(_cell(m)) for m in (0, 1, 2, 3, 4)] == [
        glrender.BLEND_ALPHA, glrender.BLEND_ALPHA, glrender.BLEND_ADD, glrender.BLEND_ADD, glrender.BLEND_MUL]


def _item(color, ext=None):
    return anm.DrawItem(0, 0, None, _cell(), np.array([[0, 0], [80, 0], [80, 60], [0, 60]], float), color, 0, 0, 0, ext)


def test_plain_cell_is_two_triangles():
    p, uv, c = glrender.item_triangles(_item((128, 128, 128, 255) * 5), 100, 100)
    assert len(p) == 6 and uv.min(axis=0).tolist() == [0.1, 0.2] and uv.max(axis=0).tolist() == [0.5, 0.5]
    assert np.all(c == 1.0)
    still = (np.array([40.0, 30.0]), np.zeros((5, 2)))
    assert len(glrender.item_triangles(_item((128, 128, 128, 255) * 5, still), 100, 100)[0]) == 6


def test_mesh_offsets_crop_the_picture():
    off = np.array([[10, 5], [-10, 5], [-10, -5], [10, -5], [0, 0]], float)
    p, uv, _ = glrender.item_triangles(_item((128, 128, 128, 255) * 5, (np.array([40.0, 30.0]), off)), 100, 100)
    assert len(p) == 12
    assert np.allclose(uv.min(axis=0), [0.2, 0.25]) and np.allclose(uv.max(axis=0), [0.4, 0.45])    # was 0.1-0.5
    assert np.allclose(uv[2], [0.3, 0.35]) and p[2].tolist() == [40.0, 30.0]                      # the centre point


def test_mesh_corner_colours():
    col = (128, 128, 128, 255) * 2 + (128, 128, 128, 0) * 2 + (128, 128, 128, 127)
    _, _, c = glrender.item_triangles(_item(col, (np.array([40.0, 30.0]), np.zeros((5, 2)))), 100, 100)
    assert sorted(set(np.round(c[:, 3], 2))) == [0.0, 0.5, 1.0]                                   # fades downwards


def _mesh_file():
    b = anm.AnmBlock(9083, [anm.Animation(21, 0)],
                     [anm.Node(0, 0, 0, 0, 0, 0, -1, 0, 1, -1), anm.Node(0, 0, 0, 0, 1, 0, 0, 1, -1, -1)],
                     [anm.Key(0, 0, 1, 0, 0, 0)])
    b.cells = [anm.Cell(0, 0, 0, 0, 0, 0, 0, 0, 0), _cell()]
    b.transforms = [anm.Transform(100, 0, 0, 0, 100, 100, 0)]
    pts = [(0, 0), (80, 0), (80, 60), (0, 60), (40, 30), (10, 5), (-10, 5), (-10, -5), (10, -5), (0, 0)]
    b.pivots = [anm.Pivot(*p) for p in pts]
    return anm.AnmFile([b], [], [])


def test_the_weapon_step_keeps_the_mesh():
    f = _mesh_file()
    want = anm.evaluate(f, ("id", 21), 0)[0]
    got = grips.evaluate(f, 21, 0, nested=True)[0][1]
    assert want.ext is not None and got.ext is not None                                         # was None
    assert np.array_equal(got.quad, want.quad)
    assert got.ext[0].tolist() == want.ext[0].tolist() == [140.0, 30.0]
    assert np.array_equal(got.ext[1], want.ext[1]) and got.ext[1][0].tolist() == [10.0, 5.0]
