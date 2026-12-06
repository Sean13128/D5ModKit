"""D1CPOSES1: D1C shared block-1 scene poses copied into a humanoid rig bank under their D1C ids (real bytes).

A D1C skill scene plays a caster pose by family (``6a f`` -> pose 10 f + 1 / 7, carried as D5 ``cmd_6510 a, f``).
Weapon-attack families (207, 215, 216, 218, 251, 254, 261, 263 ...) name block-1 motions D5's resident set does not
have, so the rig bank lacked them and 7 attacks were held.  ``d1crig.add_scene_poses`` copies them; the motion
audit compares each copied pose with the D1C source drawing of the same id."""
import copy
import json
import os
from pathlib import Path

import pytest

from d5lib import anm, d1crig, importcore

D5ANIME = Path('/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)/Data/Anime')
# the caster families of the 7 attacks D1CHELP1 held on missing poses (Gordon, Jennifer, Jn:Revamp, Vesuvius)
HELD_FAMILIES = (207, 215, 216, 218, 251, 254, 261, 263)

needs_source = pytest.mark.skipif(not (os.environ.get('D5_SOURCE_DIR') and D5ANIME.is_dir()),
                                  reason='needs D5_SOURCE_DIR (prepared D1C source) and the clean D5 copy')


def _d1c():
    from d5lib.importers import _d1c_source
    _d1c_source.use(_d1c_source.data())
    return _d1c_source


@pytest.fixture(scope='module')
def parts():
    from d5lib import lzs, nispack
    src = _d1c()
    with nispack.NisPack(str(D5ANIME / 'ANM_HI_JP.dat')) as pk:
        res = anm.parse(lzs.decompress(pk.read('anm_resident.lzs')))
    motion = next(b for b in res.blocks if b.id == 1)
    shared = next(b for b in src.pack().blocks if b.id == 1)
    body = anm.parse(src.body_bytes(40))                 # Gordon
    return motion, shared, body


def _pack(tmp_path, bank, rig):
    mod = tmp_path / 'mods' / 'D1C_Unique_4'
    (mod / 'files/Anime/ANM_HI_JP.dat').mkdir(parents=True)
    (mod / 'files/Anime/ANM_HI_JP.dat/anm00516.lzs').write_bytes(bank.to_bytes())
    (mod / 'mod.json').write_text(json.dumps({'source_import': {
        'identity': {'source': 'd1c', 'character_id': 4, 'body': 40, 'palette': 0}, 'd1c_rig': rig}}))
    (mod / 'patches/characters').mkdir(parents=True)
    (mod / 'patches/characters/unique.json').write_text(json.dumps({'physical': 516}))
    return mod


@needs_source
def test_held_families_are_d1c_block1_motions_d5_lacks(parts):
    motion, shared, _ = parts
    d5, d1c = {a.id for a in motion.animations}, {a.id for a in shared.animations}
    for f in HELD_FAMILIES:
        assert {f * 10 + 1, f * 10 + 7} <= d1c, f
        assert not {f * 10 + 1, f * 10 + 7} & d5, f


@needs_source
def test_rig_bank_carries_the_scene_poses_and_the_old_one_does_not(parts):
    motion, shared, body = parts
    old = d1crig.build_bank(body, motion, 516)
    report = {}
    new = d1crig.build_bank(body, motion, 516, report=report, scene_block=shared)
    have_old = {a.id for a in old.blocks[0].animations}
    have_new = {a.id for a in new.blocks[0].animations}
    need = {f * 10 + d for f in HELD_FAMILIES for d in (1, 7)}
    assert not need & have_old                            # negative control: the gap D1CHELP1 held on
    assert need <= have_new
    assert set(report['scene_poses']) == have_new - have_old
    assert have_old <= have_new                           # nothing D5's own logic plays is removed
    ob, nb = old.blocks[0], new.blocks[0]
    for a in ob.animations:                               # ... or changed: same root, same tables up front
        assert next(x.root for x in nb.animations if x.id == a.id) == a.root
    assert nb.nodes[:len(ob.nodes)] == ob.nodes and nb.keys[:len(ob.keys)] == ob.keys
    assert nb.cells[:len(ob.cells)] == ob.cells
    assert [t.width for t in new.textures] == [t.width for t in old.textures]       # bank shape unchanged
    assert len(new.palettes) == len(old.palettes)
    assert anm.check_structure(new) == [] and anm.render_root_problems(nb) == []


@needs_source
def test_d1c_poses_d5_uses_for_another_motion_are_mapped(parts):
    """D1C 1501 / 1601 are D5 2001 / 4001 key for key (D5's own 1501 / 1601 are other motions): play the twin;
    D1C 2041 has no twin and D5's 2041 is another motion: copied under a free family from REMAP_FAMILY"""
    motion, shared, body = parts
    report = {}
    bank = d1crig.build_bank(body, motion, 516, report=report, scene_block=shared)
    fmap = {int(k): v for k, v in report['scene_family_map'].items()}
    assert fmap[150] == 200 and fmap[160] == 400
    f204 = fmap[204]
    assert f204 >= d1crig.REMAP_FAMILY
    assert report['scene_pose_source'][str(f204 * 10 + 1)] == 2041
    ids = {a.id for a in bank.blocks[0].animations}
    assert {f204 * 10 + 1, f204 * 10 + 7, 2001, 4001} <= ids
    for f in HELD_FAMILIES:                                  # the held ones keep their own ids
        assert f not in fmap


def test_lowering_plays_the_mapped_family():
    from d5lib import d1cscene
    low = d1cscene.Lowering({}, {}, family_map={'150': 200, '204': 905})
    assert low.fam(150) == 200 and low.fam(216) == 216
    assert low.motion(1501) == 2001 and low.motion(-2047) == -9057 and low.motion(2161) == 2161


@needs_source
def test_audit_gates_every_scene_pose_against_the_source(parts, tmp_path):
    from tools import d1c_motion_audit as audit
    motion, shared, body = parts
    report = {}
    bank = d1crig.build_bank(body, motion, 516, report=report, scene_block=shared)
    mod = _pack(tmp_path, bank, {k: report[k] for k in ('scene_poses', 'scene_pose_source')})
    pack = audit.d1c_packs(tmp_path / 'mods')[0]
    rows = audit.audit_pack(audit.Source(), pack)
    bad = {a: rows[a] for a in report['scene_poses'] if rows[a]['origin'] != 'source'}
    assert {rows[a]['source'] for a in report['scene_poses']} >= {2041, 1071, 2161}
    assert not bad
    assert audit.gate(pack, rows)[0]
    assert importcore.cell_page_gate(mod)[0] and importcore.render_root_gate(mod)[0]


@needs_source
def test_audit_catches_a_wrong_scene_pose(parts, tmp_path):
    """negative control for the gate: 2161 pointed at 2541's nodes must fail"""
    from tools import d1c_motion_audit as audit
    motion, shared, body = parts
    report = {}
    bank = d1crig.build_bank(body, motion, 516, report=report, scene_block=shared)
    b = bank.blocks[0]
    root = {a.id: a for a in b.animations}
    root[2161].root = root[2541].root
    _pack(tmp_path, anm.parse(bank.to_bytes()), {k: report[k] for k in ('scene_poses', 'scene_pose_source')})
    pack = audit.d1c_packs(tmp_path / 'mods')[0]
    rows = audit.audit_pack(audit.Source(), pack)
    assert rows[2161]['origin'] != 'source'
    assert not audit.gate(pack, rows)[0]


@needs_source
def test_ids_the_bank_has_are_refused(parts):
    motion, shared, body = parts
    bank = d1crig.build_bank(body, motion, 516)
    with pytest.raises(d1crig.RigError):
        d1crig.add_scene_poses(bank, shared, [1001, 1007])


@needs_source
def test_tool_patches_a_built_pack_in_place_and_only_its_banks(parts, tmp_path):
    from tools import d1c_scene_poses as tool
    motion, shared, body = parts
    bank = d1crig.build_bank(body, motion, 516)
    mod = _pack(tmp_path, bank, {'sprite': 516, 'animations': len(bank.blocks[0].animations)})
    (mod / 'files/Anime/ANM_HI_JP.dat/anm00517.lzs').write_bytes(bank.to_bytes())
    (mod / 'files/Anime/ANM_HI_JP.dat/anm00518.lzs').write_bytes(b'standing picture')
    r = tool.apply(mod, shared)
    assert r['done'] and r['banks'] == ['anm00516.lzs', 'anm00517.lzs']
    assert (mod / 'files/Anime/ANM_HI_JP.dat/anm00518.lzs').read_bytes() == b'standing picture'
    for n in (516, 517):
        ids = {a.id for a in anm.load(str(mod / f'files/Anime/ANM_HI_JP.dat/anm{n:05d}.lzs')).blocks[0].animations}
        assert {2161, 2167, 2511, 2517, 2631, 2637} <= ids
    doc = json.loads((mod / 'mod.json').read_text())['source_import']
    assert doc['d1c_rig']['scene_poses'] == r['scene_poses'] and doc['importer_options']['d1c_scene_poses'] is True
    assert doc['d1c_rig']['scene_family_map']['160'] == 400
    assert tool.apply(mod, shared) == dict(pack=mod.name, done=False, why='scene poses already present')


def test_a_pose_whose_nodes_are_not_one_range_is_refused():
    b = anm.AnmBlock(1)
    b.cells = [anm.Cell(0, 0, 0, 0, 0, 0, 0, 0, 0)]
    # animation 2511: root 0 -> child 2 (node 1 belongs to nothing) -> not a contiguous range
    b.nodes = [anm.Node(0, 0, 0, 0, 0, 0, -1, 0, 2, -1), anm.Node(0, 0, 0, 0, 0, 0, -1, 0, -1, -1),
               anm.Node(1, 0, 0, 0, 0, 0, -1, 0, -1, -1)]
    b.animations = [anm.Animation(2511, 0), anm.Animation(2517, 0)]
    bank = anm.AnmFile([anm.AnmBlock(516, animations=[anm.Animation(0, 0)],
                                     nodes=[anm.Node(0, 0, 0, 0, 0, 0, -1, 0, -1, -1)],
                                     cells=[copy.deepcopy(b.cells[0])])], [], [])
    with pytest.raises(d1crig.RigError):
        d1crig.add_scene_poses(bank, b, [2511])
