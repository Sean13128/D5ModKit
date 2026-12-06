"""D1CHELP1: D1C scene helpers (op 6e) and actor-bound events (op 61) in the replay and the D5 lowering, on real bytes.

Needs the private D1C source; skipped elsewhere."""
from pathlib import Path

import pytest

from d5lib import d1cscene

ROMFS = Path("/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 1 Complete Switch (01004B100AF18000)/extracted/romfs/data")
pytestmark = pytest.mark.skipif(not (ROMFS / "script.dat").is_file(), reason="private D1C source not present")


def run(skill, **kw):
    sc = d1cscene.Script((ROMFS / "script.dat").read_bytes())
    return d1cscene.Run(sc, sc.resolve(skill, 0), vars={d1cscene.SLOT_PRESENT: 1}, **kw)


def test_6e_10101_is_a_copy_of_the_caster_per_task_and_ends_with_its_task():
    r = run(2183)                                  # Chaos Force: 36 caster copies in helper events
    assert len(r.helpers) == 36
    assert all(h["value"] == 10101 and h["source"] == d1cscene.CASTER and h["char"] is None for h in r.helpers.values())
    # each helper lives until the task that made it ends (FUN_71000951b0), never past the scene
    assert all(h["end"] is not None and h["tick"] <= h["end"] <= r.length for h in r.helpers.values())
    # the same id (0x40) in two tasks is two helpers
    by_id = {}
    for h in r.helpers.values():
        by_id.setdefault(h["id"], set()).add(h["task"])
    assert len(by_id[0x40]) > 1


def test_literal_value_is_a_character_look():
    r = run(2573)                                  # Holy Lightning: helpers with character 1's look
    chars = {h["char"] for h in r.helpers.values()}
    assert 1 in chars


def test_loop_register_actor_resolves_to_the_loop_value():
    r = run(2202)                                  # Robo Crush: `6e 0x3f21, ...` inside a loop
    made = [e for e in r.ops() if e.op == 0x6E and e.fields["actor"] == d1cscene.LOOP_VAR]
    assert made and all(e.actor() >= d1cscene.HELPER for e in made)
    ids = {r.helper_of(e.actor())["id"] for e in made}
    assert len(ids) > 1 and all(0x40 <= i <= 0x5F for i in ids)


def test_61_is_followed_and_brings_turbulence_its_damage():
    with_61, without = run(305), run(305, follow_61=False)
    dmg = [e for e in with_61.ops() if e.op == 0x78 and e.event == 4000022]
    assert dmg and not [e for e in without.ops() if e.event == 4000022]
    # self (0xc8) inside the bound task is the caster it is bound to
    bound = [e for e in with_61.ops() if e.event == 4000022 and e.fields.get("actor") == d1cscene.SELF]
    assert all(e.actor() == d1cscene.CASTER for e in bound)


def test_lowering_makes_d5_scene_actors_and_carries_their_moves():
    r = run(2183)
    low = d1cscene.Lowering({}, {}).run(r)
    made = [a for _t, c, a, _w in low.out if c == 0x6410]
    assert len(made) == 36 and all(1000 <= a[0] < 1064 and a[1] == d1cscene.D5_CASTER for a in made)
    d5 = {a[0] for a in made}
    assert {a[0] for _t, c, a, _w in low.out if c == 0x6610 and a[1] == 0} >= d5          # no gravity
    assert [a for _t, c, a, _w in low.out if c == 0x6642 and a[0] in d5]                   # moves
    assert [a for _t, c, a, _w in low.out if c == 0x6480 and a[0] in d5]                   # tints / hides
    assert not [r for r in low.ledger() if "scene actor with no D5 counterpart" in r["why"]]
    # negative control: without helpers the same commands are listed, not carried
    off = d1cscene.Lowering({}, {}, helpers=False).run(run(2183, follow_61=False))
    assert not [c for _t, c, _a, _w in off.out if c == 0x6410]
    assert [r for r in off.ledger() if "scene actor with no D5 counterpart" in r["why"]]


def test_helper_pose_needs_the_bank():
    r = run(2183)
    none = d1cscene.Lowering({}, {}, poses=set()).run(r)
    assert not [c for _t, c, _a, _w in none.out if c in (0x6500,)]
    assert [x for x in none.ledger() if "not in the pack's bank" in x["why"]]
