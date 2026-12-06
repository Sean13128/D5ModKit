"""OUTFITSKILL1: an outfit's own skills are usable only while it is worn; the unit keeps their level and EXP.

Offline parts: the "skills" own group (_follow_base keeps it, absent = follows), the gate table (d5lib.skillgate
hidden_pairs), outfit_apply's recalc bit (byte-identical without own skills), modshare remap, the dialog (offscreen).

Unicorn part (the clean Steam exe, STATORACLE1 rig tools/stat_oracle.Emu; Killia's real record from OUTFITOWN2's live
capture, read-only): the game's own skill refresh (0x1401D4F30) grants an outfit's skills while it is worn and keeps the
entry (level, EXP) when the unit switches away and back; the game's own battle skill list (skill_slots 0x1401D68A0)
leaves the skill out in the other classes only with the gate; the AI stub answers "no" for a hidden skill and hands
every other one to the game's can_use_skill.
"""
import json
import os
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

import pytest

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))

from d5lib import database, outfitapply, outfits, skillgate  # noqa: E402

STEAM = Path(os.environ.get("D5_CLEAN_GAME",
                            "/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)"))
EXE = STEAM / "disgaea5.exe"
LIVE = Path(os.environ.get("D5_OUTFITOWN2_LIVE",
                           "/Volumes/Data/Projects/D5/Subprojects/Engine-Extensions/outfitown2-live"))
KILLIA, PLAIN, WARRIOR_OUTFIT = 10, 473, 476      # Killia; an outfit that follows her; one with its own skills
OWN = (10041, 10061)                              # Seraphina's Dazzling Eyes, Christo's Demon's Solace (not Killia's)
SPELL, WEAPON, MAGICHANGE = 1401, 201, 20611      # Heal, Blade Rush, a Magichange skill: never gated
REC = 0x4750


class Row(dict):
    """a char.dat row stand-in: rows[f] / set / keys, as _follow_base uses them"""

    def set(self, f, v):
        self[f] = v


def learn_row(cid, skills, **extra):
    r = Row(id=cid, learn_count=len(skills), body_type=0)
    for k in range(1, 17):
        s, lv = skills[k - 1] if k <= len(skills) else (0, 0)
        r[f"learn{k}_skill"], r[f"learn{k}_level"] = s, lv
    r.update(extra)
    return r


def magic_row(sid, skill_type=0, group=7, learn_level=0):
    return {"id": sid, "skill_type": skill_type, "skill_group": group, "learn_level": learn_level}


MAGIC = {**{s: magic_row(s) for s in (10011, 10012, 10013, 10014, 30011, 10041, 10061)},
         SPELL: magic_row(SPELL, skill_type=2, group=0), WEAPON: magic_row(WEAPON, 1, 2, 1),
         MAGICHANGE: magic_row(MAGICHANGE, 0, 10)}
KILLIA_LEARN = [(10011, 8), (10012, 42), (10013, 1), (10014, 1), (30011, 1)]
OWN_GROUP = {"skills": {**{f"learn{k}_skill": s for k, (s, _) in enumerate(KILLIA_LEARN + [(OWN[0], 8), (OWN[1], 1)], 1)},
                        **{f"learn{k}_level": lv for k, (_, lv) in enumerate(KILLIA_LEARN + [(OWN[0], 8), (OWN[1], 1)], 1)}}}


class FollowBaseTests(unittest.TestCase):
    def rows(self):
        return {KILLIA: learn_row(KILLIA, KILLIA_LEARN), PLAIN: learn_row(PLAIN, []),
                WARRIOR_OUTFIT: learn_row(WARRIOR_OUTFIT, [])}

    def test_absent_follows_the_character(self):
        rows = self.rows()
        outfits._follow_base(rows, [(KILLIA, PLAIN)], own_fields={})
        self.assertEqual(skillgate.learnset(rows[PLAIN]), skillgate.learnset(rows[KILLIA]))
        self.assertEqual(rows[PLAIN]["learn_count"], 5)

    def test_own_skills_kept_and_packed(self):
        rows = self.rows()
        # a gap in the own learnset: packed to the front, learn_count follows
        own = {"skills": {"learn1_skill": 10011, "learn1_level": 8, "learn3_skill": OWN[0], "learn3_level": 20}}
        outfits._follow_base(rows, [(KILLIA, WARRIOR_OUTFIT)], own_fields={WARRIOR_OUTFIT: own})
        r = rows[WARRIOR_OUTFIT]
        self.assertEqual([(r["learn1_skill"], r["learn1_level"]), (r["learn2_skill"], r["learn2_level"])],
                         [(10011, 8), (OWN[0], 20)])
        self.assertEqual(r["learn_count"], 2)
        self.assertEqual(r["learn3_skill"], 0)

    def test_storage_round_trip(self):
        self.assertIn("skills", outfits.OWN_GROUPS)
        self.assertIn("skills", outfits.OWN_TIMING)
        self.assertEqual(outfits._clean_groups({"skills": {"learn1_skill": "10041", "junk": 1}}),
                         {"skills": {"learn1_skill": 10041}})


class GateTableTests(unittest.TestCase):
    def setUp(self):
        self.rows = {KILLIA: learn_row(KILLIA, KILLIA_LEARN), PLAIN: learn_row(PLAIN, []),
                     WARRIOR_OUTFIT: learn_row(WARRIOR_OUTFIT, [])}
        self.own = {WARRIOR_OUTFIT: OWN_GROUP}
        outfits._follow_base(self.rows, [(KILLIA, PLAIN), (KILLIA, WARRIOR_OUTFIT)], own_fields=self.own)
        self.records = [(0, KILLIA, 1), (0, PLAIN, 2), (0, WARRIOR_OUTFIT, 3)]

    def test_other_classes_hide_the_outfits_skills(self):
        pairs = skillgate.hidden_pairs(self.records, [KILLIA], self.rows, self.own, MAGIC)
        self.assertEqual(pairs, sorted((c, s) for c in (KILLIA, PLAIN) for s in OWN))

    def test_character_spells_weapon_and_magichange_never_hidden(self):
        sk = dict(OWN_GROUP["skills"])
        for k, s in ((8, SPELL), (9, WEAPON), (10, MAGICHANGE)):
            sk[f"learn{k}_skill"], sk[f"learn{k}_level"] = s, 1
        own = {WARRIOR_OUTFIT: {"skills": sk}}
        outfits._follow_base(self.rows, [(KILLIA, WARRIOR_OUTFIT)], own_fields=own)
        hidden = {s for _, s in skillgate.hidden_pairs(self.records, [KILLIA], self.rows, own, MAGIC)}
        self.assertEqual(hidden, set(OWN))           # not Killia's 10011.., not the spell/weapon/Magichange skill

    def test_two_outfits_with_different_skills(self):
        self.rows[PLAIN] = learn_row(PLAIN, KILLIA_LEARN + [(OWN[1], 1)])
        own = {WARRIOR_OUTFIT: {"skills": {"learn1_skill": OWN[0], "learn1_level": 1}},
               PLAIN: {"skills": {"learn1_skill": OWN[1], "learn1_level": 1}}}
        self.rows[WARRIOR_OUTFIT] = learn_row(WARRIOR_OUTFIT, [(OWN[0], 1)])
        pairs = set(skillgate.hidden_pairs(self.records, [KILLIA], self.rows, own, MAGIC))
        self.assertEqual(pairs, {(KILLIA, OWN[0]), (KILLIA, OWN[1]), (PLAIN, OWN[0]), (WARRIOR_OUTFIT, OWN[1])})

    def test_no_own_skills_no_table(self):
        self.assertEqual(skillgate.hidden_pairs(self.records, [KILLIA], self.rows, {}, MAGIC), [])
        self.assertEqual(skillgate.patch(b"exe", [], log=lambda *a: None), b"exe")


class ApplyBitTests(unittest.TestCase):
    def test_skills_bit_and_byte_identical_without(self):
        self.assertEqual(outfitapply.masks({WARRIOR_OUTFIT: OWN_GROUP}), {WARRIOR_OUTFIT: 64})
        ev = {WARRIOR_OUTFIT: {"evilities": {"evility1": 1}}}
        before = outfitapply.src(outfitapply.masks(ev))
        self.assertNotIn("test bl, 64", before[2])
        both = outfitapply.src(outfitapply.masks({WARRIOR_OUTFIT: {**ev[WARRIOR_OUTFIT], **OWN_GROUP}}))
        self.assertIn("test bl, 64", both[2])
        self.assertEqual(before, outfitapply.src({WARRIOR_OUTFIT: 1}))


class ModshareTests(unittest.TestCase):
    """an outfit's own learnset names magic.dat ids: they move with the skill claims (OUTFITOVL1's pack fixture)"""

    def setUp(self):
        import contextlib
        import tempfile
        sys.path.insert(0, str(KIT / "tests"))
        import test_outfitovl1 as ovl
        self.ovl = ovl
        self.tmp = tempfile.TemporaryDirectory(prefix="outfitskill1-share-")
        self.addCleanup(self.tmp.cleanup)
        self.patches = contextlib.ExitStack()
        self.addCleanup(self.patches.close)
        self.patches.enter_context(mock.patch("d5lib.database.load_table",
                                              lambda name, _b: ovl.Vanilla(range(13000))))
        self.patches.enter_context(mock.patch("d5lib.sprites.used_sprite_numbers", lambda fs: set()))

    def test_own_skill_ids_move_with_the_skill_claims(self):
        from d5lib import modshare
        pkg = self.ovl.make_pack(self.tmp.name, "pkg", 30100, 14000)
        od = pkg.load_patch("outfits", "outfits.json")
        od["own_fields"]["30100"]["skills"] = {"learn1_skill": 12001, "learn1_level": 5,
                                               "learn2_skill": 10011, "learn2_level": 8}
        pkg.save_patch("outfits", "outfits.json", od)
        modshare.apply(pkg, {"skill": {12001: 12501}, "class": {30100: 30101}})
        sk = pkg.load_patch("outfits", "outfits.json")["own_fields"]["30101"]["skills"]
        self.assertEqual((sk["learn1_skill"], sk["learn1_level"], sk["learn2_skill"]), (12501, 5, 10011))


# ------------------------------------------------------------------------------------------ Unicorn (game code)
SLOTS = 0x1401D68A0            # cmdmenu_env_stat_row_skill_slots(unit, out[512]) -> n (Steam)
REFRESH = 0x1401D4F30          # unit_stats_skills_refresh(unit) (Steam; unit_recalc calls it)
CAN_USE = 0x140155280          # cmdmenu_env_stat_row_can_use_skill (list_skills' call, Steam)


def _killia():
    p = LIVE / "killia_before.bin"
    if not p.exists():
        pytest.skip("needs Killia's record (outfitown2-live/killia_before.bin)")
    return bytearray(p.read_bytes()[:REC])


class Rig:
    def __init__(self, exe_path, rows):
        sys.path.insert(0, str(KIT / "tools"))
        import stat_oracle as so
        self.so = so
        db = so.vanilla_db()
        self.emu = e = so.Emu(exe_path=exe_path, db=db)
        t = database.load_table("char.dat", db.raw["char.dat"])
        base = next(r for r in t.rows if r["id"] == KILLIA)
        for cid, learn in rows.items():
            r = t.add_row(copy_from=t.rows.index(base))
            r.set("id", cid)
            if learn is not None:
                for k in range(1, 17):
                    s, lv = learn[k - 1] if k <= len(learn) else (0, 0)
                    r.set(f"learn{k}_skill", s)
                    r.set(f"learn{k}_level", lv)
                r.set("learn_count", len(learn))
        raws = sorted((bytes(r.raw) for r in t.rows), key=lambda b: struct.unpack_from('<I', b, 0xD0)[0])
        self.index = {struct.unpack_from('<I', b, 0xD0)[0]: i for i, b in enumerate(raws)}
        e.set_chars(struct.pack('<I', len(raws)) + b''.join(raws))
        self.unit = e.alloc(bytes(REC))
        self.out = e.alloc(bytes(4 * 512))

    def wear(self, unit, cls):
        struct.pack_into('<I', unit, 0x2E04, cls)
        struct.pack_into('<h', unit, 0x2E0A, self.index[cls])

    def refresh(self, unit):
        self.emu.mu.mem_write(self.unit, bytes(unit))
        self.emu.call(REFRESH, [self.unit])
        return bytearray(self.emu.read(self.unit, REC))

    def listed(self, unit):
        """the skill ids the battle Skill menu lists for this record"""
        self.emu.mu.mem_write(self.unit, bytes(unit))
        n = self.emu.call(SLOTS, [self.unit, self.out]) & 0xFFFFFFFF
        idx = struct.unpack_from(f'<{n}i', self.emu.read(self.out, 4 * n))
        return [struct.unpack_from('<I', unit, 0xCC4 + 16 * i)[0] for i in idx]


def entry(unit, sid):
    n = struct.unpack_from('<h', unit, 0x2CC0)[0]
    for i in range(n):
        e = unit[0xCC0 + 16 * i:0xCD0 + 16 * i]
        if struct.unpack_from('<I', e, 4)[0] == sid:
            return bytes(e)
    return None


OUTFIT_ROWS = {PLAIN: None, WARRIOR_OUTFIT: KILLIA_LEARN[:4] + [(30011, 1), (30012, 1), (30013, 1),
                                                                  (OWN[0], 8), (OWN[1], 1)]}


@pytest.fixture(scope="module")
def rigs(tmp_path_factory):
    if not EXE.exists():
        pytest.skip("needs the clean Disgaea 5 exe")
    from d5lib import exemap
    data = EXE.read_bytes()
    found = skillgate.sites(data)
    assert set(found) == {"skill_slots", "list_skills"}
    assert found["skill_slots"][2] == 0x1401CB080 and found["list_skills"][2] == CAN_USE
    pairs = sorted((c, s) for c in (KILLIA, PLAIN) for s in OWN)
    old = exemap.ACTIVE
    try:
        exemap.use(exemap.translator_for(data))
        exemap.reset_ledger()
        patched = skillgate.patch(data, pairs, log=lambda *a: None)
    finally:
        exemap.reset_ledger()
        exemap.use(old)
    d = tmp_path_factory.mktemp("os1")
    (d / "patched.exe").write_bytes(patched)
    return {"vanilla": Rig(EXE, OUTFIT_ROWS), "patched": Rig(d / "patched.exe", OUTFIT_ROWS), "exe": patched}


def test_round_trip_keeps_level_and_gate_hides(rigs):
    v, p = rigs["vanilla"], rigs["patched"]
    u = _killia()
    assert entry(u, OWN[0]) is None
    # wear the outfit: the game's refresh grants its own skills (kind 1, level 1)
    p.wear(u, WARRIOR_OUTFIT)
    u = p.refresh(u)
    e = entry(u, OWN[0])
    assert e is not None and e[8] == 1
    # the unit uses it: level 7, EXP 1000 in its entry
    e = bytearray(e)
    struct.pack_into('<I', e, 0, 1000)
    e[9] = 7
    i = next(i for i in range(struct.unpack_from('<h', u, 0x2CC0)[0])
             if struct.unpack_from('<I', u, 0xCC4 + 16 * i)[0] == OWN[0])
    u[0xCC0 + 16 * i:0xCD0 + 16 * i] = e
    worn = p.listed(u)
    assert OWN[0] in worn and worn == v.listed(u)
    # switch to the plain outfit and to Killia: kept with its level and EXP, hidden only with the gate
    for cls in (PLAIN, KILLIA):
        p.wear(u, cls)
        u2 = p.refresh(u)
        assert entry(u2, OWN[0]) == bytes(e)
        assert OWN[0] in v.listed(u2)
        got = p.listed(u2)
        assert OWN[0] not in got and OWN[1] not in got
        assert got == [s for s in v.listed(u2) if s not in OWN]      # nothing else changes
        assert 10011 in got                                           # Killia's own skill stays
    # back in the outfit: there again, level 7 / EXP 1000
    p.wear(u2, WARRIOR_OUTFIT)
    u3 = p.refresh(u2)
    assert entry(u3, OWN[0]) == bytes(e)
    assert OWN[0] in p.listed(u3) and p.listed(u3) == v.listed(u3)


def test_ai_stub(rigs):
    """list_skills' call goes to the stub: hidden -> 0 without asking the game; otherwise straight to can_use_skill"""
    from unicorn import UC_HOOK_CODE
    from unicorn import x86_const as X
    p = rigs["patched"]
    site = skillgate.sites(rigs["exe"]).get("list_skills")
    assert site is not None and site[2] != CAN_USE          # redirected into .d5sg
    stub = site[2]
    e = p.emu
    u = _killia()
    actor = e.alloc(bytes(0x400))
    e.put(actor + 0x240, p.unit)
    row = e.alloc(struct.pack('<I', OWN[0]) + bytes(1136))
    reached = []

    def hit(mu, addr, size, _):
        reached.append(addr)
        rsp = mu.reg_read(X.UC_X86_REG_RSP)
        mu.reg_write(X.UC_X86_REG_RAX, 7)
        mu.reg_write(X.UC_X86_REG_RIP, struct.unpack('<Q', mu.mem_read(rsp, 8))[0])
        mu.reg_write(X.UC_X86_REG_RSP, rsp + 8)

    h = e.mu.hook_add(UC_HOOK_CODE, hit, begin=CAN_USE, end=CAN_USE)
    try:
        for cls, want, asked in ((KILLIA, 0, False), (WARRIOR_OUTFIT, 7, True)):
            reached.clear()
            p.wear(u, cls)
            e.mu.mem_write(p.unit, bytes(u))
            assert e.call(stub, [actor, row, 3]) & 0xFFFFFFFF == want
            assert bool(reached) == asked
        e.mu.mem_write(row, struct.pack('<I', 10011))        # Killia's own skill: always the game's answer
        p.wear(u, KILLIA)
        e.mu.mem_write(p.unit, bytes(u))
        reached.clear()
        assert e.call(stub, [actor, row, 3]) & 0xFFFFFFFF == 7 and reached
    finally:
        e.mu.hook_del(h)


# ------------------------------------------------------------------------------------------ the dialog
class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_dialog_has_skills_and_overload_boxes(self):
        import tempfile
        from types import SimpleNamespace
        from d5gui import outfitown
        from d5lib import modsys
        sys.path.insert(0, str(KIT / "tests"))
        import test_outfitovl1 as ovl
        base = ovl.char_row(KILLIA, overload_id=1, name_EN="Killia", learn_count=len(KILLIA_LEARN),
                            **{f"learn{k}_{x}": v for k, sl in enumerate(KILLIA_LEARN, 1)
                               for x, v in zip(("skill", "level"), sl)})
        out = ovl.char_row(WARRIOR_OUTFIT, overload_id=1, learn_count=0)
        with tempfile.TemporaryDirectory(prefix="outfitskill1-ui-") as d:
            mod = modsys.Mod(os.path.join(d, "pack"))
            outfits.save(mod, [[KILLIA, WARRIOR_OUTFIT]])
            svc = SimpleNamespace(table=lambda m: SimpleNamespace(rows=[base, out]), ref_tooltips=lambda m: {})
            names = {0: "(none)", 1: "Killia's", OWN[0]: "Dazzling Eyes", 10011: "Exploding Tiger"}
            with mock.patch("d5gui.pages.characters.table_names", lambda svc, m: names):
                dlg = outfitown.OwnFieldsDialog(svc, mod, KILLIA, WARRIOR_OUTFIT, "Killia", "Warrior")
            self.assertIn("skills", dlg.groups)
            self.assertIn("overload", dlg.groups)
            self.assertFalse(dlg.groups["skills"].isChecked())
            self.assertEqual(dlg.widgets["learn1_skill"][1].value(), 10011)       # prefilled from Killia
            self.assertEqual(dlg.widgets["overload_id"][1].value(), 1)
            dlg.groups["skills"].setChecked(True)
            dlg.widgets["learn6_skill"][1].set_value(OWN[0])
            dlg.widgets["learn6_level"][1].setValue(8)
            vals = dlg.values()["skills"]
            self.assertEqual((vals["learn6_skill"], vals["learn6_level"], vals["learn1_skill"]), (OWN[0], 8, 10011))
            shot = os.environ.get("OUTFITSKILL1_SHOT")
            if shot:
                from PyQt6.QtWidgets import QScrollArea
                dlg.groups["overload"].setChecked(True)
                dlg.resize(900, 1200)
                dlg.show()
                self.app.processEvents()
                dlg.findChild(QScrollArea).widget().grab().save(shot)      # every box, not just the first screen
                dlg.groups["overload"].setChecked(False)
            dlg.save()
            self.assertEqual(outfits.load_own_fields(mod)[WARRIOR_OUTFIT]["skills"]["learn6_skill"], OWN[0])


def test_runs_after_the_evility_wrapper_and_chains_to_it():
    """list_skills' can_use_skill call is also the evility extension's (D4SIG10, which refuses a site that no longer
    calls the game's function): the gate's finalizer runs after it and its stub jumps on to the evility wrapper"""
    if not EXE.exists():
        pytest.skip("needs the clean Disgaea 5 exe")
    import capstone
    import pefile
    from d5lib import evility, exemap, modsys
    modsys.load_handlers(log=lambda *a: None)
    order = [f.__module__ for f in modsys.ordered_finalizers()]
    assert order.index("d5lib.outfits") < order.index("d5lib.evility") < order.index("d5lib.skillgate")
    assert order.index("d5lib.skillgate") < order.index("d5lib.exebytes")
    data = EXE.read_bytes()
    old = exemap.ACTIVE
    try:
        exemap.use(exemap.translator_for(data))
        exemap.reset_ledger()
        with exemap.owner("evility"):          # the installer runs each finalizer under its own ledger owner
            e1 = evility.build_patch(data, {}, None)
        wrapped = skillgate.sites(e1)["list_skills"][2]
        assert wrapped != CAN_USE
        with exemap.owner("skillgate"):        # OUTFITSET1: used to raise SiteClash here (install left the gate out)
            e2 = skillgate.patch(e1, [(KILLIA, OWN[0])], log=lambda *a: None)
        claimed = {(e["start"], e["end"]) for e in exemap.LEDGER}
    finally:
        exemap.reset_ledger()
        exemap.use(old)
    found = skillgate.sites(e2)
    assert {(found[k][0], found[k][0] + 5) for k in found} <= claimed      # both sites in the site ledger
    stub = found["list_skills"][2]
    pe = pefile.PE(data=e2, fast_load=True)
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    jumps = [int(i.op_str, 16) for i in md.disasm(pe.get_data(stub - 0x140000000, 96), stub) if i.mnemonic == "jmp"]
    assert jumps == [wrapped]


def test_the_switch_grants_the_outfits_skills_at_once(tmp_path):
    """OUTFITOWN2's rig (outfit_pick's own sequence + outfit_apply on the clean exe): an outfit that owns skills makes
    the switch run unit_recalc, whose refresh grants its skills; switching back keeps the entry as it was"""
    if not EXE.exists():
        pytest.skip("needs the clean Disgaea 5 exe")
    sys.path.insert(0, str(KIT / "tests"))
    import test_outfitown2 as own2
    learn = {}
    for k, (s, lv) in enumerate(OUTFIT_ROWS[WARRIOR_OUTFIT], 1):
        learn[f"learn{k}_skill"], learn[f"learn{k}_level"] = s, lv
    learn["learn_count"] = len(OUTFIT_ROWS[WARRIOR_OUTFIT])
    masks = outfitapply.masks({WARRIOR_OUTFIT: OWN_GROUP})
    rig = own2.Rig(tmp_path, masks, {WARRIOR_OUTFIT: learn, PLAIN: {}})
    own2.start_unit(rig)
    u0 = rig.unit()
    assert entry(u0, OWN[0]) is None
    n0 = rig.recalcs
    u1 = rig.switch(WARRIOR_OUTFIT)
    assert rig.recalcs == n0 + 1                       # the skills bit: the switch recomputes
    e = entry(u1, OWN[0])
    assert e is not None and e[8] == 1 and entry(u1, OWN[1]) is not None
    u2 = rig.switch(KILLIA)
    assert rig.recalcs == n0 + 2
    assert entry(u2, OWN[0]) == e                      # kept with its level and EXP; the gate hides it (above)
    u3 = rig.switch(PLAIN)                             # plain -> plain owner-less switch: nothing to do
    assert entry(u3, OWN[0]) == e and rig.recalcs == n0 + 2
