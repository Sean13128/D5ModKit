"""DRPGFIELDS1: source values on the DRPG Core / Sample packs, the idle-clock plumbing, the source audit and its gate.

Offline.  No game data: a synthetic master row stands in for the RPG ``character`` master."""
import json

import numpy as np

from d5lib import importcore, statfidelity as sf
from d5lib.importers import _drpg_fields as F

JP = "".join(map(chr, (0x30c6, 0x30b9, 0x30c8)))       # a Japanese name, spelled by code point (no game text in tests)
ROW = dict(id=7001, name=JP, unique_flg=1, character_type=1, gender=1, attr_fire=-25, attr_water=75, attr_wind=0,
           attr_star=25, hp_min=200, atk_min=60, def_min=50, inte_min=40, res_min=45, spd_min=55,
           hp_per_lv=40, atk_per_lv=10, def_per_lv=9, inte_per_lv=8, res_per_lv=9, spd_per_lv=0,
           **{f"weapon_mastery_rank_{i}": r for i, r in zip(range(1, 10), (10, 9, 5, 3, 0, 1, 7, 0, 4))})
DONOR = dict(kind_gender=2, res_fire=50, res_wind=25, res_ice=0, res_star=0, name_JP="Test",
             mastery_sword=10, mastery_fist=10, mastery_spear=10, mastery_bow=20, mastery_gun=20, mastery_axe=15,
             mastery_staff=15, mastery_monster_phys=0, mastery_monster_mag=0,
             base_HP=26, base_SP=15, base_ATK=14, base_DEF=15, base_INT=15, base_RES=15, base_HIT=21, base_SPD=16)


def masters():
    rows = [dict(ROW, id=i, unique_flg=1, hp_min=150 + i, atk_min=50 + i % 7, def_min=50, inte_min=50 + i % 5,
                 res_min=50, spd_min=55) for i in range(1, 12)]
    return {r["id"]: r for r in rows + [ROW]}


def test_rank_table_is_monotone_and_on_d5_values():
    assert list(F.RANK_TO_D5) == list(range(11))
    vals = [F.RANK_TO_D5[r] for r in range(11)]
    assert vals == sorted(vals) and set(vals) <= {0, 5, 10, 15, 20, 25} and vals[0] == 0


def test_row_values_cover_the_source_fields():
    v = F.row_values(ROW)
    assert v["kind_gender"] == 1 and v["name_JP"] == JP
    assert (v["res_fire"], v["res_ice"], v["res_wind"], v["res_star"]) == (-25, 75, 0, 25)      # water is D5's ice
    assert v["mastery_sword"] == 25 and v["mastery_fist"] == 20 and v["mastery_gun"] == 0
    assert v["mastery_axe"] == 5 and v["mastery_staff"] == 20 and v["mastery_monster_mag"] == 10
    assert "mastery_armor" not in v and "immunity_flags" not in v      # no source value: stay donor


def test_unknown_gender_is_left_alone():
    assert "kind_gender" not in F.row_values(dict(ROW, gender=0))


def test_gate_passes_source_values_and_fails_donor_values():
    rows = [dict(DONOR, id=1, **F.row_values(ROW))]
    assert F.gate(rows, {7001: ROW}, 7001)[0]
    ok, why = F.gate([dict(DONOR, id=1)], {7001: ROW}, 7001)
    assert not ok and "kind_gender" in why or "res_" in why


def test_apply_writes_every_row_of_the_pack(tmp_path):
    (tmp_path / "patches/db").mkdir(parents=True)
    (tmp_path / "patches/db/char.dat.json").write_text(json.dumps({"added": [dict(DONOR, id=1), dict(DONOR, id=2)]}))
    notes = []
    labels = F.apply(tmp_path, 7001, {7001: ROW}, notes)
    rows = json.loads((tmp_path / "patches/db/char.dat.json").read_text())["added"]
    assert all(r["name_JP"] == JP and r["kind_gender"] == 1 and r["res_ice"] == 75 for r in rows)
    assert {"resistances", "mastery", "name_JP", "kind_gender"} <= set(labels) and notes
    assert F.apply(tmp_path, 99999, {7001: ROW}, []) == {}                           # no master row: donor, labelled


def test_labels_name_each_field_with_its_class():
    assert F.LABELS["resistances"].startswith("source-exact") and F.LABELS["name_JP"].startswith("source-exact")
    assert F.LABELS["mastery"].startswith("rule") and F.LABELS["stats"].startswith("rule")
    assert F.LABELS["aptitudes"].startswith("donor") and F.LABELS["immunity_flags"].startswith("donor")


def test_option_is_off_by_default():
    assert not F.enabled({}) and not F.enabled(None) and F.enabled({"drpg_fields": "source"})


def test_old_path_keeps_donor_stats(tmp_path):
    from d5lib.importers import _drpg_build as B
    assert B.apply_source_stats(None, None, 1, {}, [], None) == "donor"


def test_record_importer_options_adds_new_keys_only_when_on(tmp_path):
    (tmp_path / "mod.json").write_text("{}")
    off = importcore.record_importer_options(tmp_path, "drpg", dict(source_voices=True, drpg_idle=False, drpg_monster_roles=False))
    assert "drpg_idle" not in off and "drpg_monster_roles" not in off and "drpg_fields" not in off
    on = importcore.record_importer_options(tmp_path, "drpg", dict(drpg_fields="source", drpg_idle=True,
                                                                   drpg_monster_roles=True, drpg_stats="source"))
    assert on["drpg_fields"] == "source" and on["drpg_idle"] and on["drpg_monster_roles"] and on["drpg_stats"] == "source"


def test_stat_table_comes_from_the_prepared_masters_only_when_asked():
    assert importcore._drpg_stat_table({}, {}) == {}


def test_lenient_idle_records_a_refusal_and_keeps_the_sprite(monkeypatch):
    from d5lib import rpgidle
    calls = []
    monkeypatch.setattr(rpgidle, "repair_sprite", lambda before, unit: (_ for _ in ()).throw(ValueError("unsupported geometry")))
    F.lenient_idle(calls)
    sprite = object()
    out, audit = rpgidle.repair_sprite(sprite, {"name": "RPG unit 5"})
    assert out is sprite and audit["applied"] is False
    assert calls[0]["unit"] == "RPG unit 5" and "unsupported geometry" in calls[0]["reason"]
    lab = F.idle_label(calls, {"drpg_idle_sources": "x"})
    assert "donor clock kept" in lab and F.idle_label(calls, {}) is None


class _Bank:
    def __init__(self, textures, palettes):
        self.textures, self.palettes = [0] * textures, [0] * palettes


def test_idle_repair_that_changes_the_bank_shape_is_refused_unless_allowed(monkeypatch):
    from d5lib import rpgidle
    monkeypatch.setattr(rpgidle, "repair_sprite", lambda before, unit: (_Bank(5, 5), {"ok": 1}))
    events = []
    F.lenient_idle(events, allow_shape=False)
    before = _Bank(3, 5)
    out, audit = rpgidle.repair_sprite(before, {"name": "RPG unit 9", "facings": {"front": {"duration_ticks60": 51}, "back": {"duration_ticks60": 51}}})
    assert out is before and audit["applied"] is False
    assert events[-1]["shape_change"] == {"textures": [3, 5], "palettes": [5, 5]} and "Sean decides" in events[-1]["reason"]
    F.lenient_idle(events, allow_shape=True)
    out, audit = rpgidle.repair_sprite(before, {"name": "RPG unit 9", "facings": {"front": {"duration_ticks60": 51}, "back": {"duration_ticks60": 51}}})
    assert out is not before and events[-1]["applied"] and events[-1]["shape_change"]["textures"] == [3, 5]
    # same shape: applied either way
    monkeypatch.setattr(rpgidle, "repair_sprite", lambda before, unit: (_Bank(3, 5), {"ok": 1}))
    ev2 = []
    F.lenient_idle(ev2, allow_shape=False)
    out, _ = rpgidle.repair_sprite(before, {"name": "RPG unit 9", "facings": {"front": {"duration_ticks60": 51}, "back": {"duration_ticks60": 51}}})
    assert out is not before and ev2[-1]["applied"] and ev2[-1]["shape_change"] is None


def test_stage_idle_sources_copies_only_the_packs_looks(tmp_path):
    src = tmp_path / "idle"
    for u in ("5", "6"):
        (src / u).mkdir(parents=True)
        (src / u / "front_wait01.png").write_bytes(b"x")
    (src / "rpg-idle-timings.json").write_text(json.dumps({"units": {"5": {"name": "a"}, "6": {"name": "b"}}}))
    root = tmp_path / "assets"
    assert F.stage_idle_sources(src, [5], root) == ["5"]
    doc = json.loads((root / "rpg-idle-sources/rpg-idle-timings.json").read_text())
    assert list(doc["units"]) == ["5"] and (root / "rpg-idle-sources/5/front_wait01.png").is_file()
    assert not (root / "rpg-idle-sources/6").exists()
    assert F.stage_idle_sources(src, [99], tmp_path / "other") == []


# ----------------------------------------------------------------------------------------------- audit and its gate
def audit():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("drpg_source_audit", Path(__file__).resolve().parents[1] / "tools/drpg_source_audit.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fake_pack(mods, name, values):
    d = mods / name
    (d / "patches/db").mkdir(parents=True)
    (d / "mod.json").write_text(json.dumps({"source_import": {
        "source": {"character": {"base_id": 7001}},
        "leased_ids": {"sprite": 16000, "looks": [{"id": 7001, "type": "humanoid"}], "costumes": []}}}))
    (d / "patches/db/char.dat.json").write_text(json.dumps({"added": [values]}))
    return d


def source_pack_values(master):
    medians = sf.drpg_medians(sf.drpg_rows_from_master(list(master.values())))
    want = audit().expected_values(master[7001], medians)
    return {k: v for k, (v, _l) in want.items()}


def test_audit_values_pass_on_source_pack_and_fail_on_donor_pack(tmp_path):
    A = audit()
    m = masters()
    mp = tmp_path / "character.json"
    mp.write_text(json.dumps(list(m.values())))
    good, bad = tmp_path / "good", tmp_path / "bad"
    good.mkdir()
    bad.mkdir()
    fake_pack(good, "DRPG_Core_T_7001", dict(source_pack_values(m), id=1))
    fake_pack(bad, "DRPG_Core_T_7001", dict(DONOR, id=1))
    assert A.main(["--mods", str(good), "--masters", str(mp), "--skip", "idle,monster", "--gate"]) == 0
    assert A.main(["--mods", str(bad), "--masters", str(mp), "--skip", "idle,monster", "--gate"]) == 1      # negative control
    assert A.main(["--mods", str(bad), "--masters", str(mp), "--skip", "idle,monster"]) == 0               # report mode never fails
    res = A.run(bad, str(mp), None, None, {"idle", "monster"})
    fields = {d["field"] for d in res[0]["values"]["differs"]}
    assert {"kind_gender", "res_fire", "name_JP", "mastery_sword"} <= fields
    assert A.summarize(res)["value_packs"] == 1


def test_audit_gate_will_not_pass_what_it_cannot_look_at(tmp_path):
    A = audit()
    m = masters()
    mp = tmp_path / "character.json"
    mp.write_text(json.dumps(list(m.values())))
    mods = tmp_path / "mods"
    mods.mkdir()
    fake_pack(mods, "DRPG_Core_T_7001", dict(source_pack_values(m), id=1))
    assert A.main(["--mods", str(mods), "--masters", str(mp), "--gate"]) == 2           # idle / monster not skipped, no --rpg-root
    assert A.main(["--mods", str(tmp_path / "nowhere"), "--masters", str(mp), "--gate"]) == 2


def test_audit_thresholds():
    A = audit()
    res = [dict(pack="p", values=dict(differs=[1, 2]), idle=[dict(equal=False), dict(equal=True), dict(equal=False, declared="shape")],
                monster=[dict(verdict="wrong", view="front"), dict(verdict="wrong", view="back"), dict(verdict="ok", view="front")])]
    s = A.summarize(res)
    assert (s["value_packs"], s["idle_banks"], s["idle_declared"], s["idle_checked"], s["wrong_roles"], s["roles_checked"]) == (1, 1, 1, 3, 1, 2)


def test_expected_role_animations_are_the_monster_motion_ids():
    A = audit()
    assert A.ROLES["stand"] == (1, 7) and A.ROLES["walk"] == (11, 17) and A.ROLES["hurt"] == (1061, 1067)
    assert A.ROLES["attack"] == (2071, 2077) and A.ROLES["cast"] == (1091, 1097) and A.ROLES["idle"] == (1001, 1007)


# ----------------------------------------------------------------------------------------------- source monster roles
def test_tie_to_regions_uses_the_atlas_place_not_the_picture(tmp_path):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("drpg_monster_roles", Path(__file__).resolve().parents[1] / "tools/drpg_monster_roles.py")
    G = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(G)
    img = np.zeros((10, 10, 4), np.uint8)
    unit = dict(sprites={("front", "walk01"): img, ("front", "damage"): img},
                rects={("front", "walk01"): (0, 90, 50, 10), ("front", "damage"): (50, 90, 50, 10)})
    regs = {("front", "loose", 11): dict(org=(5, 0), size=(10, 10), img=img),
            ("front", "loose", 22): dict(org=(60, 0), size=(10, 10), img=img)}
    tied = G.tie_to_regions(unit, regs, {"front": 100})
    assert tied[("front", "walk01")] == (("front", "loose", 11), 1.0)
    assert tied[("front", "damage")] == (("front", "loose", 22), 1.0)


def test_source_role_files_are_separate_from_the_default_ones():
    from d5lib import monstermap
    assert monstermap.source_role_path(20104) != monstermap.role_path(20104)
    assert monstermap.source_role_path(20104).endswith("monster_roles_src/20104.json")


def test_shipped_role_files_load_and_name_only_regions_of_one_unit():
    from d5lib import monstermap
    import os
    for uid in (20104, 20024, 20055):
        p = monstermap.source_role_path(uid)
        assert os.path.exists(p)
        roles = monstermap.load_roles(p)
        assert all(roles[x] == "grid" or roles.get(x + "_fill") == "grid" for x in ("back", "wait_back")) and roles["front"].get("other") is not None   # DRPGPIC1: back table with grid fill
        assert roles["wait_front"].get("idle") and "stand" in roles["wait_front"]


def test_signature_is_blank_for_an_empty_picture_and_set_for_a_drawing():
    from d5lib import rpgclipmap
    mask, _ = rpgclipmap.signature(np.zeros((8, 8, 4), np.uint8))
    assert not mask.any()
    mask, _ = rpgclipmap.signature(np.pad(np.full((4, 4, 4), 255, np.uint8), ((2, 2), (2, 2), (0, 0))))
    assert mask.any()


def fake_unit():
    k = lambda r, n: (r, n)      # noqa: E731
    clips = {
        "front_wait": ["wait01", "wait02", "wait01"], "front_walk": ["walk01", "walk02", "walk01"], "front_damage": ["damage"],
        "front_attack": ["wait01", "squat", "attack02", "attack03"], "front_jump": ["wait01", "squat", "sp01"],
        "front_magic_start": ["squat", "magic01", "magic02"]}
    unit = dict(clips={}, sprites={}, rects={})
    for name, seq in clips.items():
        keys = [k("wait_front" if n.startswith("wait") else "front", n) for n in seq]
        unit["clips"][name] = dict(stop=1.0, loop=True, main=0, timelines=[[(i * 0.1, key) for i, key in enumerate(keys)]])
    return unit


def test_allowed_drawings_are_the_named_clip_plus_neutral_stances():
    A = audit()
    u = fake_unit()
    want, names = A.expected_keys(u, "front", "walk")
    assert names == ["front_walk"] and ("front", "walk02") in want
    assert ("front", "squat") in want and ("wait_front", "wait01") in want        # neutral: shared by two action clips / wait
    assert ("front", "damage") not in want and ("front", "magic02") not in want    # another action's drawing is wrong in a walk
    hurt, _ = A.expected_keys(u, "front", "hurt")
    assert hurt == {("front", "damage")}                                           # a flinch has no neutral allowance
    cast, _ = A.expected_keys(u, "front", "cast")
    assert ("front", "magic01") in cast and ("front", "damage") not in cast and ("front", "walk02") not in cast


def test_source_wait_counts_runs_not_repeated_switches():
    A = audit()
    k = lambda n: ("wait_front", n)      # noqa: E731
    px = np.zeros((4, 4, 4), np.uint8)
    unit = dict(sprites={k("a"): px, k("b"): px, ("front", "fx"): px},
                clips={"front_wait": dict(stop=0.85, main=1, timelines=[
                    [(0.0, ("front", "fx"))],                                                      # an effect curve: not the body
                    [(0.0, k("a")), (0.1, k("a")), (0.2, k("b")), (0.8, k("a"))]])})
    assert A.source_wait(unit, "front") == dict(ticks=51, poses=3)        # a a b a: the idle tool holds the repeat
    assert A.source_wait(unit, "back") is None
