"""D1CSFX1: D1C script framing of op d0 (VM case -0x30), blend byte -> D5 mesh blend, on real bytes.

Needs the private D1C source; skipped elsewhere."""
import struct
from pathlib import Path

import pytest

from d5lib import d1ceffects, d1cscene

ROMFS = Path("/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 1 Complete Switch (01004B100AF18000)/extracted/romfs/data")
pytestmark = pytest.mark.skipif(not (ROMFS / "script.dat").is_file(), reason="private D1C source not present")


def script():
    return d1cscene.Script((ROMFS / "script.dat").read_bytes())


def test_op_d0_is_five_bytes_and_no_event_mis_frames():
    sc = script()
    held = 0
    for eid, ev in sc.events.items():
        for c in sc.commands(eid):
            assert c.op != 0x00, f"event {eid} framed into an op 00 at {c.offset}"
            if c.op == 0xD0:
                held += 1
                assert c.size == 5
    assert held == 350                       # every d0 of script.dat (10 events used to break on it)


def test_negative_control_length_framing_breaks_megaton_crush():
    """the length byte of d0 (6) would skip 8 bytes and land on a zero byte inside Megaton Crush"""
    sc = script()
    ev = sc.events[2002134]
    q = ev.offset
    d = sc.data
    end = q + len(ev.data)
    broke = False
    while q < end:
        op = d[q]
        if op == 0x07:
            q += 3 + struct.unpack_from("<H", d, q + 1)[0]
            continue
        if op == 0x00:
            broke = True
            break
        q += 2 + d[q + 1]
    assert broke


def test_blocked_scenes_end_with_the_new_framing():
    sc = script()
    for skill in (2134, 2582, 2153, 3011):
        run = d1cscene.Run(sc, sc.resolve(skill, 0), quadrant=0, ready_poll=4, vars={d1cscene.SLOT_PRESENT: 1})
        assert run.tick < 3000, skill


def test_blend_byte_maps_to_d5_blend_flags():
    """engine blend index = byte + 1 (FUN_71000cbc8c): 0 alpha, 1 adding light, 2 reverse subtract; the mesh head bytes
    +0x20 / +0x21 of the built D5 model are (blend, pass)"""
    import sys
    sys.path.insert(0, "/Volumes/Data/Projects/D5")
    from d5lib import skills
    from d5lib.gamefs import GameFS
    from Tools.source_readers.d1c import container
    game = next((Path("/Volumes/Data/Projects/D5/Disgaea Source")).glob("Disgaea 5 Complete (Steam *)"), None)
    if game is None:
        pytest.skip("clean D5 copy not present")
    vanilla = GameFS(game)
    members = skills.effect_members(vanilla.read)
    recs = d1ceffects.records(container.start_dat().bytes(33))
    want = {73: {2: (3, 4)}, 31: {0: (1, 2)}, 1: {1: (2, 4)}}       # effect -> {blend byte: (flag, pass)}
    for eid, expect in want.items():
        eff = d1ceffects.Effect.parse(recs[eid])
        model = d1ceffects.to_d5(eff, skills.load_effect(vanilla.read, 1200, members))
        got = {}
        k = 0
        for m in eff.meshes:
            for g in m.groups:
                me = model.meshes[k]
                got.setdefault(g.blend, set()).add((me.raw_head[32], me.raw_head[33]))
                k += 1
        for b, fp in expect.items():
            assert got[b] == {fp}, (eid, b, got)
