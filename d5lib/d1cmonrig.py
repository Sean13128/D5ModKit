"""D1C monster source rig: a Disgaea 1 Complete monster body shipped as its own Disgaea 5 bank (D1CMONRIG1, 2026-11-26).

A D1C HD monster (a character D1C draws with the HD ANM owner but not on the shared humanoid block 1:
``d1crig.hd_owner`` True, ``d1crig.humanoid_on_block1`` False) carries its own motion set in its body block, in D5's
motion numbering (1/7 stand, 11/17 walk, 1001/1007 idle, 1061/1067 hurt, 1071/1077 attack, 2001.. skills).  The block
is a Disgaea 5 format block byte for byte: ``anm.parse`` -> ``to_bytes`` of all 21 monster body blocks gives 0
differing bytes, and the source reader's evaluator (the model proven against D1C's code) plays the re-serialised
bank identically for 912 of 912 motions (ACCURACY1/d1c HANDOFF Q3).  So no track conversion is needed: the body is
the bank.  What D5 needs on top:

* every motion id D5 asks a monster bank for (``REQUESTED``: the 58 ids all clean monster banks hold, the caster ids
  of the D1C monsters' learn-list skills and the target ids of those skills, measured with the kit's simulator) must
  exist, because a missing id falls back to the bank's first animation (id 0, empty; ``requiredmotions``).  The ids a
  body lacks are filled from its own motions, never from donor art:
    - the hit reaction pages 1141..1267 are D5's own reaction stubs (the structure 26 of 69 clean monster banks use:
      control keys + a shake/knockback transform + one 0x100 key nesting the bank's 1061/1067), copied from a clean
      D5 monster bank, so they show the body's own hurt pose 1061/1067 (D1C state 5);
    - every other missing id is an alias of the body's closest own motion (``ALIASES``: the normal attack 2071/2077
      plays the body's attack 1071/1077 = D1C state 6, ...) or, when the body has nothing close, the stand 1/7 (held);
* D1C replaces a cell's palette index with the unit's palette byte (rule D1C-SPR-04); D5 adds the colour variant to
  it, so the cells' palette indices are zeroed (bodies 2500 and 2580 carry non-zero ones);
* palettes padded to ``PALETTES`` with copies of palette 0 (the count every installed D1C monster bank has).

Everything is labelled per id (``origin``): source / nested <id> / alias of <id> / held <id>.  The bank's page count
is the body's own (a shape change against the flattened banks; the importer declares it).
"""
from __future__ import annotations

import copy

from . import anm, requiredmotions

PALETTES = 10
HIT_PAGES = tuple(i for base in range(1140, 1270, 10) for i in (base + 1, base + 7))      # 1141/1147 .. 1261/1267
HURT = (1061, 1067)
STAND = (1, 7)
# Caster motion ids the learn-list skills of the 28 installed D1C monster packs put on the caster, and target motion ids
# of the same skills (kit simulator choreo.simulate through skillmotions.Survey, 2026-11-26, D1CMONRIG1-REPORT.md).
CASTER_MEASURED = (11, 17, 1001, 1007, 1021, 1027, 1031, 1037, 1041, 1047, 1051, 1057, 1061, 1067, 1111, 1117, 1121,
                   1127, 1501, 1507, 1521, 1527, 1531, 1537, 1541, 1547, 2001, 2007, 2011, 2017, 2021, 2027, 2061, 2067,
                   2071, 2077, 3071, 3077, 4001, 4007, 4011, 4017, 4021, 4027, 4031, 4037, 7011, 7017)
TARGET_MEASURED = (1001, 1007, 1061, 1067) + HIT_PAGES
COMMON = (1501, 1507, 1511, 1517, 1521, 1527)     # requiredmotions 'common' (50-90 % of clean monster banks), both views
# ids the flattened (donor-template) banks of the 28 installed D1C monster packs carry beyond the sets above: the
# donor's own D5 monster skill motions 1551..1597 / 1601..1637 and 8000 (in 32 of 69 clean monster banks).  No measured
# skill asks for them; they are kept so a rebuild drops no id the installed bank had (scoreboard: no removed rows).
TEMPLATE_KEPT = tuple(i for base in range(1550, 1600, 10) for i in (base + 1, base + 7)) + \
    tuple(i for base in range(1600, 1640, 10) for i in (base + 1, base + 7)) + (8000,)
# front id -> the body's own motions to try, in order (back view: every id + 6).  The last resort is the stand (held).
# Evidence: D1C's state table (source reader motions.json state_table: state 0 1001 idle, 4 1501, 5 1061 hurt,
# 6 1071 attack, 8 1091), D1CRIG1's humanoid twin table (D5 4001 = D1C 1601, D5 1101/1111 = D1C 1091), d1cart's
# rendered tags (1121 and 1501 both 'squat').  Rows marked (inferred) are by analogy only.
ALIASES = {
    2071: (1071, 2001),          # D5 monster normal attack (motion 207) -> D1C state 6 attack
    1111: (1091,),               # humanoid twin: D5 1111 = D1C 1091
    1121: (1501,),               # d1cart tags both 'squat' (inferred)
    1511: (1501,), 1521: (1501,), 1531: (1501,), 1541: (1501,),     # same 15x1 family (inferred)
    4001: (1601,),               # humanoid twin: D5 4001 = D1C 1601
    4011: (1611, 1601), 4021: (1621, 1601), 4031: (1631, 1601),     # by position (inferred)
    1021: (1061,), 1031: (1061,),                                   # d1cart tags 1021/1031/1061 'damage'
    1051: (1001,),               # d1cart tags 1051 'wait' like 1001
    1551: (1501,), 1561: (1501,), 1571: (1501,), 1581: (1501,), 1591: (1501,),   # same 15x1 family (inferred)
    1601: (1501,), 1611: (1601, 1501), 1621: (1601, 1501), 1631: (1601, 1501),   # (inferred)
}


def requested() -> list:
    """sorted animation ids a D1C monster bank must hold (``REQUESTED`` in the module docstring)"""
    ids = (set(requiredmotions.required(1)) | set(CASTER_MEASURED) | set(TARGET_MEASURED) | set(COMMON)
           | set(TEMPLATE_KEPT))
    return sorted(ids)


def must_draw(own_ids=()):
    """requested ids that must put a picture on screen: all but 0 and a template-kept id the body carries itself
    (its own motion of that id, drawn or not, is the source's: D1C body 8000 is an empty one-key motion)"""
    own = set(own_ids)
    return [a for a in requested() if a and not (a in TEMPLATE_KEPT and a in own)]


class RigError(ValueError):
    pass


def monster_body(character_id: int, body: anm.AnmFile):
    """(True, '') when D1C draws this character as an HD monster from its own body block; else (False, why)."""
    from . import d1crig
    if not d1crig.hd_owner(character_id):
        return False, f'character {character_id} is drawn with classic sprites in D1C (FUN_7100045a70 = 0)'
    if d1crig.humanoid_on_block1(character_id):
        return False, f'character {character_id} is a block-1 humanoid in D1C (the humanoid rig, D1CRIG1)'
    if len(body.blocks) != 1:
        return False, 'body file is not one block'
    ids = {a.id for a in body.blocks[0].animations}
    if not {1, 7} <= ids:
        return False, 'body has no stand 1/7'
    if len(body.palettes) > PALETTES or len(body.palettes) != len(body.blocks[0].palette_infos):
        return False, f'body has {len(body.palettes)} palettes / {len(body.blocks[0].palette_infos)} rows'
    return True, ''


def _pick(own, choices, back):
    for c in choices:
        c = c + 6 if back else c
        if c in own:
            return c
    return None


def draws(f: anm.AnmFile, aid: int) -> bool:
    """True when animation ``aid`` puts an opaque pixel on screen at one of its key times (game view, stubs nested)"""
    import numpy as np
    for t in anm.frame_times(f, ('id', aid)):
        its = anm.evaluate(f, ('id', aid), t, nested=True, game=True)
        if any(it.cell.w and it.cell.h for it in its):
            img, _ = anm.render_items(f, its, 0)
            if (np.asarray(img)[..., 3] > 16).any():
                return True
    return False


def plan(own_ids, want=None, empty=()):
    """{missing id: (kind, source id)} for a body holding ``own_ids``; kind 'nested' (hit page stub on 1061/1067),
    'alias' (the body's close motion) or 'held' (the stand).  ``empty``: own ids that draw nothing at any key (D1C
    draws nothing there either); a requested one is filled like a missing id (its source motion is an empty one)."""
    empty = set(empty)
    own = set(own_ids) - empty
    out = {}
    for aid in (want if want is not None else requested()):
        if aid in own or aid == 0:
            continue
        back = aid % 10 == 7
        front = aid - 6 if back else aid
        if aid in HIT_PAGES:
            out[aid] = ('nested', HURT[1] if back else HURT[0])
            continue
        src = _pick(own, ALIASES.get(front, ()), back)
        if src is not None:
            out[aid] = ('alias', src)
        else:
            out[aid] = ('held', STAND[1] if back else STAND[0])
    return out


def _copy_subtree(dst: anm.AnmBlock, src: anm.AnmBlock, root: int, retarget=None):
    """Append the node tree of ``src`` animation root ``root`` (a stub: no cells) to ``dst``; -> new root index.
    Transforms, pivots, colours and params are appended too; nested / linked animation ids pass through
    ``retarget`` (id -> id)."""
    order = [ni for ni, _, _ in src.walk(root)]
    if sorted(order) != list(range(min(order), max(order) + 1)) or min(order) != root:
        raise RigError(f'stub at node {root} is not one contiguous node run')
    remap = {o: len(dst.nodes) + i for i, o in enumerate(sorted(order))}
    for o in sorted(order):
        n = copy.deepcopy(src.nodes[o])
        ks = src.node_keys(src.nodes[o])
        n.first_key = len(dst.keys) if ks else -1
        n.num_keys = len(ks)
        n.child = remap[n.child] if n.child >= 0 else -1
        n.next = remap[n.next] if n.next >= 0 else -1
        for k in ks:
            k = copy.deepcopy(k)
            if k.cell:
                raise RigError(f'stub at node {root} draws a cell')
            x = copy.deepcopy(anm._get(src.transforms, k.xform, anm._IDENT))
            npts = 4 if n.mesh else 1
            pivots = [copy.deepcopy(anm._get(src.pivots, x.pivot + j, anm.Pivot(0, 0))) for j in range(npts)]
            x.pivot = len(dst.pivots)
            dst.pivots.extend(pivots)
            k.xform = len(dst.transforms)
            dst.transforms.append(x)
            col = copy.deepcopy(anm._get(src.colors, k.color, anm._WHITE))
            k.color = len(dst.colors)
            dst.colors.append(col)
            if 0 <= k.param < len(src.params):
                v = src.params[k.param]
                v = (retarget or {}).get(v, v)
                k.param = len(dst.params)
                dst.params.append(v)
            else:
                raise RigError(f'stub at node {root} has a key with no param record')
            dst.keys.append(k)
        dst.nodes.append(n)
    if len(dst.keys) > 0x7FFF or len(dst.nodes) > 0x7FFF:
        raise RigError('node or key table past the i16 index range')
    return remap[root]


def hit_stubs(block: anm.AnmBlock):
    """{page id: root} of ``block``'s reaction pages that are stubs nesting 1061/1067 (a clean D5 monster bank)."""
    out = {}
    for a in block.animations:
        if a.id not in HIT_PAGES:
            continue
        if anm.animation_info(block, a)['layers']:
            continue
        nests = {block.params[k.param] for ni, _, _ in block.walk(a.root) for k in block.node_keys(block.nodes[ni])
                 if anm.is_nested(k) and 0 <= k.param < len(block.params)}
        if nests == {HURT[1] if a.id % 10 == 7 else HURT[0]}:
            out[a.id] = a.root
    return out


def build_bank(body: anm.AnmFile, sprite_id: int, stub_block: anm.AnmBlock, palettes: int = PALETTES,
               zero_cell_palettes: bool = True, report: dict | None = None) -> anm.AnmFile:
    """The D1C monster rig bank for ``sprite_id``: the body block as is + D5 ids it lacks (``plan``), cell palette
    indices zeroed (D1C-SPR-04), palettes padded with copies of palette 0.  ``stub_block``: a clean D5 monster bank
    block whose 26 reaction pages are stubs on 1061/1067 (``hit_stubs``)."""
    if len(body.blocks) != 1 or not body.textures:
        raise RigError('the body must be one block with pages')
    stubs = hit_stubs(stub_block)
    if set(stubs) != set(HIT_PAGES):
        raise RigError(f'stub bank {stub_block.id} lacks reaction-page stubs {sorted(set(HIT_PAGES) - set(stubs))[:6]}')
    out = copy.deepcopy(body)
    b = out.blocks[0]
    b.id = int(sprite_id)
    own = [a.id for a in b.animations]
    roots = {a.id: a.root for a in b.animations}
    want = requested()
    asked = set(want) - set(TEMPLATE_KEPT)          # template-kept ids are only filled when absent, never replaced
    empty = [a for a in own if a in asked and a and not draws(body, a)]
    todo = plan(own, want, empty)
    # stand-ins for the nested pages' target first (1061/1067 may itself be an alias on a stand-only body)
    for aid, (kind, src) in sorted(todo.items(), key=lambda t: t[1][0] == 'nested'):
        if kind == 'nested':
            if src not in roots:
                raise RigError(f'page {aid} nests {src}, which the bank does not hold')
            root = _copy_subtree(b, stub_block, stubs[aid])
        else:
            root = roots[src]
        if aid in roots:                      # an own motion that draws nothing (D1C draws nothing there either)
            b.animations = [a for a in b.animations if a.id != aid]
        b.animations.append(anm.Animation(aid, root))
        roots[aid] = root
    b.animations.sort(key=lambda a: a.id)
    zeroed = 0
    if zero_cell_palettes:
        for i, c in enumerate(b.cells):
            if c.pal:
                b.cells[i] = anm.Cell(c.tex, 0, c.unk2, c.flags, c.x, c.y, c.w, c.h, c.unk8)
                zeroed += 1
    pals = list(out.palettes)
    infos = list(b.palette_infos)
    if not pals or len(pals) != len(infos):
        raise RigError('body palettes and palette rows disagree')
    while len(pals) < palettes:
        pals.append(copy.deepcopy(pals[0]))
        infos.append(copy.deepcopy(infos[0]))
    b.palette_infos = infos
    out.palettes = pals
    b.fix_virtual_offsets()
    out = anm.parse(out.to_bytes())          # recompute offsets; proves the bank serialises
    if report is not None:
        origin = {str(a): 'source' for a in own}
        for aid, (kind, src) in todo.items():
            origin[str(aid)] = {'nested': f'nested {src}', 'alias': f'alias of {src}', 'held': f'held {src}'}[kind] + (
                ' (source motion draws nothing)' if aid in empty else '')
        report.update(sprite=int(sprite_id), source_motions=len(own), added=len(todo), empty_replaced=sorted(empty),
                      nested=sorted(a for a, (k, _) in todo.items() if k == 'nested'),
                      aliases={str(a): s for a, (k, s) in sorted(todo.items()) if k == 'alias'},
                      held={str(a): s for a, (k, s) in sorted(todo.items()) if k == 'held'},
                      cell_palettes_zeroed=zeroed, pages=[(t.width, t.height) for t in out.textures],
                      indexed=[bool(t.indexed) for t in out.textures],
                      source_palettes=len(body.palettes), palettes=len(out.palettes),
                      animations=len(out.blocks[0].animations), stub_bank=int(stub_block.id),
                      origin=dict(sorted(origin.items(), key=lambda t: int(t[0]))))
    return out
