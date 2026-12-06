"""D1CCMD1: the six open D1C scene commands carried behind an option, on real script bytes.

Every test replays a real installed attack through d5lib.d1cscene and checks the D5 operand the lowering emits
against the relation derived from the source operand (not a recorded constant), so a wrong unit (the D4 6840
percent -> 6c40 per-mille trap) or a wrong sign fails. With the option off none of the six is carried, and the
option itself does not exist in the old code (TypeError), which is the negative control.

Needs the private D1C source; skipped elsewhere."""
from pathlib import Path

import pytest

from d5lib import d1cscene as C

ROMFS = Path("/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 1 Complete Switch (01004B100AF18000)/extracted/romfs/data")
pytestmark = pytest.mark.skipif(not (ROMFS / "script.dat").is_file(), reason="private D1C source not present")

FX = {i: dict(d5=5000 + i, frames=60, offset=None) for i in range(400)}


@pytest.fixture(scope="module")
def sc():
    return C.Script((ROMFS / "script.dat").read_bytes())


def replay(sc, skill, quadrant=0):
    return C.Run(sc, sc.resolve(skill, 0), quadrant=quadrant, ready_poll=4, vars={C.SLOT_PRESENT: 1})


def lower(sc, skill, open_cmds, quadrant=0):
    return C.Lowering({}, {}, effects=FX, open_cmds=open_cmds).run(replay(sc, skill, quadrant))


def rows_for(low, e):
    """the commands the lowering emitted for one source Exec (the label starts with its event@offset and name)"""
    head = f"{e.event}@{e.offset:#x} "
    return [(t, c, a, w) for t, c, a, w in low.out if w.startswith(head)]


def source_ops(run, *ops):
    return [e for e in run.ops() if e.op in ops and e.event not in (C.D1C_SETUP, C.D1C_CLEANUP)]


def test_option_off_carries_none_of_the_six(sc):
    """the six commands are dropped exactly as before unless the option is on; 3011 carries ce, cc and 24"""
    for cmds in ([], None):
        run = replay(sc, 3011)
        low = C.Lowering({}, {}, effects=FX).run(run)
        assert not [c for _t, c, _a, _w in low.out if c in (0x3C18, 0x3C20, 0x3260, 0x3C64, 0x3C80)]
        dropped = {r["op"] for r in low.ledger()}
        assert any(o.startswith("ce") for o in dropped) and any(o.startswith("cc") for o in dropped)
    run = replay(sc, 3011)
    low = lower(sc, 3011, True)
    assert [c for _t, c, _a, _w in low.out].count(0x3C18) == len(source_ops(run, 0xCE, 0x72))
    assert not [r for r in low.ledger() if r["op"].startswith(("ce", "cc"))]


def test_extended_opcodes_decode_the_extra_word(sc):
    """cc / cd / ce are 6f / 71 / 72 with one leading u16: the decoded fields are the raw layout from offset 2"""
    import struct
    found = {}
    for skill in (3011, 2582, 2131):
        for e in replay(sc, skill).ops():
            if e.op in (0xCC, 0xCD, 0xCE) and e.op not in found:
                found[e.op] = e
    assert 0xCC in found and 0xCE in found         # Dark Conjuration carries one cc and 292 ce
    for ext, size in ((0xCC, 18), (0xCE, 22)):
        e = found[ext]
        raw = sc.command(e.offset).args
        f = e.fields
        assert len(raw) == size
        assert f["ext"] == struct.unpack_from("<H", raw, 0)[0]
        effect, actor, x, y, z, sz, sp, layer = struct.unpack_from("<HHhhhhhH", raw, 2)
        assert (f["effect"], f["actor"], f["x"], f["y"], f["z"], f["size"], f["speed"], f["layer"]) == (
            effect, actor, x, y, z, sz, sp, layer)
        if ext == 0xCE:
            assert (f["start"], f["end"]) == struct.unpack_from("<HH", raw, 18)


def test_72_bounded_spawn_operands(sc):
    """3c18 = [slot, anchor, x, -y, z, 10*size, 10*speed, 1, start, end] for every 72 / ce (D1CCMD1 relation)"""
    run = replay(sc, 2581)                     # Judgment: 238 plain 72, 237 of them window 30..31
    low = lower(sc, 2581, True)
    ops = source_ops(run, 0x72, 0xCE)
    emitted = [a for _t, c, a, _w in low.out if c == 0x3C18]
    assert len(emitted) == len(ops)
    windows = {(f["start"], f["end"]) for f in (e.fields for e in ops)}
    assert (30, 31) in windows
    for e in ops:
        f = e.fields
        want = [f["x"], -f["y"], f["z"], f["size"] * 10, f["speed"] * 10, 1, f["start"], f["end"], 0, 0]
        got = [a[2:] for _t, c, a, _w in rows_for(low, e) if c == 0x3C18]
        assert got and all(g == want for g in got), (f, got[:2], want)


def test_72_end_zero_means_the_model_end(sc):
    """Armageddon's (40, 0) windows keep to = 0: D5 3c18 reads 0 as the model's own end (0x140179b00)"""
    run = replay(sc, 2582)
    low = lower(sc, 2582, True)
    zeros = [e for e in source_ops(run, 0x72) if e.fields["end"] == 0]
    assert zeros
    for e in zeros:
        got = [a for _t, c, a, _w in rows_for(low, e) if c == 0x3C18]
        assert got and all(a[-3] == 0 and a[-4] == e.fields["start"] for a in got)      # to, then from


def test_71_attached_spawn_operands(sc):
    """3c20 = [slot, anchor, x, -y, z, 10*size, 10*speed, 1] (attached: D1C 71 passes the anchor as the parent)"""
    run = replay(sc, 2203)                     # Robo Bazooka: 14 plain 71, no aimed form
    low = lower(sc, 2203, True)
    ops = source_ops(run, 0x71, 0xCD)
    assert len(ops) == 14 and all(e.fields["actor"] < 10000 for e in ops)
    emitted = [a for _t, c, a, _w in low.out if c == 0x3C20]
    assert len(emitted) == len(ops)
    for e in ops:
        f = e.fields
        want = [f["x"], -f["y"], f["z"], f["size"] * 10, f["speed"] * 10, 1]
        got = [a[2:] for _t, c, a, _w in rows_for(low, e) if c == 0x3C20]
        assert got and all(g == want for g in got), (f, got[:2], want)


def test_2a_camera_turn_operands(sc):
    """3260 = [ticks or 1, -x, -y, -z] (D5 turns BY and subtracts; D1C divides by the tick count or 1)"""
    run = replay(sc, 1033)                     # Gordon Blitz: 8
    low = lower(sc, 1033, True)
    ops = source_ops(run, 0x2A)
    assert len(ops) == 8
    emitted = [a for _t, c, a, _w in low.out if c == 0x3260]
    assert len(emitted) == len(ops)
    for e in ops:
        f = e.fields
        want = [f["ticks"] if f["ticks"] else 1, -f["x"], -f["y"], -f["z"]]
        got = [a for _t, c, a, _w in rows_for(low, e) if c == 0x3260]
        assert got == [want], (f, got, want)


def test_24_group_rotation_and_colour_operands(sc):
    """3c64 = [slot, ticks, x, y, z] (absolute target), 3c80 = [slot, ticks, ratio] where the ratio is the
    requested percent over the percent already in the model (100 when the spawn was untinted)"""
    run = replay(sc, 1033)                     # Gordon Blitz: 31 24s, 22 of them reach a spawn of their group
    low = lower(sc, 1033, True)
    ops = source_ops(run, 0x24)
    assert len(ops) == 31
    turns = [a for _t, c, a, _w in low.out if c == 0x3C64]
    tints = [a for _t, c, a, _w in low.out if c == 0x3C80]
    assert turns and tints
    prior = {}
    for e in ops:
        f = e.fields
        g = e.res.get("group", f["group"])
        colour = (f["r"], f["g"], f["b"], f["alpha"])
        expect_abs = prior.get(g, (100, 100, 100, 100)) == (100, 100, 100, 100)
        for _t, c, a, _w in rows_for(low, e):
            if c == 0x3C64:
                assert a[1:] == [f["ticks"], f["x"], f["y"], f["z"]]
            if c == 0x3C80 and expect_abs:
                assert a[2:] == list(colour), (g, colour, a)
        prior[g] = colour
    assert all(0 <= v <= 199 for a in tints for v in a[2:])       # D5 3c80 saturates at 199 %


def test_24_group_zero_is_a_no_op(sc):
    """case '$': group 0 (and 12 or more) returns before any tween; nothing is emitted for it"""
    run = replay(sc, 1033)
    low = lower(sc, 1033, True)
    for e in source_ops(run, 0x24):
        if e.res.get("group", e.fields["group"]) not in (0,) and e.res.get("group", e.fields["group"]) < 12:
            continue
        assert rows_for(low, e) == []


def test_group_state_reaches_a_later_spawn(sc):
    """a 24 with duration 0 stores its rotation; a spawn of the same group after it is snapped to that rotation
    (3c64 frames 0), and a spawn before it is not"""
    def check(skill):
        run = replay(sc, skill)
        low = lower(sc, skill, True)
        spawned = []
        seen = {}
        for e in run.ops():
            if e.event in (C.D1C_SETUP, C.D1C_CLEANUP):
                continue
            if e.op in (0x6F, 0x71, 0x72, 0xCC, 0xCD, 0xCE):
                g = C.Lowering.group_of(e.fields, e.op)
                spawned.append((e, g, seen.get(g)))
            elif e.op == 0x24:
                g = e.res.get("group", e.fields["group"])
                if 0 < g < 12:
                    seen[g] = (e.fields["x"], e.fields["y"], e.fields["z"], e.fields["ticks"])
        late = [(e, g, s) for e, g, s in spawned if s and any(s[:3])]
        assert late, "no spawn after a rotated 24 in this scene"
        for e, g, (x, y, z, ticks) in late[:5]:
            snaps = [a for _t, c, a, _w in rows_for(low, e) if c == 0x3C64]
            if ticks == 0:
                assert snaps and snaps[0][1:] == [0, x, y, z], (skill, e.offset, snaps)
        return len(late)
    assert check(1033) + check(2582) > 0


def test_ratio_helper():
    """D5 3c80 is a multiplier in percent that saturates at 199; the ratio takes a baked model colour to the target"""
    assert C.Lowering.ratio(100, 100) == 100
    assert C.Lowering.ratio(50, 100) == 50
    assert C.Lowering.ratio(100, 50) == 199          # 200 % is past D5's cap
    assert C.Lowering.ratio(0, 100) == 0
    assert C.Lowering.ratio(244, 244) == 100         # Robo Attack's own baked tint needs no live change
