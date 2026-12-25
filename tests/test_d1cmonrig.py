"""D1CMONRIG1: a D1C HD monster is built from its own body block, plus the D5 ids it lacks filled from its own motions."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from d5lib import anm, d1cmonrig, importcore, requiredmotions, script


def _cell(tex, x, y, w, h, pal=0):
    return anm.Cell(tex, pal, 0, 0, x, y, w, h, 0)


def _anim(b, aid, keys):
    """native layout: control root, container root+1, one part node (the game draws root+1)"""
    root = len(b.nodes)
    b.nodes += [anm.Node(0, 0, 0, 0, 0, 0, -1, 0, -1, root + 1),
                anm.Node(0, 0, 0, 0, 0, 0, -1, 0, root + 2, -1)]
    first = len(b.keys)
    for t, cell in keys:
        b.keys.append(anm.Key(t, 0, cell, 0, 0, 0))
    b.nodes.append(anm.Node(0, 0, 0, 0, 0, 0, first if keys else -1, len(keys), -1, -1))
    b.animations.append(anm.Animation(aid, root))


def _body(own=(1, 7, 11, 17, 1001, 1007, 1061, 1067, 1071, 1077, 1501, 1507), empty=(), palettes=3, cell_pal=2):
    """a one-page monster body: every own id draws one cell (cell palette index ``cell_pal``); ``empty`` ids draw
    nothing (D1C bodies carry such motions)"""
    f = anm.AnmFile([anm.AnmBlock(2180)], [], [])
    anm.add_texture(f, 256, 256, indexed=True)
    f.textures[0].data = bytes([5]) * (256 * 256)
    for k in range(palettes):
        anm.add_palette(f, rgba=np.full((256, 4), 40 + k * 10, np.uint8))
    b = f.blocks[0]
    b.cells = [_cell(0, 0, 0, 0, 0), _cell(0, 0, 0, 32, 64, cell_pal), _cell(0, 32, 0, 32, 64)]
    b.transforms = [anm.Transform(0, 0, 0, 0, 100, 100, 0)]
    b.pivots = [anm.Pivot(16, 64)]
    _anim(b, 0, [])
    for aid in own:
        _anim(b, aid, [] if aid in empty else [(0, 1), (8, 2)])
    b.animations.sort(key=lambda a: a.id)
    return anm.parse(f.to_bytes())


def _stub_block():
    """a 'clean D5 monster bank' whose 26 reaction pages are stubs nesting 1061/1067 (the vanilla structure)"""
    b = anm.AnmBlock(2180)
    b.transforms = [anm.Transform(0, 0, 0, 0, 100, 100, 0), anm.Transform(0, 12, 0, 0, 100, 100, 0)]
    b.pivots = [anm.Pivot(0, 0)]
    b.colors = [anm.Color((128, 128, 128, 255) * 5)]
    b.params = [1061, 1067]
    _anim(b, 0, [])
    for aid in d1cmonrig.HIT_PAGES:
        p = 1 if aid % 10 == 7 else 0
        root = len(b.nodes)
        b.nodes += [anm.Node(0, 0, 0, 0, 0, 0, len(b.keys), 2, -1, root + 1),
                    anm.Node(0, 0, 0, 0, 0, 0, -1, 0, root + 2, -1),
                    anm.Node(0, 0, 0, 0, 0, 0, len(b.keys) + 2, 2, root + 3, -1),
                    anm.Node(0, 0, 0, 0, 0, 0, len(b.keys) + 4, 1, -1, -1)]
        b.keys += [anm.Key(0, 1, 0, 0, 0, p), anm.Key(3, 2, 0, 0, 0, p),
                   anm.Key(0, 0, 0, 0, 0, p), anm.Key(2, 0, 0, 1, 0, p),
                   anm.Key(0, 0x100, 0, 0, 0, p)]
        b.animations.append(anm.Animation(aid, root))
    return b


def test_plan_labels_every_missing_id():
    own = {0, 1, 7, 1061, 1067, 1071, 1077, 1501, 1507, 2001, 2007, 2011, 2017, 2021, 2027, 2031, 2037}
    plan = d1cmonrig.plan(own)
    assert plan[1141] == ('nested', 1061) and plan[1267] == ('nested', 1067)
    # the ids NIS renumbered between the two games (docs/IMPORT_GATES.md)
    for d5, d1c in ((2071, 1501), (1091, 1071), (3071, 2031), (4001, 2001), (4011, 2011), (4021, 2021)):
        assert plan[d5] == ('alias', d1c) and plan[d5 + 6] == ('alias', d1c + 6)
    assert 1061 not in plan and 0 not in plan
    assert set(plan) | own >= set(d1cmonrig.requested())
    assert set(requiredmotions.required(1)) <= set(d1cmonrig.requested())


def test_plan_never_shows_another_job_for_a_missing_motion():
    plan = d1cmonrig.plan({0, 1, 7, 1061, 1067, 1071, 1077, 1601, 1607})        # no attack, no skill poses
    assert plan[2071] == ('held', 1) and plan[2077] == ('held', 7)              # not the cast 1071
    assert plan[3071] == plan[4001] == plan[4021] == ('held', 1)


def test_thursday_attacks_with_his_own_motion():
    own = {1, 7, 1501, 1507, 2031, 2037}
    assert d1cmonrig.plan(own, character=2200)[2071] == ('alias', 2031)
    assert d1cmonrig.plan(own, character=2200)[2077] == ('alias', 2037)
    assert d1cmonrig.plan(own, character=2400)[2071] == d1cmonrig.plan(own)[2071] == ('alias', 1501)


def test_a_number_clash_is_replaced_only_where_decided():
    own = {1, 7, 1071, 1077, 1091, 1097, 1111, 1117, 3071, 3077}
    prism = d1cmonrig.plan(own, character=2611)
    assert prism[1091] == ('replaced', 1071) and prism[1097] == ('replaced', 1077)
    assert 1111 not in prism and 3071 not in prism
    for kept in (None, 2420, 2901, 2905, 3130, 3140):
        assert not {1091, 1111, 3071} & set(d1cmonrig.plan(own, character=kept))


def test_a_replaced_motion_is_labelled_and_drawn():
    body = _body(own=(1, 7, 11, 17, 1001, 1007, 1061, 1067, 1071, 1077, 1091, 1097, 1501, 1507))
    src = {x.id: x.root for x in body.blocks[0].animations}
    rep = {}
    b = d1cmonrig.build_bank(body, 2750, _stub_block(), report=rep, character=2611).blocks[0]
    root = {x.id: x.root for x in b.animations}
    assert root[1091] == src[1071] and root[1111] == src[1091]                  # 1111 still means the body's 1091
    assert rep['origin']['1091'] == 'replaced by 1071' and rep['replaced'] == {'1091': 1071, '1097': 1077}
    assert len({x.id for x in b.animations}) == len(b.animations)
    rep = {}
    b = d1cmonrig.build_bank(body, 2750, _stub_block(), report=rep).blocks[0]
    assert {x.id: x.root for x in b.animations}[1091] == src[1091] and not rep['replaced']


def _own_picture(f, aid, t=0):
    its = anm.evaluate(f, ('id', aid), t, nested=True, game=True)
    return [(i.cell.x, i.cell.y, i.cell.w, i.cell.h) for i in its]


def test_prism_crouch_is_one_still_of_the_take_off_not_the_attack():
    body = _body(own=(1, 7, 11, 17, 1001, 1007, 1061, 1067, 1071, 1077, 1501, 1507))
    b = body.blocks[0]
    for aid in (1031, 1037):
        _anim(b, aid, [(0, 1), (2, 2), (6, 1)])
    body = anm.parse(body.to_bytes())
    rep = {}
    a = d1cmonrig.build_bank(body, 2750, _stub_block(), report=rep, character=2613)
    root = {x.id: x.root for x in a.blocks[0].animations}
    assert rep['stills'] == {'1121': 1031, '1127': 1037} and rep['origin']['1121'] == 'still of 1031'
    assert root[1121] not in (root[1501], root[1031])
    for aid in (1121, 1127):
        assert [int(t) for t in anm.frame_times(a, ('id', aid))] in ([], [0])
        assert _own_picture(a, aid) == _own_picture(body, 1031, 2) != _own_picture(body, 1031, 0)
    assert _own_picture(a, 1031, 0) == _own_picture(body, 1031, 0)               # the motion itself is untouched
    assert anm.render_root_problems(a.blocks[0]) == []
    other = d1cmonrig.build_bank(body, 2750, _stub_block(), character=2420).blocks[0]
    r2 = {x.id: x.root for x in other.animations}
    assert r2[1121] == r2[1501]


def test_last_reaction_page_drop_follows_the_body():
    rep = {}
    a = d1cmonrig.build_bank(_body(), 2750, _stub_block(), report=rep)
    for page, hurt in ((1261, 1061), (1267, 1067)):
        top, bottom = d1cmonrig._box(a, page)
        assert abs((top + bottom) / 2 - d1cmonrig.DROP_CENTRE) <= 1
        t0, b0 = d1cmonrig._box(a, hurt)
        assert bottom - top == b0 - t0 and rep['drops'][str(page)] == [0, top - t0]
    assert d1cmonrig._box(a, 1141) == d1cmonrig._box(a, 1061)                    # the other pages keep their own place
    body = _body()
    body.blocks[0].id = 2210
    rep = {}
    d1cmonrig.build_bank(body, 2750, _stub_block(), report=rep)
    assert rep['drops'] == {'1261': [-4, 51], '1267': [-5, 47]}                  # NIS's own number for the same art


def test_bank_is_the_body_plus_every_requested_id_drawn():
    body = _body()
    rep = {}
    a = d1cmonrig.build_bank(body, 2750, _stub_block(), report=rep)
    b = a.blocks[0]
    ids = [x.id for x in b.animations]
    assert b.id == 2750 and ids == sorted(ids)
    assert set(d1cmonrig.requested()) <= set(ids)
    assert requiredmotions.missing(ids, 1) == []
    # the body's own motions keep their own node trees (source), pages byte for byte, palettes padded with palette 0
    src_root = {x.id: x.root for x in body.blocks[0].animations}
    root = {x.id: x.root for x in b.animations}
    assert all(root[i] == src_root[i] for i in src_root)
    assert root[2071] == root[1501] and root[1091] == root[1071] and root[4001] == root[1]
    assert [t.data for t in a.textures] == [t.data for t in body.textures]
    assert len(a.palettes) == 10 and a.palettes[5].data == body.palettes[0].data
    # D1C-SPR-04: the cell palette index is replaced by the unit's palette byte in D1C -> zeroed
    assert rep['cell_palettes_zeroed'] == 1 and all(c.pal == 0 for c in b.cells)
    # every requested id draws (the pages through the nested 1061/1067), the game draws what the kit draws
    assert [i for i in d1cmonrig.requested() if i and not d1cmonrig.draws(a, i)] == []
    assert anm.render_root_problems(b) == []
    assert rep['origin']['1141'] == 'nested 1061' and rep['origin']['2077'] == 'alias of 1507'
    assert rep['origin']['4001'] == 'held 1' and rep['origin']['1071'] == 'source'


def test_an_empty_requested_own_motion_is_filled_and_labelled():
    rep = {}
    a = d1cmonrig.build_bank(_body(empty=(1501,)), 2750, _stub_block(), report=rep)
    assert rep['empty_replaced'] == [1501] and d1cmonrig.draws(a, 1501)
    assert rep['origin']['1501'].endswith('(source motion draws nothing)')


def test_monster_rule_follows_d1c():
    body = _body()
    assert d1cmonrig.monster_body(2180, body) == (True, '')
    assert not d1cmonrig.monster_body(1140, body)[0]            # block-1 humanoid: D1CRIG1
    assert 'classic' in d1cmonrig.monster_body(2300, body)[1]    # Dark Cannon
    assert not d1cmonrig.monster_body(2180, _body(palettes=11))[0]


# ------------------------------------------------------------------ the importer pass
def _pack(tmp_path, bank, cid=2180, body=2180, sprite=2750):
    mod = tmp_path / 'mods' / 'D1C_Class_11930'
    d = mod / 'files/Anime/ANM_HI_JP.dat'
    d.mkdir(parents=True)
    for n in (sprite, sprite + 1):
        x = anm.parse(bank.to_bytes())
        x.blocks[0].id = n
        (d / f'anm{n:05d}.lzs').write_bytes(x.to_bytes())
    (mod / 'mod.json').write_text(json.dumps({'source_import': {'identity': {
        'source': 'd1c', 'character_id': cid, 'body': body, 'palette': 0},
        'adaptations': ['Empirical source pose composition is not native-equivalent animation playback']}}))
    (mod / 'patches/classes').mkdir(parents=True)
    (mod / 'patches/classes/class_11930.json').write_text(json.dumps({'family': 11930, 'sprite_family': sprite}))
    return mod


@pytest.fixture
def importer(monkeypatch, tmp_path):
    from d5lib import gamefs
    from d5lib import d4unique
    from d5lib.importers import _d1c_batch, _d1c_source, d1c
    body = _body()
    monkeypatch.setattr(_d1c_source, 'body_bytes', lambda b: body.to_bytes())
    monkeypatch.setattr(_d1c_batch, 'GAME', tmp_path / 'game')
    monkeypatch.setattr(_d1c_batch, 'STATE', tmp_path / 'state')
    stub = anm.AnmFile([_stub_block()], [], [])

    class FS:
        def __init__(self, *a, **k):
            pass

        def read(self, path):
            assert path == 'Anime/ANM_HI_JP.dat/anm02180.lzs'
            return stub.to_bytes()

        def reset(self):
            pass
    monkeypatch.setattr(gamefs, 'GameFS', FS)
    monkeypatch.setattr(d4unique, 'Originals', lambda *a, **k: None)
    return d1c.Importer(), body


def _flat():
    """a 'flattened' bank: donor ids with one held picture, the body's attack missing"""
    return _body(own=(1, 7, 11, 17, 1001, 1007, 2071, 2077))


def test_option_off_leaves_the_banks_byte_identical(importer, tmp_path):
    imp, _ = importer
    mod = _pack(tmp_path, _flat())
    before = {p.name: p.read_bytes() for p in (mod / 'files/Anime/ANM_HI_JP.dat').iterdir()}
    meta = dict(character_id=2180, body=2180, physical=2750)
    assert imp._monster_rig(mod, meta, 'off') == dict(built=False, why='d1c_monster_rig off')
    assert {p.name: p.read_bytes() for p in (mod / 'files/Anime/ANM_HI_JP.dat').iterdir()} == before


def test_option_on_ships_the_body_labels_and_declares_the_shape(importer, tmp_path):
    imp, body = importer
    mod = _pack(tmp_path, _flat())
    meta = dict(character_id=2180, body=2180, physical=2750)
    r = imp._monster_rig(mod, meta, 'on')
    assert r['built'], r
    for n in (2750, 2751):
        a = anm.load(mod / f'files/Anime/ANM_HI_JP.dat/anm{n:05d}.lzs')
        ids = {x.id for x in a.blocks[0].animations}
        assert a.blocks[0].id == n
        assert {x.id for x in body.blocks[0].animations} <= ids           # the body's ids
        assert set(d1cmonrig.requested()) <= ids                          # every requested id ...
        assert [i for i in d1cmonrig.requested() if i and not d1cmonrig.draws(a, i)] == []   # ... drawn
    si = json.loads((mod / 'mod.json').read_text())['source_import']
    mo = si['motion_origin']
    assert mo['source_motions'] == len(body.blocks[0].animations)
    assert mo['alias']['2071'] == 1501 and mo['nested']['1141'] == 1061 and mo['held']['4001'] == 1
    assert mo['replaced'] == {}
    shape = si['shape_changes']['Anime/ANM_HI_JP.dat/anm02750.lzs']
    assert shape['textures'] == 1 and shape['palettes'] == 10 and shape['pages'] == [[256, 256]]
    assert set(importcore.declared_shapes(mod)) == {'Anime/ANM_HI_JP.dat/anm02750.lzs',
                                                    'Anime/ANM_HI_JP.dat/anm02751.lzs'}
    assert si['d1c_monster_rig']['body'] == 2180
    assert not any(a.startswith('Empirical source pose') for a in si['adaptations'])


def test_audit_gates_monster_packs(importer, tmp_path):
    from tools import d1c_motion_audit as audit
    imp, _ = importer
    flat = _pack(tmp_path / 'flat', _flat())
    pack = audit.d1c_packs(flat.parent)[0]
    assert pack['monster'] and not pack['rig']
    ok, why = audit.gate(pack, audit.audit_pack(audit.Source(), pack))
    assert not ok and 'missing' in why                                    # the flattened pack lacks source motions
    rig = _pack(tmp_path / 'rig', _flat())
    assert imp._monster_rig(rig, dict(character_id=2180, body=2180, physical=2750), 'on')['built']
    pack = audit.d1c_packs(rig.parent)[0]
    assert pack['rig'] and audit.gate(pack, audit.audit_pack(audit.Source(), pack))[0]


def test_a_replaced_motion_passes_the_audit_only_when_it_is_the_named_one(importer, tmp_path, monkeypatch):
    from d5lib.importers import _d1c_source
    imp, _ = importer
    body = _body(own=(1, 7, 11, 17, 1001, 1007, 1061, 1067, 1071, 1077, 1091, 1097, 1501, 1507))
    # make the body's 1091 look different from its 1071, else the audit could not tell them apart
    b = body.blocks[0]
    roots = {a.id: a.root for a in b.animations}
    for aid in (1091, 1097):
        n = b.nodes[roots[aid] + 2]
        for k in range(n.first_key, n.first_key + n.num_keys):
            b.keys[k] = anm.Key(b.keys[k].time, 0, 3, 0, 0, 0)
    b.cells.append(_cell(0, 64, 64, 64, 16))
    body = anm.parse(body.to_bytes())
    monkeypatch.setattr(_d1c_source, 'body_bytes', lambda _: body.to_bytes())
    mod = _pack(tmp_path, _flat(), cid=2611, body=2610, sprite=563)
    r = imp._monster_rig(mod, dict(character_id=2611, body=2610, physical=563), 'on')
    assert r['built'], r
    mj = mod / 'mod.json'
    doc = json.loads(mj.read_text())
    assert doc['source_import']['motion_origin']['replaced'] == {'1091': 1071, '1097': 1077}
    import d1c_motion_audit as audit
    ok = lambda: audit.gate(next(p for p in audit.d1c_packs(mod.parent) if p['folder'] == mod.name))  # noqa: E731
    assert ok()[0], ok()
    doc['source_import']['motion_origin']['replaced'] = {}                      # unlabelled: the audit must object
    mj.write_text(json.dumps(doc))
    assert not ok()[0]


def test_a_unique_monster_gets_its_donors_attack_script(importer, tmp_path, monkeypatch):
    from d5lib.importers import _drpg_monsters
    imp, _ = importer
    mod = _pack(tmp_path, _flat())
    calls = []
    monkeypatch.setattr(_drpg_monsters, 'attack_scripts', lambda fs, m, sprite, template:
                        calls.append((sprite, template)) or [p + sprite for p in (12010000, 12110000, 12210000)])
    meta = dict(kind='unique', body_kind='monster', identity=10020, physical=859, donor=2180)
    assert '12010859' in imp._attack_scripts(mod, meta) and calls == [(859, 2180)]
    si = json.loads((mod / 'mod.json').read_text())['source_import']
    assert si['normal_attack'] == dict(events=[12010859, 12110859, 12210859], donor=2180)
    for other in (dict(meta, kind='class'), dict(meta, body_kind='humanoid'), dict(meta, identity=931)):
        imp._attack_scripts(mod, other)
    assert len(calls) == 1                         # a class, a humanoid and an id up to 2000 get none


def test_a_sprite_number_the_clean_game_already_has_an_attack_for_gets_all_three_events():
    """563 (Prism Red's sprite) carries an unused clean event, its two skip events with the donor's very text."""
    from d5lib import newclasses, scriptpatch
    from d5lib.importers import _drpg_monsters
    head, skip = 'event {}\n    call_event 15120300\n    wait_children\n', 'event {}\n    call_event 11120000, 0, 0, 0, 0\n'
    clean = script.ScriptFile()
    for number, text in ((12012100, head), (12110000 + 2100, skip), (12210000 + 2100, skip),
                         (12010563, head.replace('15120300', '15120999')), (12110563, skip), (12210563, skip)):
        clean.events.append(scriptpatch.parse_event_text(text.format(number)))
    raw, saved = clean.to_bytes(), {}
    fs = SimpleNamespace(read=lambda path: raw)
    mod = SimpleNamespace(load_patch=lambda *a: None, save_patch=lambda kind, name, doc: saved.update(doc))
    for sprite in (563, 859):                       # taken in the clean game / free
        saved.clear()
        ids = _drpg_monsters.attack_scripts(fs, mod, sprite, 2100)
        assert ids == [p + sprite for p in newclasses.MONSTER_SCRIPTS] and sorted(map(int, saved['events'])) == ids
        assert '15120300' in saved['events'][str(12010000 + sprite)]
    with pytest.raises(ValueError, match='lacks normal'):
        _drpg_monsters.attack_scripts(fs, mod, 859, 2110)


def test_option_is_recorded():
    assert 'd1c_monster_rig' in importcore.RECORDED_OPTIONS['d1c'] and 'd1c_monster_rig' in importcore.VALUE_OPTIONS


# ------------------------------------------------------------------ source-backed (prepared D1C source + clean D5 copy)
D5ANIME = Path('/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)/Data/Anime')


@pytest.mark.skipif(not (os.environ.get('D5_SOURCE_DIR') and D5ANIME.is_dir()),
                    reason='needs D5_SOURCE_DIR (prepared D1C source) and the clean D5 copy')
def test_vampire_body_is_its_own_bank():
    from d5lib import lzs, nispack
    from d5lib.importers import _d1c_source
    _d1c_source.use(_d1c_source.data())
    with nispack.NisPack(str(D5ANIME / 'ANM_HI_JP.dat')) as pk:
        stub = anm.parse(lzs.decompress(pk.read('anm02180.lzs'))).blocks[0]
    body = anm.parse(_d1c_source.body_bytes(2180))
    assert d1cmonrig.monster_body(2180, body) == (True, '')
    rep = {}
    bank = d1cmonrig.build_bank(body, 2750, stub, report=rep)
    ids = {x.id for x in bank.blocks[0].animations}
    assert {x.id for x in body.blocks[0].animations} <= ids and set(d1cmonrig.requested()) <= ids
    assert [i for i in d1cmonrig.requested() if i and not d1cmonrig.draws(bank, i)] == [8000]   # the body's own, empty
    assert [i for i in d1cmonrig.must_draw(x.id for x in body.blocks[0].animations) if not d1cmonrig.draws(bank, i)] == []
    assert rep['empty_replaced'] == [1511, 1517, 1521, 1527, 1531]
    # every other source motion plays the body's own nodes at every key (kit evaluator, game view)
    sig = lambda its: [(it.key.cell, it.cell.x, it.cell.y, it.cell.w, it.cell.h, tuple(map(tuple, it.quad.round(3))))  # noqa: E731
                       for it in its]
    for a in body.blocks[0].animations:
        if a.id in rep['empty_replaced']:
            continue
        for t in anm.frame_times(body, ('id', a.id)):
            assert sig(anm.evaluate(body, ('id', a.id), t, nested=True, game=True)) == \
                sig(anm.evaluate(bank, ('id', a.id), t, nested=True, game=True)), (a.id, t)
