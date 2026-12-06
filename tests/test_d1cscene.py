"""D1CSCENE1: the D1C scene reader replays Robo Attack tick for tick like SCENERE1's Unicorn trace of the NSO VM.

Needs the private source copy and Codex's trace files; skipped elsewhere."""
from pathlib import Path

import pytest

from d5lib import d1cscene

ROMFS = Path("/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 1 Complete Switch (01004B100AF18000)/extracted/romfs/data")
TRACES = Path("/Volumes/Data/ai-tmp/codex/SCENERE1")
pytestmark = pytest.mark.skipif(not (ROMFS / "script.dat").is_file() or not TRACES.is_dir(),
                                reason="private D1C source / SCENERE1 traces not present")


@pytest.fixture(scope="module")
def sc():
    return d1cscene.Script((ROMFS / "script.dat").read_bytes())


@pytest.mark.parametrize("angle,name,ready", [(0, "0", 4), (90, "90", 4), (180, "180", 4), (-90, "-90", 4),
                                              (0, "delay", 9)])
def test_robo_attack_matches_unicorn_trace(sc, angle, name, ready):
    want = d1cscene.read_trace((TRACES / f"verified.d1.{name}.txt").read_text())
    run = d1cscene.Run(sc, sc.resolve(2201, 0), quadrant=(angle // 90 + 1) % 4, ready_poll=ready)
    got = [(e.tick, e.event, e.offset, e.op) for e in run.ops()]
    assert got == want
    assert not run.unknown


def test_negative_control_wrong_wait_rule_is_caught(sc):
    """a reader whose wait lasted n ticks instead of n+1 would not match: the trace is a real check"""
    want = d1cscene.read_trace((TRACES / "verified.d1.0.txt").read_text())
    run = d1cscene.Run(sc, 2002201, quadrant=1)
    shifted = [(e.tick - 1 if e.tick > 15 else e.tick, e.event, e.offset, e.op) for e in run.ops()]
    assert shifted != want


def test_resolve_and_sink_values(sc):
    assert sc.resolve(2201, 1) == 2002201          # the facing variants miss and fall back (SCENERE1)
    run = d1cscene.Run(sc, 2002201, quadrant=1)
    cues = run.cues()
    voice = [e.fields for e in cues if e.op == 0x88]
    assert voice == [{"record": 2205, "volume": 128}]
    assert [(e.tick, e.fields["family"]) for e in cues if e.op == 0x6A] == [(16, 107), (77, 150)]
    assert [(e.tick, e.fields["action"]) for e in cues if e.op == 0x78 and e.event == 2002201] == [(253, 0x65), (254, 0x1E)]
    assert [e.fields["effect"] for e in cues if e.op == 0x6F] == [27] * 6


def test_lowering_ledger_lists_every_dropped_command(sc):
    run = d1cscene.Run(sc, 2002201, quadrant=1)
    low = d1cscene.Lowering({}, {}).run(run)
    carried = len(low.out)
    dropped = sum(r["count"] for r in low.ledger())
    flow = sum(1 for e in run.ops() if e.op in (0x01, 0x02, 0x03, 0x04, 0x07, 0x09, 0x12))
    follow_aims = sum(1 for _, c, _, w in low.out if "follow" in w)
    assert carried - follow_aims + dropped + flow == len(run.ops())
    assert any(r["op"].startswith("6f") and r["count"] == 6 for r in low.ledger())
