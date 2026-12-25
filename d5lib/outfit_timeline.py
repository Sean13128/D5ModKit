"""DRPGHUM2: the DRPG humanoid timeline (drpgmap.apply_timeline) for outfit packs that are already built.

An outfit pack's animation bank (`anm<N>`, its copy `anm<N+1>`, `patches/outfits/source_<N>.anm`) is drpgmap.build's
output.  A rebuild from the kit's DRPG art does not give the installed bytes (the sprite pages are packed again), so a
full `tools/drpg_outfits.py build --rebuild` would change the art of a shipped pack.  This module keeps the installed
art and takes only the animation tables from a timeline build:

    timeline bank  =  drpgmap.build(..., timeline=<look timeline>)         animations / nodes / keys / transforms ...
                      + installed bank                                     cells, pivots, texture + palette data, pad

It is only used when the build WITHOUT a timeline has the same animation tables as the installed bank (`gate`): then
the pack was built by this code path and the art attributes are the only difference.
"""
import copy
import numpy as np

from . import anm

ART_BLOCK = ("cells", "texture_infos", "palette_infos", "pad")      # pivots: installed ones + the build's appended ones
ART_FILE = ("textures", "palettes")


def _same(x, y):
    try:
        r = x == y
        return bool(np.all(r))
    except Exception:
        return False


def tables_equal(a, b):
    """every animation-side attribute of two banks is equal (the art attributes are not compared)"""
    ba, bb = a.blocks[0], b.blocks[0]
    for k, v in vars(ba).items():
        if k in ART_BLOCK or k in ("id", "pivots"):
            continue
        if not _same(v, getattr(bb, k)):
            return False
    for k in ("hdr_unk", "trailing"):
        if not _same(getattr(a, k), getattr(b, k)):
            return False
    return len(ba.cells) == len(bb.cells) and len(ba.pivots) == len(bb.pivots)   # pivot VALUES follow the art (1-2 px)


def tables_near(a, b):
    """the looser gate (tier "near"): the same animations, nodes and key list (time, flags, cell, colour, parameter) and the same
    number of cells and pivots; only the transform table (x, y offsets and their dedupe) may differ.  That happens when the
    kit's DRPG art differs from the art the pack was built from by a pixel or two: transform values follow the cell
    geometry, so a rebuild of the plain bank is not byte-equal although it is the same pose table."""
    ba, bb = a.blocks[0], b.blocks[0]
    if not (_same(ba.animations, bb.animations) and _same(ba.nodes, bb.nodes)):
        return False
    if len(ba.keys) != len(bb.keys) or len(ba.cells) != len(bb.cells) or len(ba.pivots) != len(bb.pivots):
        return False
    return all((x.time, x.flags, x.cell, x.color, x.param) == (y.time, y.flags, y.cell, y.color, y.param)
               for x, y in zip(ba.keys, bb.keys))


def with_installed_art(built, installed):
    """`built`'s animation tables on `installed`'s art; the id stays the installed bank's.  The pivot table is the
    installed one, then the pivots the timeline build appended (the plain build's first entries are a prefix of
    the timeline build's, asserted by the caller)"""
    out = copy.deepcopy(built)
    n = len(installed.blocks[0].pivots)
    out.blocks[0].pivots = copy.deepcopy(installed.blocks[0].pivots) + list(built.blocks[0].pivots[n:])
    for k in ART_BLOCK:
        setattr(out.blocks[0], k, copy.deepcopy(getattr(installed.blocks[0], k)))
    for k in ART_FILE:
        setattr(out, k, copy.deepcopy(getattr(installed, k)))
    out.blocks[0].id = installed.blocks[0].id
    return out


def timeline_bank(fs, uid, ref_sprite, N, installed, log=lambda *a: None, roots=None):
    """(bank bytes, report) for the outfit of DRPG unit `uid` (sprite N, built on vanilla sprite `ref_sprite`) with the
    unit's source timeline on the installed art `installed` (an AnmFile).  Raises ValueError when the build without a
    timeline does not reproduce the installed animation tables, or the unit has no timeline file."""
    from . import drpgmap
    tl = drpgmap.load_timeline(uid)
    if tl is None:
        raise ValueError(f"DRPG unit {uid}: no timeline file")
    known = int(uid) in drpgmap.load_hands()
    kw = dict(log=log, roots=roots, auto_hands=not known, specials=True)
    base, _ = drpgmap.build(fs, uid, ref_sprite, N, **kw)
    if tables_equal(base, installed):
        tier = "exact"
        kept = with_installed_art(base, installed)
        if kept.to_bytes() != installed.to_bytes():
            raise ValueError(f"DRPG unit {uid}: installed art spliced on the plain build is not the installed bank")
    elif tables_near(base, installed):
        tier = "near"
    else:
        tier = "graft"          # decided below: needs the timeline build to know which animations it rewrites
    built, rep = drpgmap.build(fs, uid, ref_sprite, N, timeline=tl, **kw)
    nb = len(base.blocks[0].pivots)
    if len(built.blocks[0].cells) != len(installed.blocks[0].cells) or built.blocks[0].pivots[:nb] != base.blocks[0].pivots:
        raise ValueError(f"DRPG unit {uid}: the timeline build changed cells or the first {nb} pivots")
    graft = None
    if tier == "graft":
        touched = differing_animations(base, built)
        every = {a.id for a in base.blocks[0].animations} | {a.id for a in installed.blocks[0].animations}
        if not same_but_in(base, installed, every - touched):
            raise ValueError(f"DRPG unit {uid}: the build without a timeline does not reproduce the installed animations, nodes or keys")
        graft = sorted(differing_animations(base, installed))
    out = with_installed_art(built, installed)
    if graft:
        out = graft_animations(out, installed, graft)       # the installed idle weapon grips etc. stay as installed
    rep = dict(rep, tier=tier, grafted_from_installed=graft)
    return out, rep


# ---------------------------------------------------------------------------------------------- TECDRPG1: the graft tier
def _subtree(b, root):
    order, stack, seen = [], [root], set()
    while stack:
        i = stack.pop()
        if i < 0 or i in seen or i >= len(b.nodes):
            continue
        seen.add(i)
        order.append(i)
        n = b.nodes[i]
        stack.append(n.next)
        stack.append(n.child)
    return order


def animation_signature(b, aid):
    """what one animation does, without any table index: per node (in tree order) its id and flags and its keys' time, flags,
    cell, colour and parameter.  Equal signatures = the same pose table (transform values may follow the art by a pixel)."""
    an = next((a for a in b.animations if a.id == aid), None)
    if an is None or an.root < 0:
        return None
    out = []
    for i in _subtree(b, an.root):
        n = b.nodes[i]
        ks = b.keys[n.first_key:n.first_key + n.num_keys] if n.first_key >= 0 else []
        out.append((n.id, n.flags, n.mesh, tuple((k.time, k.flags, k.cell, k.color, k.param) for k in ks)))
    return tuple(out)


def differing_animations(a, b):
    """ids of the animations whose signature differs between two banks (an animation on one side only counts)"""
    ba, bb = a.blocks[0], b.blocks[0]
    ids = {x.id for x in ba.animations} | {x.id for x in bb.animations}
    return {i for i in ids if animation_signature(ba, i) != animation_signature(bb, i)}


def same_but_in(plain, installed, allowed):
    """tier "graft": the plain build differs from the installed bank only in animations `allowed` (the ones the timeline
    does not rewrite) and in nothing else the near gate looks at"""
    ba, bb = plain.blocks[0], installed.blocks[0]
    if len(ba.cells) != len(bb.cells) or len(ba.pivots) != len(bb.pivots) or len(ba.animations) != len(bb.animations):
        return False
    d = differing_animations(plain, installed)
    return bool(d) and d <= set(allowed)


def graft_animations(built, installed, aids):
    """`built` (a timeline bank on the installed art) with the animations `aids` taken from the installed bank: their node
    trees, keys, transforms, colours and parameters are appended to built's tables and the animation points at the copy
    (the old tree stays as unused nodes).  The installed pivot / cell tables are already built's own prefix."""
    out = copy.deepcopy(built)
    b, s = out.blocks[0], installed.blocks[0]
    xcache, ccache = {}, {}

    def xf(i):
        if i not in xcache:
            xcache[i] = len(b.transforms)
            b.transforms.append(copy.deepcopy(s.transforms[i]))
        return xcache[i]

    def col(i):
        if i < len(b.colors) and b.colors[i] == s.colors[i]:
            return i
        if i not in ccache:
            ccache[i] = len(b.colors)
            b.colors.append(copy.deepcopy(s.colors[i]))
        return ccache[i]

    # parameters: identical tables need no remap; otherwise the installed table is appended whole and the copied keys shift
    par_off = 0 if list(b.params[:len(s.params)]) == list(s.params) else None
    if par_off is None:
        par_off = len(b.params)
        b.params += list(s.params)

    def par(i):
        return i + par_off if 0 <= i < len(s.params) else i

    for aid in sorted(aids):
        sa = next(a for a in s.animations if a.id == aid)
        order = _subtree(s, sa.root)
        remap = {i: len(b.nodes) + k for k, i in enumerate(order)}
        for i in order:
            n = copy.copy(s.nodes[i])
            if n.first_key >= 0 and n.num_keys:
                first = len(b.keys)
                for k in s.keys[n.first_key:n.first_key + n.num_keys]:
                    k = copy.copy(k)
                    k.xform, k.color = xf(k.xform), col(k.color)
                    if k.flags & 0xFF00:          # nested / attachment keys index the table; control keys hold an animation id
                        k.param = par(k.param)
                    b.keys.append(k)
                n.first_key = first
            n.child = remap.get(n.child, -1) if n.child >= 0 else -1
            n.next = remap.get(n.next, -1) if n.next >= 0 else -1
            b.nodes.append(n)
        ba = next(a for a in b.animations if a.id == aid)
        ba.root = remap[sa.root]
    return out


# ------------------------------------------------------------------------------------- TECDRPG5: option source_true for outfits
def source_true_bank(fs, uid, ref_sprite, N, log=lambda *a: None, roots=None, source_grips=False):
    """(full-colour bank, report) of outfit look `uid` built with its timeline and drpgmap's option source_true (TECDRPG3/4: jump on
    the source arc, stand / hurt placed and shaken per look, attacks' hop, resampled cells, the source idle clock) on the look's own
    DRPG art.  Unlike timeline_bank this does NOT keep the installed art: the option adds cells (resampled drawings, idle frames
    no donor cell matches), so the bank's cells, pivots and sprite pages are new and the installed pages cannot carry them
    (TECDRPG3 measured the installed art's hand colour as the remaining difference on the front hurt).  The caller writes the
    pack's files from it as tools/drpg_outfits.py build does (source_<N>.anm = this bank, anm N = its colour repartition, anm N+1
    = anm N with id N+1, the stand icons repainted).  Raises ValueError when the look has no timeline file or no offsets."""
    from . import drpgmap
    tl = drpgmap.load_timeline(uid)
    if tl is None:
        raise ValueError(f"DRPG unit {uid}: no timeline file")
    if not (tl.get("offsets_source_true") or tl.get("offsets")):
        raise ValueError(f"DRPG unit {uid}: the timeline file has no per-look offsets (tools/drpg_humanoid_offsets.py --per-look)")
    known = int(uid) in drpgmap.load_hands()
    built, rep = drpgmap.build(fs, uid, ref_sprite, N, log=log, roots=roots, auto_hands=not known, specials=True,
                               timeline=tl, source_true=True,
                               source_grips=drpgmap_grips(uid) if source_grips else None)
    return built, dict(rep, tier="source_true", grafted_from_installed=None)


def drpgmap_grips(uid):
    """DRPGGRIP1: the look's source grips file (d5lib/data/humanoid_grips_src), or None"""
    from . import drpggrips
    return drpggrips.load(uid)


def drop_faint(full, split, level):
    """TECDRPG8: texels whose colour in the full-colour bank has alpha `level` or less (of 255) become empty in both banks -> how many.
    Compression leaves nearly invisible blocks beside thin strands (Transcendent Adell's hair tip, source alpha 9 of 255); the colour
    split keeps few shades and merges them into a half solid one (13 -> 133), which drew a dark square.  Done after the split, so no
    other texel and no palette changes.  Asked for by the timeline file's "drop_faint"."""
    al = anm.get_palette(full, 0)[:, 3]
    faint = (al > 0) & (al <= level)
    n = 0
    for i, t in enumerate(full.textures):
        if not t.indexed:
            continue
        ix = anm.texture_indices(full, i)
        m = faint[ix] & (ix > 0)
        if m.any():
            split.textures[i].data = np.where(m, 0, anm.texture_indices(split, i)).astype(np.uint8).tobytes()
            t.data = np.where(m, 0, ix).astype(np.uint8).tobytes()
            n += int(m.sum())
    return n


def _place_on(i, body):
    """(dx, dy) of draw item i in the cell of draw item `body`, or None when it is not drawn 1:1 with it (rotated copies of a spin
    attack count when both are turned alike)"""
    q, c = np.asarray(body.quad, float), body.cell
    if not (c.w and c.h):
        return None
    m = np.array([(q[1] - q[0]) / c.w, (q[3] - q[0]) / c.h]).T
    if abs(np.linalg.det(m)) < 1e-6:
        return None
    p = np.linalg.solve(m, (np.asarray(i.quad, float) - q[0]).T).T
    if np.abs(p[2] - p[0] - (i.cell.w, i.cell.h)).max() > 0.5 or abs(p[1][1] - p[0][1]) > 0.5:
        return None
    return int(round(p[0][0])), int(round(p[0][1]))


def hand_from_body(a, motions, outline=None):
    """TECDRPG8: the hand pieces of `motions` (over the body and the weapon's grip, or behind the body in the stand) take their texels
    from the body drawing they lie on: the same outline, the body's own colour indices, empty where the body is.
    -> {piece cell: texels changed}.
    The loose hand pieces of a source sheet are cut for another pose of some looks (a glove over a bare hand, a wider gauntlet, an arm
    with a fur collar), so the piece drew a second hand or a third arm over a body picture that holds the hand already.  Cells, pages,
    keys and palettes stay.  ValueError when a piece is shared by two body drawings or places, or is not drawn 1:1.  Asked for by the
    timeline file's "hand_from_body": [motion ids]; a motion that shares the piece (the counter attacks) follows.
    outline ("hand_outline" {motion id: {tick: [dx, dy]}}): the piece shown at that tick has its outline moved inside its cell, for a
    look whose piece lies beside the hand: without it the piece would draw clothes, not the hand, over the weapon's grip."""
    b = a.blocks[0]
    uses, wanted, move = {}, set(), {}
    outline = {int(i): {int(t): v for t, v in d.items()} for i, d in (outline or {}).items()}
    for an in b.animations:
        for t in sorted(set(anm.frame_times(a, ("id", an.id)))):
            items = anm.evaluate(a, ("id", an.id), t, nested=True, game=True)
            big = max((i.cell.w * i.cell.h for i in items), default=0)
            bodies = [i for i in items if i.cell.w * i.cell.h == big]
            for i in items:
                if i.cell.w * i.cell.h == big:
                    continue
                at = [(x.key.cell, p) for x in bodies for p in [_place_on(i, x)] if p is not None]
                uses.setdefault(i.key.cell, set()).add(at[0] if at else (bodies[0].key.cell, None))
                if an.id in motions:
                    wanted.add(i.key.cell)
                    if t in outline.get(an.id, ()):
                        move[i.key.cell] = outline[an.id][t]
    rect = lambda c: (b.tex_base + c.tex, c.x, c.y, c.x + c.w, c.y + c.h)         # noqa: E731
    hit = lambda p, q: p[0] == q[0] and p[1] < q[3] and q[1] < p[3] and p[2] < q[4] and q[2] < p[4]      # noqa: E731
    out = {}
    for pc in sorted(wanted):
        if len(uses[pc]) != 1 or next(iter(uses[pc]))[1] is None:
            raise ValueError(f"hand piece {pc} is drawn over {sorted(uses[pc], key=str)}: it cannot take one body drawing's texels")
        (bc, (dx, dy)), = uses[pc]
        p, c = b.cells[pc], b.cells[bc]
        if any(hit(rect(p), rect(o)) for n, o in enumerate(b.cells) if n != pc and o.w and o.h):
            raise ValueError(f"hand piece {pc} shares its texels with another cell")
        tp, tb = b.tex_base + p.tex, b.tex_base + c.tex
        ix, src = anm.texture_indices(a, tp).copy(), anm.texture_indices(a, tb)
        old = ix[p.y:p.y + p.h, p.x:p.x + p.w]
        new = np.zeros_like(old)
        x0, y0, x1, y1 = max(0, -dx), max(0, -dy), min(p.w, c.w - dx), min(p.h, c.h - dy)
        if x1 > x0 and y1 > y0:
            new[y0:y1, x0:x1] = src[c.y + dy + y0:c.y + dy + y1, c.x + dx + x0:c.x + dx + x1]
        mx, my = move.get(pc, (0, 0))
        mask = np.zeros(old.shape, bool)
        mask[max(0, my):p.h + min(0, my), max(0, mx):p.w + min(0, mx)] = \
            (old != 0)[max(0, -my):p.h - max(0, my), max(0, -mx):p.w - max(0, mx)]
        new[~mask] = 0
        out[pc] = int((new != old).sum())
        ix[p.y:p.y + p.h, p.x:p.x + p.w] = new
        a.textures[tp].data = ix.astype(np.uint8).tobytes()
    return out


def bank_shape(a):
    """the counts that make a bank's shape (TECDRPG5 reports them before / after per look)"""
    b = a.blocks[0]
    return dict(cells=len(b.cells), textures=[(t.width, t.height) for t in b.texture_infos], palettes=len(b.palette_infos),
                transforms=len(b.transforms), pivots=len(b.pivots), keys=len(b.keys), nodes=len(b.nodes),
                animations=len(b.animations))
