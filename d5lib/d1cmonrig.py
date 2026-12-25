"""D1C monster source rig: a Disgaea 1 Complete monster body shipped as its own Disgaea 5 bank (D1CMONRIG1, 2026-11-26).

A D1C HD monster (a character D1C draws with the HD ANM owner but not on the shared humanoid block 1:
``d1crig.hd_owner`` True, ``d1crig.humanoid_on_block1`` False) carries its own motion set in its body block.  The stand, walk, idle and hurt ids
(1/7, 11/17, 1001/1007, 1061/1067) mean the same in both games; the action ids do not (``ALIASES``).  The block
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
    - every other missing id is an alias of the body's own motion for the same job (``ALIASES``: the normal attack
      2071/2077 plays D1C's 1501/1507, the cast 1091/1097 D1C's 1071/1077, ...) or, when the body has nothing close,
      the stand 1/7 (held);
* an own motion may sit under an id D5 uses for another job.  It stays, unless ``REPLACED`` names it;
* D1C replaces a cell's palette index with the unit's palette byte (rule D1C-SPR-04); D5 adds the colour variant to
  it, so the cells' palette indices are zeroed (bodies 2500 and 2580 carry non-zero ones);
* palettes padded to ``PALETTES`` with copies of palette 0 (the count every installed D1C monster bank has).

Everything is labelled per id (``origin``): source / nested <id> / alias of <id> / held <id> / replaced by <id>.  The
bank's page count is the body's own (a shape change against the flattened banks; the importer declares it).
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
# Rows marked NIS are measured: the monsters NIS shipped in both games draw the same cells under the two ids
# (docs/IMPORT_GATES.md, "What a D1C monster motion number means").  Rows marked (inferred) are by analogy only.
ALIASES = {
    2071: (1501,),               # NIS: normal attack.  D1C script.dat 2100000 + character asks for 1501
    1091: (1071,),               # NIS: casting a spell (D1C state 6)
    3071: (2031, 1501),          # NIS: monster skill pose 307
    1111: (1091,),               # humanoid twin: D5 1111 = D1C 1091 (inferred for monsters)
    1121: (1501,),               # d1cart tags both 'squat' (inferred)
    1511: (1501,), 1521: (1501,), 1531: (1501,), 1541: (1501,),     # same 15x1 family (inferred)
    4001: (2001,), 4011: (2011,), 4021: (2021,),                    # NIS: monster skill poses 400, 401, 402
    4031: (1631, 1601),          # by position (inferred)
    1021: (1061,), 1031: (1061,),                                   # d1cart tags 1021/1031/1061 'damage'
    1051: (1001,),               # d1cart tags 1051 'wait' like 1001
    1551: (1501,), 1561: (1501,), 1571: (1501,), 1581: (1501,), 1591: (1501,),   # same 15x1 family (inferred)
    1601: (1501,), 1611: (1601, 1501), 1621: (1601, 1501), 1631: (1601, 1501),   # (inferred)
}
# D1C character -> the motion its own normal attack event (script.dat 2100000 + character) plays instead of 1501
ATTACKS = {2200: 2031}           # Thursday
# D1C character -> {D5 id: own motion shown there}: the body's own motion of that id does another job, D5 plays the id
# and none of the character's skills asks for it.  Body 2610 (the five Prism characters): 1091 is D1C's lift, D5's
# cast.  Kept on purpose: 1111 on body 2190 (NIS kept it: clean anm02180 1111 = D1C 1111, cells and times), 3071 on
# 3130 (its skills 29143-29145 ask for it) and on 2905, 1121 on 2901 (nothing D5 plays on them asks; no NIS twin).
REPLACED = {c: {1091: 1071} for c in (2611, 2612, 2613, 2614, 2615)}
# D1C character -> {D5 id: (own motion, key time)}: a D5 slot that is one still drawing the body has inside another motion.
# 1121 (pose 112, crouch): of the 5 D1C monster bodies NIS shipped in D5 with the same art, 4 (2130, 2160, 2190, 2210)
# draw there the crouch of D1C's take-off 1021 / 1031, as a still, never the attack ``ALIASES`` guesses.  Applied where the
# drawing was looked at: body 2610 (the five Prism characters), whose attack swings a sword.  (D1CMOT1, 2026-12-22)
STILLS = {c: {1121: (1031, 2)} for c in (2611, 2612, 2613, 2614, 2615)}
# The last reaction page shows the hurt drawing lowered.  D5 sets the distance per monster (10..128 px), so the
# stub bank's own (-14, 80) / (-4, 88) fits only its body.  {D1C body: ((x, y) front, (x, y) back)} as NIS set it on
# the same art (clean anm02160, 02140, 02180, 02010 / 02220); every other body: ``DROP_CENTRE``.
DROP_PAGES = (1261, 1267)
NIS_DROPS = {2130: ((0, 32), (0, 32)), 2160: ((-3, 84), (0, 87)), 2190: ((-14, 80), (-4, 88)),
             2210: ((-4, 51), (-5, 47)), 2220: ((-4, 51), (-5, 47))}
# median height of the lowered drawing's middle over the 38 different clean D5 monsters that lower it, front and back (y down)
DROP_CENTRE = -15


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


def _box(f: anm.AnmFile, aid: int):
    """(top, bottom) of what animation ``aid`` draws at time 0, y down from the anchor; None when nothing"""
    import numpy as np
    its = anm.evaluate(f, ('id', aid), 0, nested=True, game=True)
    if not its:
        return None
    img, origin = anm.render_items(f, its, 0)
    ys = np.nonzero((np.asarray(img)[..., 3] > 16).any(axis=1))[0]
    return (int(ys[0] - origin[1]), int(ys[-1] + 1 - origin[1])) if len(ys) else None


def _drop(f: anm.AnmFile, body_id: int, page: int):
    """(x, y) the reaction page 1261 / 1267 moves the hurt drawing by; None when the body draws no hurt"""
    back = page % 10 == 7
    if body_id in NIS_DROPS:
        return NIS_DROPS[body_id][back]
    box = _box(f, HURT[back])
    return None if box is None else (0, round(DROP_CENTRE - (box[0] + box[1]) / 2))


def _still(b: anm.AnmBlock, root: int, time: int) -> int:
    """Append a one-picture motion showing what the motion at ``root`` shows at key time ``time``; -> its root index.
    The native layout of a still: control key 0x5 (hold) on the root, a container, one part per layer."""
    top = b.nodes[root].next if b.nodes[root].next >= 0 else b.nodes[root].child
    parts = []
    for ni, _, _ in b.walk(root):
        if ni in (root, top):
            continue
        n = b.nodes[ni]
        if n.child >= 0 or b.nodes[top].num_keys:
            raise RigError(f'motion at node {root} is not a flat set of layers')
        ks = [k for k in b.node_keys(n) if k.time <= time]
        if ks and ks[-1].flags & 0xFF00:
            raise RigError(f'motion at node {root} nests another one at {time}')
        if ks and ks[-1].cell:
            if ks[-1].time != time:
                raise RigError(f'motion at node {root} has no key at {time}')
            parts.append((n, ks[-1]))
    if not parts:
        raise RigError(f'motion at node {root} draws nothing at {time}')
    new = len(b.nodes)
    ctl = copy.deepcopy(b.nodes[root])
    ctl.first_key, ctl.num_keys, ctl.child, ctl.next = len(b.keys), 1, -1, new + 1
    k0 = copy.deepcopy(b.node_keys(b.nodes[root])[-1] if b.nodes[root].num_keys else parts[0][1])
    k0.time, k0.flags, k0.cell = 0, 5, 0
    b.keys.append(k0)
    box = copy.deepcopy(b.nodes[top])
    box.first_key, box.num_keys, box.child, box.next = -1, 0, new + 2, -1
    b.nodes += [ctl, box]
    for i, (n, k) in enumerate(parts):
        n, k = copy.deepcopy(n), copy.deepcopy(k)
        n.first_key, n.num_keys, n.child = len(b.keys), 1, -1
        n.next = len(b.nodes) + 1 if i + 1 < len(parts) else -1
        k.time, k.flags = 0, 0
        b.keys.append(k)
        b.nodes.append(n)
    if len(b.keys) > 0x7FFF or len(b.nodes) > 0x7FFF:
        raise RigError('node or key table past the i16 index range')
    return new


def plan(own_ids, want=None, empty=(), character=None):
    """{missing id: (kind, source id)} for a body holding ``own_ids``; kind 'nested' (hit page stub on 1061/1067),
    'alias' (the body's close motion), 'held' (the stand) or 'replaced' (``REPLACED``: an own motion D5 must not play
    under this id gives way to the named one) or 'still' (``STILLS``: one drawing of the named motion).  ``empty``: own ids that draw nothing at any key (D1C draws nothing
    there either); a requested one is filled like a missing id (its source motion is an empty one).  ``character``: the
    D1C character id, for ``ATTACKS``, ``REPLACED`` and ``STILLS``."""
    attack, replaced = ATTACKS.get(character), REPLACED.get(character, {})
    stills = STILLS.get(character, {})
    empty = set(empty)
    own = set(own_ids) - empty
    out = {}
    for aid in (want if want is not None else requested()):
        back = aid % 10 == 7
        front = aid - 6 if back else aid
        if aid in own and front in replaced and (src := _pick(own, (replaced[front],), back)) is not None:
            out[aid] = ('replaced', src)
            continue
        if aid in own or aid == 0:
            continue
        if aid in HIT_PAGES:
            out[aid] = ('nested', HURT[1] if back else HURT[0])
            continue
        if front in stills and (src := _pick(own, (stills[front][0],), back)) is not None:
            out[aid] = ('still', src)
            continue
        src = _pick(own, ((attack,) if attack and front == 2071 else ()) + ALIASES.get(front, ()), back)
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
               zero_cell_palettes: bool = True, report: dict | None = None, character: int | None = None) -> anm.AnmFile:
    """The D1C monster rig bank for ``sprite_id``: the body block as is + D5 ids it lacks (``plan``), cell palette
    indices zeroed (D1C-SPR-04), palettes padded with copies of palette 0.  ``stub_block``: a clean D5 monster bank
    block whose 26 reaction pages are stubs on 1061/1067 (``hit_stubs``).  ``character``: the D1C character id (``plan``)."""
    if len(body.blocks) != 1 or not body.textures:
        raise RigError('the body must be one block with pages')
    stubs = hit_stubs(stub_block)
    if set(stubs) != set(HIT_PAGES):
        raise RigError(f'stub bank {stub_block.id} lacks reaction-page stubs {sorted(set(HIT_PAGES) - set(stubs))[:6]}')
    out = copy.deepcopy(body)
    b = out.blocks[0]
    body_id = int(b.id)
    b.id = int(sprite_id)
    own = [a.id for a in b.animations]
    roots = {a.id: a.root for a in b.animations}
    own_roots = dict(roots)
    want = requested()
    asked = set(want) - set(TEMPLATE_KEPT)          # template-kept ids are only filled when absent, never replaced
    empty = [a for a in own if a in asked and a and not draws(body, a)]
    todo = plan(own, want, empty, character)
    drops = {}
    # stand-ins for the nested pages' target first (1061/1067 may itself be an alias on a stand-only body)
    for aid, (kind, src) in sorted(todo.items(), key=lambda t: t[1][0] == 'nested'):
        if kind == 'nested':
            if src not in roots:
                raise RigError(f'page {aid} nests {src}, which the bank does not hold')
            root = _copy_subtree(b, stub_block, stubs[aid])
            if aid in DROP_PAGES and (move := _drop(out, body_id, aid)) is not None:
                for ni, _, _ in b.walk(root):           # the copy has a transform of its own per key
                    for k in b.node_keys(b.nodes[ni]):
                        if anm.is_nested(k):
                            b.transforms[k.xform].x, b.transforms[k.xform].y = move
                drops[str(aid)] = list(move)
        elif kind == 'still':
            root = _still(b, own_roots[src], STILLS[character][aid - 6 if aid % 10 == 7 else aid][1])
        else:
            root = own_roots[src]             # the body's own motion, also when its id was replaced
        if aid in roots:                      # an own motion that draws nothing (as in D1C) or is REPLACED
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
            origin[str(aid)] = {'nested': f'nested {src}', 'alias': f'alias of {src}', 'held': f'held {src}',
                                'replaced': f'replaced by {src}', 'still': f'still of {src}'}[kind] + (
                ' (source motion draws nothing)' if aid in empty else '')
        report.update(sprite=int(sprite_id), source_motions=len(own), added=len(todo), empty_replaced=sorted(empty),
                      nested=sorted(a for a, (k, _) in todo.items() if k == 'nested'),
                      aliases={str(a): s for a, (k, s) in sorted(todo.items()) if k == 'alias'},
                      held={str(a): s for a, (k, s) in sorted(todo.items()) if k == 'held'},
                      replaced={str(a): s for a, (k, s) in sorted(todo.items()) if k == 'replaced'},
                      stills={str(a): s for a, (k, s) in sorted(todo.items()) if k == 'still'}, drops=drops,
                      cell_palettes_zeroed=zeroed, pages=[(t.width, t.height) for t in out.textures],
                      indexed=[bool(t.indexed) for t in out.textures],
                      source_palettes=len(body.palettes), palettes=len(out.palettes),
                      animations=len(out.blocks[0].animations), stub_bank=int(stub_block.id),
                      origin=dict(sorted(origin.items(), key=lambda t: int(t[0]))))
    return out
