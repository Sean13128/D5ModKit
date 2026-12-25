"""MONATTACK2: a mod monster numbered 2000 or less plays its own normal attack (d5lib.attacklookup, exe section .d5at).

The game's own lookup code (attack 0x140545CDC, counter 0x140546056) runs in unicorn on the clean Steam exe, before and
after the patch (tools/monster_attack_check.Lookup).  Everything else is synthetic.
"""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))

from d5lib import anm, attacklookup, modsys, newclasses, scriptpatch  # noqa: E402
from tools import monster_attack_check  # noqa: E402

EXE = Path(os.environ.get("D5_CLEAN_GAME", "/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)")) / "disgaea5.exe"
needs_exe = pytest.mark.skipif(not EXE.is_file(), reason="clean Disgaea 5 exe not present")
RPG = [731, 732, 761, 767, 782]                     # Disgaea RPG monsters: they share the numbers 730, 760 and 780


def row(i, sprite, body=1):
    return {"id": i, "sprite_id": sprite, "body_type": body}


# ---- the rule ----

def test_the_games_rule():
    assert attacklookup.event(70, 70) == 12010070                       # a native low monster: id = sprite
    assert attacklookup.event(732, 16530) == 12010730                   # a mod's: the family number, not its sprite
    assert attacklookup.event(732, 16530, own=[732]) == 12026530
    assert attacklookup.event(760, 16860) == 12026860                   # a DLC guest is looked up by sprite already
    assert attacklookup.event(2000, 9) == 12012000 and attacklookup.event(2001, 9) == 12010009
    assert attacklookup.event(10570, 676) == 12010676


def test_the_table_takes_only_added_low_monsters_whose_sprite_has_an_event():
    rows = [row(732, 16530), row(70, 70), row(931, 931), row(733, 16540, body=0), row(760, 16860), row(10570, 676),
            row(2000, 16550), row(0, 16560)]
    events = {12010000 + s for s in (16530, 70, 16540, 16860, 676, 16550, 16560)}
    assert attacklookup.ids(rows, clean_ids={70}, events=events) == [732, 2000]


def test_the_patch_runs_after_the_rows_and_the_script_are_final():
    order = modsys.HANDLER_MODULES
    me = order.index("d5lib.attacklookup")
    for earlier in ("d5lib.dbpatch", "d5lib.scriptpatch", "d5lib.newchars", "d5lib.outfits", "d5lib.newclasses"):
        assert order.index(earlier) < me
    assert me < order.index("d5lib.exebytes")


# ---- the exe ----

@needs_exe
def test_only_the_two_calls_change_and_the_table_reads_back():
    import pefile
    exe, lines = EXE.read_bytes(), []
    assert [hex(va) for va, _, _ in attacklookup.sites(exe)] == ["0x140545cdc", "0x140546056"]
    assert attacklookup.table(exe) == [] and attacklookup.patch(exe, []) is exe
    new = attacklookup.patch(exe, reversed(RPG + RPG), log=lines.append)
    assert attacklookup.table(new) == RPG and "5 monster(s)" in lines[0]
    a, b = (pefile.PE(data=x, fast_load=True).sections[0] for x in (exe, new))
    old_text, new_text = (x[s.PointerToRawData:s.PointerToRawData + s.SizeOfRawData] for x, s in ((exe, a), (new, b)))
    base = 0x140000000 + a.VirtualAddress
    changed = {base + k for k in range(0x140545000 - base, 0x140547000 - base) if old_text[k] != new_text[k]}
    assert changed and changed <= set(range(0x140545CDD, 0x140545CE1)) | set(range(0x140546057, 0x14054605B))
    assert old_text[:0x140545000 - base] == new_text[:0x140545000 - base]
    assert old_text[0x140547000 - base:] == new_text[0x140547000 - base:]


@needs_exe
def test_the_games_code_starts_the_sprites_event_for_our_ids_and_the_same_as_before_for_all_others():
    exe = EXE.read_bytes()
    before = monster_attack_check.Lookup(exe)
    after = monster_attack_check.Lookup(attacklookup.patch(exe, RPG, log=lambda *_: None))
    probe = {1, 10, 70, 450, 931, 1999, 2000, 2001, 2010, 2299, 2300, 2301, 10570, 30880, *range(725, 790),
             *RPG, *attacklookup.GUEST_IDS}
    for i in sorted(probe):
        old, new = before.run(i, 16530), after.run(i, 16530)
        assert old == (attacklookup.event(i, 16530),) * 2, i                    # the Python rule is the game's
        assert new == ((12026530,) * 2 if i in RPG else old), i


@needs_exe
def test_an_unknown_exe_is_refused():
    exe = bytearray(EXE.read_bytes())
    at = exe.find(bytes.fromhex("4181fad00700007f0d410fb7ca"))
    exe[at + 7] = 0x7E
    with pytest.raises(ValueError, match="unexpected exe version"):
        attacklookup.patch(bytes(exe), RPG)


# ---- what an importer checks ----

@needs_exe
def test_lost_names_a_monster_whose_own_attack_never_starts():
    exe = EXE.read_bytes()
    rows = [row(732, 16530), row(30880, 17060), row(733, 16540, body=0)]
    events = {12026530, 12027060}
    assert attacklookup.lost(rows, exe, events) == [(732, 16530, 12010730)]
    patched = attacklookup.patch(exe, [732], log=lambda *_: None)
    assert attacklookup.lost(rows, patched, events) == []
    assert attacklookup.lost(rows, patched, {12026530}) == [(30880, 17060, 12027060)]      # the event is missing


def _dd2_pack(tmp_path, monkeypatch):
    from d5lib.importers import _drpg_monsters, dd2
    monkeypatch.setattr(dd2, "original_fs", lambda ctx: SimpleNamespace(reset=lambda: None))
    calls = []

    def scripts(fs, mod, sprite, template):
        calls.append((sprite, template))
        ids = [p + sprite for p in newclasses.MONSTER_SCRIPTS]
        mod.save_patch("script", "script.json", {"events": {str(i): f"event {i}\n    wait_children\n" for i in ids}})
        return ids
    monkeypatch.setattr(_drpg_monsters, "attack_scripts", scripts)
    pack = tmp_path / "built" / "DD2_Unique_300"
    pack.mkdir(parents=True)
    (pack / "mod.json").write_text(json.dumps({"id": "DD2_Unique_300", "name": "x", "source_import": {"a": 1}}))
    return dd2.Importer(), pack, calls


LEASE = dict(kind="unique", body_kind="monster", physical=676, template=2020, target=10570)


def test_a_dd2_unique_monster_gets_its_templates_attack_and_says_so(tmp_path, monkeypatch):
    imp, pack, calls = _dd2_pack(tmp_path, monkeypatch)
    got = imp._attack_scripts(pack, LEASE, {})
    assert calls == [(676, 2020)] and got["ok"] and got["starts"] == 12010676
    si = json.loads((pack / "mod.json").read_text())["source_import"]
    assert si == {"a": 1, "normal_attack": {"events": [12010676, 12110676, 12210676], "donor": 2020}}
    for other in (dict(LEASE, kind="class"), dict(LEASE, body_kind="humanoid"), dict(LEASE, body_kind=None)):
        assert imp._attack_scripts(pack, other, {}) is None
    assert len(calls) == 1


# ---- the check tool ----

def _event(number, *lines):
    return {number: scriptpatch.parse_event_text(f"event {number}\n" + "".join(f"    {x}\n" for x in lines))}


def test_play_follows_a_script_that_skips_part_of_a_motion():
    ev = _event(12010001, "cmd_6510 1256, 100, 0", "wait 4", "cmd_6510 1256, 207, 0", "wait 10", "cmd_6530 1256, 64", "wait 5",
                "cmd_6560 1256, 0", "wait 3")
    assert monster_attack_check.play(ev, 12010002) is None                       # no such event
    assert monster_attack_check.play(_event(12010001, "wait 3"), 12010001) == []
    spans = monster_attack_check.spans(monster_attack_check.play(ev, 12010001))
    assert {p for _, _, p, _, _ in spans} == {207}                               # the ready pose 100 is left out
    assert spans[0][3] == 0 and spans[0][4] == 9 and spans[1][3] == 64     # 10 ticks from 0, then on from 64
    assert spans[-1][1] - spans[0][0] >= 16


def test_a_motion_held_at_its_end_goes_on_with_the_one_it_names():
    node = lambda first, count, child=-1: anm.Node(0, 0, 0, 0, 0, 0, first, count, child, -1)     # noqa: E731
    key = lambda t, flags, param=0xFFFF: anm.Key(t, flags, 0, 0, 0, param)                          # noqa: E731
    block = anm.AnmBlock(2170, animations=[anm.Animation(2071, 0), anm.Animation(1, 1)], nodes=[node(0, 2), node(2, 2)],
                         keys=[key(0, 0), key(10, 5, 0), key(0, 1), key(4, 2)], cells=[])
    block.params = [1]
    bank = SimpleNamespace(blocks=[block], all_animations=lambda: [(0, i, a) for i, a in enumerate(block.animations)])
    assert monster_attack_check.on_screen(bank, 2071, 6, 0, ()) == (2071, 6)
    assert monster_attack_check.on_screen(bank, 2071, 12, 0, ()) == (1, 2)
    assert monster_attack_check.on_screen(bank, 2071, 5, 20, ()) == (2071, 25)       # moved past its end: no end key met


def test_a_drawing_is_its_cells_and_their_tint_and_an_invisible_layer_is_none(monkeypatch):
    cell = SimpleNamespace(tex=0, x=0, y=0, w=8, h=8)
    shown = lambda *rgba: monkeypatch.setattr(anm, "evaluate", lambda *a, **k: [SimpleNamespace(cell=cell, color=rgba * 5)])   # noqa: E731
    shown(128, 128, 128, 255)
    plain = monster_attack_check.drawing(None, 1, 0)
    shown(38, 38, 38, 255)
    assert plain and monster_attack_check.drawing(None, 1, 0) not in (plain, frozenset())
    shown(128, 128, 128, 0)
    assert monster_attack_check.drawing(None, 1, 0) == frozenset()


def test_donor_of_reads_the_record_then_the_template(tmp_path):
    p = tmp_path / "DD2_Unique_640"
    (p / "patches/characters").mkdir(parents=True)
    (p / "mod.json").write_text("{}")
    assert monster_attack_check.donor_of(p) is None
    (p / "patches/characters/unique.json").write_text('{"template": 2020}')
    assert monster_attack_check.donor_of(p) == 2020
    (p / "mod.json").write_text('{"source_import": {"normal_attack": {"donor": 2180, "events": []}}}')
    assert monster_attack_check.donor_of(p) == 2180
