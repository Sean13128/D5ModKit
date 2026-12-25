"""D1CREBUILD8 (round 8): Armageddon's eight circles (D1C skill 29110, effect 78 on slots 100..107, group turn 0 / 135 / 300) lie flat.

The proof, in the code the tests pin down:
  source   effect 78's two parts carry part flags 1 (bit 1, the upright billboard of FUN_71000c8480, is clear): no piece is a billboard,
           so the D5 pieces are 0 / 0 whatever the option says (the piece byte is NOT the fault);
  D1C      FUN_71000c7b04 adds the group turn to part 0's own angles, FUN_71000c8480 builds the matrix from them (no camera term);
  D5       3c64 stores the angles raw; the instance matrix is built from them in the game's y-down frame after every vertex y (0x1402fa0a0)
           and node place y (0x1402fd7b0) was negated, so the D1C angles must be written as they are: the round-5 mirror of x and z made
           3c64 0, 135, -300 and stood the rings up.
The Lowering tests are synthetic (no private source); the effect test needs the project's source tree and is skipped without it."""
import glob
import os
import struct
import sys
from pathlib import Path

import pytest

from d5lib import d1cscene as C
from tests.test_d1crebuild2 import CASTER, cmds, group24, lower, spawn74
from tests.test_d1cscene_backdrop import end, wait

ROUND7 = dict(new_cmds=True, body_cmds=True, round6=True, round7=True)
ARMAGEDDON_TURN = (0, 135, 300)                 # D1C group turn of the eight circles (op 24 rotation)


def turn_of(body, **kw):
    return [a for _t, a in cmds(lower(body, **{**ROUND7, **kw}), 0x3C64)]


def attached_circle_scene():
    """op 24 turns group 1 by 0 / 135 / 300, then op 74 attaches effect 7 (layer 1, group 1) to the caster, as Armageddon does"""
    return [group24(1, 0, *ARMAGEDDON_TURN), spawn74(CASTER, layer=1, stop=40), wait(5), end()]


def test_turn_is_written_raw_with_the_option():
    ops = turn_of(attached_circle_scene(), flat_attached=True)
    assert ops and all(a[2:] == [0, 135, 300] for a in ops)          # D1C angles as they are


def test_turn_is_still_mirrored_without_the_option():
    ops = turn_of(attached_circle_scene())
    assert ops and all(a[2:] == [0, 135, -300] for a in ops)         # round 7: x and z negated (what stood the rings up)


def test_option_off_changes_nothing_else():
    off = lower(attached_circle_scene(), **ROUND7).out
    on = lower(attached_circle_scene(), flat_attached=True, **ROUND7).out
    assert len(off) == len(on)
    diff = [(a, b) for a, b in zip(off, on) if a != b]
    assert diff and all(a[1] == 0x3C64 and b[1] == 0x3C64 for a, b in diff)   # only the turn operands differ
    assert all(a[2][:2] == b[2][:2] and a[2][3] == b[2][3] for a, b in diff)         # slot, ticks and y kept


def test_group_24_turn_after_the_spawn_is_raw_too():
    body = [group24(1, 0, 0, 90, 0), spawn74(CASTER, layer=1, stop=60), wait(2), group24(1, 4, 20, 0, 100), wait(10), end()]
    on, off = turn_of(body, flat_attached=True), turn_of(body)
    assert [a[1:] for a in on] == [[0, 0, 90, 0], [4, 20, 0, 100]]          # the spawn's snap, then the live turn over 4 frames
    assert [a[1:] for a in off] == [[0, 0, 90, 0], [4, -20, 0, -100]]


def test_option_needs_round7():
    r6 = dict(new_cmds=True, body_cmds=True, round6=True)
    assert [a[2:] for a in turn_of(attached_circle_scene(), flat_attached=True, **{**r6, "round7": False})] == [[0, 135, -300]]
    low = C.Lowering({}, {}, open_cmds=True, **r6, round7=False, flat_attached=True)
    assert low.flat_attached is False


# ---------------------------------------------------------------- the source effect (needs the project's source tree)
KIT = Path(__file__).resolve().parents[1]
PROJECT = Path(os.environ.get("D5_PROJECT", "/Volumes/Data/Projects/D5"))
sys.path.insert(0, str(PROJECT))
try:
    from Tools.source_readers.d1c import container
    MEMBER33 = container.start_dat().bytes(33)
except Exception:                                   # no source tree here
    MEMBER33 = None


@pytest.mark.skipif(MEMBER33 is None, reason="Disgaea 1 Complete source not present")
def test_effect_78_has_no_billboard_part_so_the_piece_byte_is_not_the_fault():
    from d5lib import d1ceffects as E
    eff = E.Effect.parse(E.records(MEMBER33)[78])
    assert [p.flags for p in eff.parts] == [0, 1, 1]                       # bit 1 (value 2) clear on every part
    assert E.upright_meshes(eff) == (set(), 0)
    assert all(abs(m.positions[:, 1]).max() < 1e-6 for m in eff.meshes)      # both rings are flat quads (vertex y = 0)
    roots = glob.glob(str(PROJECT / "Disgaea Source/Disgaea 5 Complete (Steam *)"))
    if not roots:
        pytest.skip("Disgaea 5 source copy not present")
    from d5lib import obf, skills
    from d5lib.gamefs import GameFS
    fs = GameFS(roots[0])
    for full in (False, True):
        model = E.to_d5(eff, skills.load_effect(fs.read, 1200), per_part=True, full_facing=full)
        pieces = [e[12] for e in obf.read_table(model.sections[6])]
        assert pieces == [0, 0]                                            # no piece turns to the camera
