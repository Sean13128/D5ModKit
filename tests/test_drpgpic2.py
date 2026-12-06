"""DRPGPIC2: source role tables for looks whose attack/jump clips show no drawing of their own, and the page-exact packing that
lets a monster bank built from the source drawings keep the image-header count of the bank it replaces (hire-wheel rule).

Offline, synthetic frames, no game data."""
import importlib.util
import random
from pathlib import Path

import pytest

from d5lib import ownanim, rpgclipmap

KIT = Path(__file__).resolve().parents[1]


def _gen():
    spec = importlib.util.spec_from_file_location("drpg_monster_roles", KIT / "tools/drpg_monster_roles.py")
    G = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(G)
    return G


def _frames(seed, n, fill):
    """n frames whose areas add up to ``fill`` of two 1024 pages"""
    rnd = random.Random(seed)
    sizes = [(rnd.randint(100, 360), rnd.randint(110, 320)) for _ in range(n)]
    k = (fill * 2 * 1024 * 1024 / sum(w * h for w, h in sizes)) ** 0.5
    return [(max(40, int(w * k)), max(40, int(h * k))) for w, h in sizes]


def _check(sizes, pos, pages, corner=None):
    rects = []
    for (w, h), (p, x, y) in zip(sizes, pos):
        assert 0 <= p < pages and x >= 0 and y >= 0 and x + w <= 1024 and y + h <= 1024
        rects.append((p, x, y, w, h))
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            if a[0] == b[0]:
                assert a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1] or a[2] + a[4] <= b[2] or b[2] + b[4] <= a[2], (a, b)
    if corner is not None:
        for i, (p, x, y, w, h) in enumerate(rects):
            if i != corner and p == 0:
                assert x >= ownanim.CORNER_W or y >= ownanim.CORNER_H


def test_maxrects_fits_where_the_shelf_packer_needs_another_page():
    needed = 0
    for seed in range(8):
        sizes = _frames(seed, 50, 0.76)
        shelf = ownanim._pack(sizes, corner=3)[1]
        pos, n = ownanim._pack_spread(sizes, 2, corner=3, exact=True)
        if shelf > 2:                                     # the case the page-exact path exists for
            assert n == 2, seed
            needed += 1
        _check(sizes, pos, n, corner=3)
    assert needed >= 4


def test_exact_keeps_the_receiver_page_count_even_when_fewer_would_do():
    sizes = _frames(1, 27, 0.30)
    pos, n = ownanim._pack_spread(sizes, 4, corner=0, exact=True)
    assert n == 4 and {p for p, _, _ in pos} == {0, 1, 2, 3}      # every page carries art
    _check(sizes, pos, 4, corner=0)
    legacy, ln = ownanim._pack_spread(sizes, 4, corner=0)          # the old call keeps its one-page-fewer retry
    assert ln <= 4


def test_natural_layout_is_kept_when_it_already_has_the_receiver_page_count():
    sizes = _frames(2, 20, 0.45)
    natural, n = ownanim._pack(sizes, corner=0)
    assert n == 1 or n == 2
    # assemble's rule: natural result when it has shape[0] pages (a pack that fits today builds the same bytes)
    src = (KIT / "d5lib/ownanim.py").read_text()
    assert "natural_first and shape" in src and "npages != shape[0]" in src


def test_cannot_fit_returns_the_natural_result_for_the_gate_to_report():
    sizes = _frames(3, 40, 1.6)                          # more art than two pages hold
    pos, n = ownanim._pack_spread(sizes, 2, corner=0, exact=True)
    assert n > 2


def _stub_unit(monkeypatch, clips):
    monkeypatch.setattr(rpgclipmap, "clip_names", lambda unit, clip: clips.get(clip, []))
    G = _gen()
    keys = {k for names in clips.values() for k in names}
    tied = {k: (("front" if k[0] == "front" else "wait_front", "loose", 100 + i), 1.0) for i, k in enumerate(sorted(keys))}
    regs = {v[0]: dict(img=None) for v in tied.values()}
    return G, tied, regs


def test_attack_with_no_exclusive_drawing_uses_the_clips_own_drawings(monkeypatch):
    f = lambda n: ("front", n)                                     # noqa: E731
    w = lambda n: ("wait_front", n)                                # noqa: E731
    clips = {"front_wait": [w("wait01"), w("wait02")], "front_walk": [f("walk01"), f("walk02")], "front_damage": [f("damage")],
             "front_jump": [f("stand"), f("squat"), f("jump01")], "front_magic_start": [f("stand"), f("squat"), f("stand")],
             "front_attack": [f("stand"), f("squat"), f("jump01"), f("squat"), f("stand")]}
    G, tied, regs = _stub_unit(monkeypatch, clips)
    main, waitd, any_clip = G._view_roles("front", {}, regs, tied, dict(unmatched=[]))
    names = {tied[f(n)][0][2] for n in ("stand", "squat", "jump01")}
    assert main["attack"] and set(main["attack"]) == names           # was missing: every attack drawing is shared with jump


def test_attack_that_plays_a_wait_drawing_lands_in_the_wait_table(monkeypatch):
    f = lambda n: ("front", n)                                     # noqa: E731
    w = lambda n: ("wait_front", n)                                # noqa: E731
    clips = {"front_wait": [w("wait01"), w("wait02")], "front_walk": [w("wait01"), w("wait02")], "front_damage": [f("damage")],
             "front_jump": [w("wait01"), w("wait02")], "front_magic_start": [f("magic01"), f("magic02")],
             "front_attack": [w("wait01")]}
    G, tied, regs = _stub_unit(monkeypatch, clips)
    main, waitd, _ = G._view_roles("front", {}, regs, tied, dict(unmatched=[]))
    assert waitd["attack"] == [tied[w("wait01")][0][2]]
    assert waitd["crouch"] == tied[w("wait01")][0][2]                # jump clip without a squat: its first drawing


def test_attack_keeps_the_whole_clip_in_order(monkeypatch):
    # DRPGMONTL1: the attack role is the clip's own drawing set in time order, so the drawings it shares with other clips
    # (the stand / walk-in before the attack) stay named; the old file kept only the exclusive attack drawings.
    f = lambda n: ("front", n)                                     # noqa: E731
    w = lambda n: ("wait_front", n)                                # noqa: E731
    clips = {"front_wait": [w("wait01")], "front_walk": [f("walk01")], "front_damage": [f("damage")],
             "front_jump": [f("stand"), f("squat")], "front_magic_start": [f("magic01")],
             "front_attack": [f("stand"), f("attack01"), f("attack02")]}
    G, tied, regs = _stub_unit(monkeypatch, clips)
    main, _, _ = G._view_roles("front", {}, regs, tied, dict(unmatched=[]))
    assert main["attack"] == [tied[f("stand")][0][2], tied[f("attack01")][0][2], tied[f("attack02")][0][2]]


def test_builder_registers_the_recorded_page_counts_only_with_the_option():
    src = (KIT / "d5lib/importers/_drpg_build.py").read_text()
    i = src.index("DRPGPIC2: every bank of this pack keeps")
    window = src[i - 120:i + 700]
    assert "options.get('drpg_monster_roles')" in window and "ownanim.PAGE_BUDGET[" in window
    assert "ownanim.PAGE_BUDGET.clear()" in src[src.index("finally:"):]        # nothing leaks into the next pack of a batch
    o = (KIT / "d5lib/ownanim.py").read_text()
    assert "PAGE_BUDGET.get(sprite_id)" in o and "natural_first and shape" in o


def test_page_budget_is_empty_by_default_so_other_importers_are_unchanged():
    assert ownanim.PAGE_BUDGET == {}


def test_the_six_completed_role_files_name_attack_and_crouch():
    import json
    for uid in (20048, 20106, 20120, 60019, 60021, 60025):
        doc = json.loads((KIT / "d5lib/data/monster_roles_src" / f"{uid}.json").read_text())
        for role in ("attack", "crouch"):
            assert doc["front"].get(role) or doc["wait_front"].get(role), (uid, role)
