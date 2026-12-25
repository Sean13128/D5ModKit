"""Outfit system: an in-game 'Outfit' list in the unit menu that switches a unit between char.dat rows.

The feature itself (unit menu entry, outfit switching, per-outfit custom colours, faces) comes from the
"Outfit System" mod (patches/outfits/system.json); content mods only add outfits and need it enabled.

Mod data: patches/outfits/outfits.json
    {"pairs": [[550, 470]],               # [base class id, outfit class id]
     "names": {"470": "Swimsuit"},        # menu name of every outfit (default "Outfit N")
     "own_sprites": [9550, 9551],         # outfit sprites that carry their own full animation set
     "hide": [473]}                       # other mods' outfits this mod takes out of the Outfit list (e.g. an
                                          # outfit made into a character of its own, d5lib.charstudio); their
                                          # rows and files stay, so units wearing them keep working
    patches/outfits/face_470.png          # optional face picture (status panel / character list)
The outfit row re-uses an unused 'dummy' unique slot (id < 1000, so the game treats it as a unique
character and no row is inserted -> old saves stay valid).  It is a copy of the base row (same stats,
skills, name) with its own sprite number and its own colour id (= the slot id), which selects the face
(resident block 9017, animation = colour id) and the portrait / cut-in (anm 10000 + colour id).
At build time every enabled mod's outfits are collected: the exe gets the menu code (d5lib.exepatch),
StringListDataBase the menu strings, the resident sprite pack the faces (d5lib.facepatch).
"""
import json
import os
import pickle
from collections import namedtuple

from . import anm, database, dbpatch, exemap, exepatch, sprites
from .gamefs import EXE_FILE
from .modsys import register_patch_handler, register_finalizer

# Source screen pictures (cut-in / status portrait) are pasted with their own background: the automatic white
# removal left outlines semi-transparent on the imported art (owner decision 2026-10-27, playtest PT1027 S3).
# The previous settings stay available as an opt-in: D5MODKIT_D4_MATTE=1 (imgtools.screen_picture).
PORTRAIT_MATTE = dict(threshold=246, spread=10, upper=0.25)

LABEL_ID = 40006        # "Outfit"
HELP_ID = 40007         # help line of the outfit entries
DEFAULT_ID = 40008      # "Default"
MORE_ID = 40009         # "More outfits" (the next page of a long list, exepatch.OUTFIT_PAGE per page)
NAME_BASE = 40010       # outfit names: 40010, 40011, ...
STRINGS = "Database/Database_0.dat/StringListDataBase.dat"
CHAR = "Database/Database_0.dat/char.dat"
MAGIC = "Database/Database_0.dat/magic.dat"
RESIDENT = ("Anime/ANM_HI_JP.dat/anm_resident.lzs", "Anime/ANM_HI_EN.dat/anm_resident.lzs")
LANGS = ("JP", "EN", "FR", "CHN", "KOR")
LABELS = {"JP": "衣装", "EN": "Outfit", "FR": "Tenue", "CHN": "服裝", "KOR": "의상"}
HELPS = {"JP": "衣装を変更します", "EN": "Change into another outfit.", "FR": "Changer de tenue.",
         "CHN": "更換服裝。", "KOR": "의상을 변경합니다."}
DEFAULTS = {"JP": "デフォルト", "EN": "Default", "FR": "Par défaut", "CHN": "預設", "KOR": "기본"}
MORES = {"JP": "次の衣装へ", "EN": "More outfits...", "FR": "Autres tenues...", "CHN": "更多服裝", "KOR": "다른 의상"}
# Own colour ids for outfits: the game keys a character's graphics by colour id -- status/Status face
# (resident block 9017, anim 10000 + colour), framed battle face (9017, anim = colour), skill cut-in
# name banner (block 9018), portrait / cut-in (anm 10000 + colour), small list icons (texture.dat face
# atlases, SMALL_FACE_IDS).  All of them are created for the outfit's colour id (= its slot).
OWN_COLOUR_IDS = True     # for slots in SMALL_FACE_IDS (every colour-keyed resource is provided)
# small face icons (character list rows, 48 / 64 px): texturedatabase ids of the face cells the game
# uses for a colour id.  Verified in game: colour 470 -> cell 1 of wf_unique02 (colours 10..490 map to
# 10835 / 11652 + colour/10; 500+ start the next atlas).  Colours 470-490 belong only to the unused
# 'Unique Dummy' rows, so these outfit slots get their own colour id and list icon.  Other slots keep
# the base character's colour id (own sprite, faces in status / battle and portrait still work; the
# list icon is then the normal face).
SMALL_FACE_IDS = {470: (10882, 11699), 480: (10883, 11700), 490: (10884, 11701)}
SMALL_FACE_FILES = [(10836, 10881, "wf_unique01_48px.txf"), (10881, 10886, "wf_unique02_48px.txf"),
                    (10886, 10923, "wf_unique03_48px.txf"), (11653, 11698, "wf_unique01_64px.txf"),
                    (11698, 11703, "wf_unique02_64px.txf"), (11703, 11740, "wf_unique03_64px.txf")]
TEXTURES = "Start/Start_JP.dat/texture.dat"
# unused unique rows ('Unique Dummy' / 'DLC Dummy') that can hold outfits
FREE_SLOTS = [470, 480, 490, 950, 960, 970, 980, 990]
# more slots: new char.dat rows (unique ids below 1000 that the game doesn't use).  The game sorts the table by
# id, so later rows move; the kit's runtime re-points old saves' units (d5lib/native/d5rows.inc.c).
# (498 / 499 would need anm00500 / 00501, which are Seraphina's)
EXTRA_SLOTS = [i for d in (470, 480, 490) for i in range(d + 1, d + 10) if i < 498]


def _data(mod):
    return mod.load_patch("outfits", "outfits.json") or {}


def load(mod):
    return _data(mod).get("pairs", [])


def load_own(mod):
    return _data(mod).get("own_sprites", [])


def load_names(mod):
    return {int(k): v for k, v in _data(mod).get("names", {}).items()}


def load_colours(mod):
    """Declared looks: {class id: colour id}.  A declared outfit is ONE look whose graphics key on the colour the
    mod declares (a source-game costume at its own high art number N), not on its class id: no sibling ranks
    (it is not a generic family even when its class id is >= 1000), no colour copies at cid+1..+9.  An id that is
    not declared keeps the Kit's own rules (colour id = the slot)."""
    return {int(k): int(v) for k, v in (_data(mod).get("colours") or {}).items()}


def load_bodies(mod):
    """Declared looks whose BODY KIND differs from their character's: {class id: the vanilla sprite whose body,
    motion set and (for a monster) companion the look is built on}.  2000..2999 = a monster body (the Kit's own
    convention, scalepatch/newclasses), any other sprite = a humanoid body.  The declaration is what tells
    `_finalize_outfits` which sprite the monster normal-attack events (12010000 + sprite) are copied from: the
    character's own sprite has no monster scripts when the character is humanoid."""
    return {int(k): int(v) for k, v in (_data(mod).get("bodies") or {}).items()}


def load_portraits(mod):
    """Declared looks' portrait provenance: {class id: "own" | "donor"}.

    K2C/DECISIONS 2026-11-06: a source look with no cut-in keeps the base character's portrait, and that is LABELLED
    (`donor`) in the pack and its receipt instead of passing as the look's own art.  The tracker reads it."""
    return {int(k): str(v) for k, v in (_data(mod).get("portraits") or {}).items()}


def load_own_voice(mod):
    """Declared looks that speak with their OWN voice: [class id] (`outfits.json` `own_voice`).

    VOICE1b: an outfit row follows its character's row in everything but the look (`_follow_base`), voice included,
    so a later mod that changes the character's voice changes it whatever the character wears.  A source-game costume
    with its own voice bank is the exception and must say so here; an outfit that is not listed follows as before."""
    return [int(x) for x in _data(mod).get("own_voice") or []]


def set_own_voice(mod, slots):
    """Record which of the pack's outfit rows keep their own voice_id (replaces the list; empty removes the key)."""
    data = dict(_data(mod))
    have = {int(p[1]) for p in data.get("pairs", [])}
    keep = sorted({int(x) for x in slots} & have)
    if keep:
        data["own_voice"] = keep
    else:
        data.pop("own_voice", None)
    mod.save_patch("outfits", "outfits.json", data)
    return keep



def own_voice_id(mod, slot):
    """the voice_id the pack writes on outfit `slot`'s row (its added char.dat row), or None when the pack does not
    add that row (OUTFITVOICE1)"""
    patch = mod.load_patch("db", "char.dat.json") or {}
    return next((int(r["voice_id"]) for r in patch.get("added") or [] if int(r["id"]) == int(slot)
                 and r.get("voice_id") is not None), None)


def set_own_voice_id(mod, slot, voice_id, fs=None):
    """OUTFITVOICE1: outfit `slot` speaks with voice `voice_id` of its own (declared in `own_voice`, so
    _follow_base keeps it), or -- voice_id None -- follows its character's voice again (undeclared; the row's value
    is then overwritten at install).  The row's voice_id is written in the pack: on its added char.dat row, else
    (an outfit made in a reserved row) through the table diff, which needs `fs`.  -> the slots declared"""
    slot = int(slot)
    if slot not in {int(p[1]) for p in load(mod)}:
        raise ValueError(f"{slot} is not an outfit of this mod")
    declared = set(load_own_voice(mod))
    if voice_id is None:
        return set_own_voice(mod, declared - {slot})
    voice_id = int(voice_id)
    patch = mod.load_patch("db", "char.dat.json") or {}
    row = next((r for r in patch.get("added") or [] if int(r["id"]) == slot), None)
    if row is not None:
        if row.get("voice_id") != voice_id:
            row["voice_id"] = voice_id
            mod.save_patch("db", "char.dat.json", patch)
    else:
        if fs is None:
            raise ValueError(f"outfit {slot} is not a row this mod adds: the game files are needed to change it")
        van, ed = _char_tables(fs, mod)
        r = next((x for x in ed.rows if int(x["id"]) == slot), None)
        if r is None:
            raise ValueError(f"char.dat has no row {slot}")
        r.set("voice_id", voice_id)
        mod.save_patch("db", "char.dat.json", dbpatch.diff_table(van, ed))
    return set_own_voice(mod, declared | {slot})

# OUTFITOWN1: field groups an outfit may keep values of its own for (`outfits.json` `own_fields`), instead of following
# its character's row.  {group: (label, char.dat fields)}; the order is the GUI's.
_STATS = ("HP", "SP", "ATK", "DEF", "INT", "RES", "HIT", "SPD")
OWN_GROUPS = {
    # OUTFITOVL1: the game reads a unit's Overload from its CURRENT class row (0x14015DBF0 -> char.dat +0xCC, live at
    # every Overload site), so an outfit's own overload_id needs no unit copy and no switch hook: the row keeps it.
    "overload": ("Overload", ("overload_id",)),
    "evilities": ("Evilities", tuple(dbpatch.EVILITIES)),
    "base_stats": ("Base stats", tuple(f"base_{s}" for s in _STATS)),
    "aptitudes": ("Aptitudes", tuple(f"apt_{s}" for s in _STATS)),
    "weapon_mastery": ("Weapon mastery", ("mastery_fist", "mastery_sword", "mastery_spear", "mastery_bow",
                                          "mastery_gun", "mastery_axe", "mastery_staff", "mastery_monster_phys",
                                          "mastery_monster_mag")),
    "movement": ("Movement", ("MOV", "JMP", "counter", "throw", "crit")),
    "resistances": ("Elemental resistances", ("res_fire", "res_wind", "res_ice", "res_star")),
    "weapon_resistances": ("Weapon resistances", ("wres_fist", "wres_sword", "wres_spear", "wres_bow", "wres_gun",
                                                  "wres_axe", "wres_staff", "wres_monster")),
    # OUTFITSKILL1: the outfit's own learnset (skill + level learned, packed to the front; learn_count follows).  The
    # game grants the learnset of the row worn; d5lib.skillgate hides the skills only an outfit owns while another
    # class of the character is worn (the skill list entry, with its level and EXP, is never removed).
    "skills": ("Learned skills", tuple(f"learn{k}_{x}" for k in range(1, 17) for x in ("skill", "level"))),
}

# what a switch to the outfit does with each group in game (shown in the GUI; OUTFITOWN1 research, OUTFITOWN2 switch
# hook d5lib.outfitapply, see docs/OUTFITS.md "Own values")
_SWITCH = ("Changes as soon as the unit switches outfit: the difference between this outfit's value and its "
           "character's is added to the unit, and switching back takes it off again, so what the unit earned "
           "on top stays.")
OWN_TIMING = {
    "evilities": ("Changes as soon as the unit switches outfit: the character's own evilities that this outfit "
                  "lacks give their place to the outfit's, and switching back gives them back. Evilities the unit "
                  "learned are not touched."),
    "base_stats": _SWITCH + " Stats move by the difference x (level + 1) / 2 (how the game sizes a new unit's "
                            "stats); later level-ups grow by the outfit's values.",
    "aptitudes": _SWITCH,
    "weapon_mastery": _SWITCH,
    "movement": _SWITCH,
    "resistances": _SWITCH,
    "weapon_resistances": "Changes as soon as the unit switches outfit (the game reads it from the outfit every "
                          "time damage is worked out).",
    "overload": "Changes as soon as the unit switches outfit: the game reads a unit's Overload from the class row "
                "it currently wears every time (0x14015DBF0, the game's Overload sites all go through it), so no "
                "value is copied into the unit and switching back gives the character's Overload again.",
    "skills": ("The unit learns this outfit's skills while it wears the outfit (at the switch, when it has reached "
               "the level given). A skill only this outfit has can be used only while it is worn: in another outfit "
               "or as the character it is left out of the battle Skill menu and the AI's choices, but the unit keeps "
               "it with its level and EXP, so switching back gives it back as it was (the status Skills screen "
               "still lists it). The character's own skills, spells, weapon skills and Magichange are never "
               "hidden."),
}


def load_own_fields(mod):
    """Outfits that keep their own values for some field groups: {slot: {group: {field: int}}}.

    OUTFITOWN1: by default an outfit row follows its character's row (`_follow_base`); a group listed here keeps the
    values given (an outfit with its own evilities, stats or weapon mastery).  Unknown groups / fields are dropped."""
    out = {}
    for k, groups in (_data(mod).get("own_fields") or {}).items():
        g = _clean_groups(groups)
        if g:
            out[int(k)] = g
    return out


def _clean_groups(groups):
    out = {}
    for name, vals in (groups or {}).items():
        if name not in OWN_GROUPS or not isinstance(vals, dict):
            continue
        fields = OWN_GROUPS[name][1]
        v = {f: int(vals[f]) for f in fields if f in vals}
        if v:
            out[name] = v
    return out


# OUTFITSRCDEL2: an outfit stores plain ids in `own_fields` (evilities, learned skills, Overload) and `own_voice`
# (the added char.dat row's voice_id).  Deleting the mod that DEFINES one of those ids leaves the outfit row with a
# dangling id: the build used to install it silently (the game then shows nothing / falls back).  These helpers find
# the outfits another mod's deletion would hurt (Home > Delete asks first) and what the install build reports.
Ref = namedtuple("Ref", "slot outfit kind id")
Finding = namedtuple("Finding", "mod_id mod_name slot outfit kind id defined_by")
KIND_LABEL = {"evility": ("evility", "evilities"), "skill": ("skill", "skills"),
              "overload": ("overload", "overloads"), "voice": ("voice", "voices")}
_REF_GROUP = {"evility": "evilities", "skill": "skills", "overload": "overload"}


class OutfitDependencyError(RuntimeError):
    """Deleting a mod would leave outfits in other mods with ids only that mod defines (deletion_findings)."""

    def __init__(self, findings):
        self.findings = list(findings)
        super().__init__("Deleting this mod would leave outfits in other mods with missing values:\n"
                         + describe_findings(self.findings))


def _patch(mod, handler, name):
    try:
        d = mod.load_patch(handler, name)
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _db_patch(mod, table):
    """the mod's database patch for `table` (patches/db/<table>.json, by file name, as the kit writes them)"""
    try:
        names = mod.list_patches("db")
    except OSError:
        return {}
    want = table.lower() + ".json"
    for fn in names:
        if fn.lower() == want:
            return _patch(mod, "db", fn)
    return {}


def _added_ids(patch):
    out = set()
    for r in patch.get("added") or []:
        if isinstance(r, dict) and r.get("id") is not None:
            try:
                out.add(int(r["id"]))
            except (TypeError, ValueError):
                pass
    for ins in patch.get("insert") or []:
        if not isinstance(ins, dict):
            continue
        for r in ins.get("rows") or []:
            if isinstance(r, dict) and r.get("id") is not None:
                try:
                    out.add(int(r["id"]))
                except (TypeError, ValueError):
                    pass
    return out


def defined_ids(mod):
    """{kind: {ids}} the mod DEFINES (adds rows / entries for): evilities (Skill.dat added rows and evilities.json
    behaviours), skills (magic.dat added rows), voices (voices.json), Overloads (overloads.json)."""
    def ints(d):
        return {int(k) for k in (d or {}) if str(k).lstrip("-").isdigit()}
    ev = _added_ids(_db_patch(mod, "Skill.dat"))
    ev |= ints(_patch(mod, "evilities", "evilities.json").get("evilities"))
    sk = _added_ids(_db_patch(mod, "magic.dat"))
    vo = ints(_patch(mod, "voices", "voices.json").get("voices"))
    ov = ints(_patch(mod, "overloads", "overloads.json").get("overloads"))
    return {"evility": ev, "skill": sk, "voice": vo, "overload": ov}


def _own_voice_ref(mod, slot):
    vid = own_voice_id(mod, slot)
    if vid is not None:
        return int(vid)
    patch = _patch(mod, "db", "char.dat.json")
    if patch.get("key") == "id":
        r = (patch.get("rows") or {}).get(str(int(slot)))
        if isinstance(r, dict) and r.get("voice_id") is not None:
            try:
                return int(r["voice_id"])
            except (TypeError, ValueError):
                return 0
    return 0


def _own_fields_ids(groups):
    """[(kind, id)] of one outfit's own_fields groups (ids > 0 only)"""
    out = []
    fields_of = {"evility": dbpatch.EVILITIES,
                 "skill": tuple(f for f in OWN_GROUPS["skills"][1] if f.endswith("_skill")),
                 "overload": ("overload_id",)}
    for kind, fields in fields_of.items():
        vals = (groups or {}).get(_REF_GROUP[kind]) or {}
        if not isinstance(vals, dict):
            continue
        for f in fields:
            try:
                v = int(vals.get(f, 0))
            except (TypeError, ValueError):
                continue
            if v > 0:
                out.append((kind, v))
    return out


def outfit_references(mod):
    """[Ref] the ids a mod's outfits take from elsewhere: own_fields evilities/skills/Overload and each own_voice
    outfit's voice id (its added row's voice_id)."""
    names = load_names(mod)
    refs = []
    for slot, groups in load_own_fields(mod).items():
        for kind, i in _own_fields_ids(groups):
            refs.append(Ref(int(slot), names.get(int(slot)), kind, i))
    for slot in load_own_voice(mod):
        vid = _own_voice_ref(mod, slot)
        if vid > 0:
            refs.append(Ref(int(slot), names.get(int(slot)), "voice", vid))
    return refs


def missing_refs(refs, known):
    """[Ref] whose id is not in `known[kind]` (a set); known[kind] None = that table could not be read: no claim."""
    return [r for r in refs if known.get(r.kind) is not None and r.id not in known[r.kind]]


def deletion_findings(mods, delete_ids):
    """[Finding] for outfits in mods NOT being deleted whose own ids are defined only by the mods being deleted (no
    other installed mod defines them).  An outfit and its definer deleted together are safe, and so is an id the
    outfit's own mod (or any other remaining mod) also defines."""
    delete_ids = {str(x) for x in delete_ids}
    mods = list(mods)
    keep = [m for m in mods if m.id not in delete_ids]
    gone = [m for m in mods if m.id in delete_ids]
    if not keep or not gone:
        return []
    refs = [(m, outfit_references(m)) for m in keep]
    if not any(rs for _, rs in refs):
        return []
    gone_by_mod = {m.id: defined_ids(m) for m in gone}
    gone_def, keep_def = {}, {}
    for defs in gone_by_mod.values():
        for k, v in defs.items():
            gone_def.setdefault(k, set()).update(v)
    for m in keep:
        for k, v in defined_ids(m).items():
            keep_def.setdefault(k, set()).update(v)
    out = []
    for m, rs in refs:
        for r in rs:
            if r.id in gone_def.get(r.kind, ()) and r.id not in keep_def.get(r.kind, ()):
                definers = tuple(sorted(x.name for x in gone if r.id in gone_by_mod[x.id].get(r.kind, ())))
                out.append(Finding(m.id, m.name, r.slot, r.outfit, r.kind, r.id, definers))
    out.sort(key=lambda f: (f.mod_name.lower(), f.slot, f.kind, f.id))
    return out


def _outfit_label(slot, outfit):
    return f"outfit '{outfit}' (slot {slot})" if outfit else f"outfit slot {slot}"


def describe_findings(findings, limit=20):
    """One readable line per outfit: its ids and the deleted mod(s) that defined them."""
    groups, order = {}, []
    for f in findings:
        key = (f.mod_name, f.slot, f.outfit)
        if key not in groups:
            groups[key] = {"ids": {}, "by": []}
            order.append(key)
        groups[key]["ids"].setdefault(f.kind, set()).add(f.id)
        for n in f.defined_by:
            if n not in groups[key]["by"]:
                groups[key]["by"].append(n)
    lines = []
    for mod_name, slot, outfit in order[:limit]:
        g = groups[(mod_name, slot, outfit)]
        parts = []
        for kind in ("evility", "skill", "overload", "voice"):
            ids = sorted(g["ids"].get(kind, ()))
            if ids:
                one, many = KIND_LABEL[kind]
                parts.append(f"{one if len(ids) == 1 else many} {', '.join(str(i) for i in ids)}")
        by = ", ".join(f"'{n}'" for n in g["by"]) if g["by"] else "the deleted mod"
        lines.append(f"  • {mod_name} — {_outfit_label(slot, outfit)}: {'; '.join(parts)} (only defined by {by})")
    if len(order) > limit:
        lines.append(f"  … and {len(order) - limit} more outfit(s)")
    return "\n".join(lines)


def set_own_fields(mod, slot, groups):
    """Record outfit `slot`'s own values ({group: {field: value}}; empty/None: it follows its character again).
    -> the groups kept"""
    data = dict(_data(mod))
    slot = int(slot)
    if slot not in {int(p[1]) for p in data.get("pairs", [])}:
        raise ValueError(f"{slot} is not an outfit of this mod")
    own = {str(k): v for k, v in (data.get("own_fields") or {}).items() if int(k) != slot}
    g = _clean_groups(groups)
    if g:
        own[str(slot)] = g
    if own:
        data["own_fields"] = own
    else:
        data.pop("own_fields", None)
    mod.save_patch("outfits", "outfits.json", data)
    return g


PORTRAIT_DONOR = "donor (source has no cut-in)"
# DRPGCUTIN2: "illustration" = made from the look's own illustration (d5lib/drpgcutin.py), no source cut-in file


def set_portrait(mod, slot, mode, log=None):
    """Record a declared look's portrait provenance in the pack (`outfits.json` `portraits`)."""
    data = dict(_data(mod))
    p = {str(k): v for k, v in (data.get("portraits") or {}).items()}
    p[str(int(slot))] = str(mode)
    data["portraits"] = p
    mod.save_patch("outfits", "outfits.json", data)
    if log:
        log(f"  outfit {slot}: portrait {mode if mode in ('own', 'illustration') else PORTRAIT_DONOR}")
    return mode


def outfit_name(mod, slot):
    return load_names(mod).get(int(slot)) or "Outfit"


def save(mod, pairs, own_sprites=None, names=None, colours=None, bodies=None):
    if own_sprites is None:
        own_sprites = load_own(mod)
    if names is None:
        names = load_names(mod)
    if colours is None:
        colours = load_colours(mod)
    if bodies is None:
        bodies = load_bodies(mod)
    portraits = load_portraits(mod)
    data: dict = {"pairs": [list(map(int, p)) for p in pairs]}
    slots = {int(p[1]) for p in pairs}
    colours = {str(k): int(v) for k, v in colours.items() if int(k) in slots}
    if colours:
        data["colours"] = colours
    bodies = {str(k): int(v) for k, v in bodies.items() if int(k) in slots}
    if bodies:
        data["bodies"] = bodies
    names = {str(k): v for k, v in names.items() if int(k) in slots and v}
    if names:
        data["names"] = names
    portraits = {str(k): v for k, v in portraits.items() if int(k) in slots}
    if portraits:
        data["portraits"] = portraits
    icons = {str(k): list(v) for k, v in (_data(mod).get("icons") or {}).items() if int(k) in slots}
    if icons:
        data["icons"] = icons
    own_voice = sorted({int(x) for x in load_own_voice(mod)} & slots)
    if own_voice:
        data["own_voice"] = own_voice
    own_fields = {str(k): v for k, v in load_own_fields(mod).items() if k in slots}
    if own_fields:
        data["own_fields"] = own_fields
    if own_sprites:
        data["own_sprites"] = sorted({int(x) for x in own_sprites})
    hide = _data(mod).get("hide")
    if hide:
        data["hide"] = hide
    # own sprites alone (a new character before its outfits) keep the file: the exe's layer hook reads them
    mod.save_patch("outfits", "outfits.json", data if pairs or own_sprites or hide else None)
    # outfit content needs the Outfit System mod (a lone own sprite -- a new character's -- doesn't: _finalize
    # patches those without it)
    req = list(mod.meta.get("requires") or [])
    if pairs and not is_system_mod(mod) and SYSTEM_MOD_ID not in req:
        mod.meta["requires"] = req + [SYSTEM_MOD_ID]
        mod.save_meta()


def set_name(mod, slot, name):
    names = load_names(mod)
    names[int(slot)] = name.strip()
    save(mod, load(mod), names=names)


def face_path(mod, slot):
    return os.path.join(mod.patches_dir, "outfits", f"face_{int(slot)}.png")


def parts_path(mod, sprite):
    """Part info of an outfit sprite's colours (colorvariants.repartition), kept so the presets can be
    re-derived later -- also after recolouring parts in Sprites & Colors."""
    return os.path.join(mod.patches_dir, "outfits", f"parts_{int(sprite)}.json")


def _save_parts(mod, sprite, info):
    os.makedirs(os.path.dirname(parts_path(mod, sprite)), exist_ok=True)
    with open(parts_path(mod, sprite), "w", encoding="utf-8") as f:
        json.dump(info, f)


def _load_parts(mod, sprite):
    try:
        with open(parts_path(mod, sprite), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def set_face(mod, slot, image, mirror=False):
    """Store the outfit's face picture (any size; shown 204x204 in the status panel).  mirror: flip it
    horizontally (the game's faces look to the left)."""
    from PIL import Image
    img = Image.open(image) if isinstance(image, str) else image
    img = img.convert("RGBA")
    if mirror:
        img = img.transpose(Image.FLIP_LEFT_RIGHT)
    p = face_path(mod, slot)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    img.save(p)


# ------------------------------------------------------------------------------------------ build
def _ensure_strings(ctx, names):
    """names: {string id: text} for the outfit names (all languages use the same text)."""
    t = database.load_table("StringListDataBase.dat", ctx.get(STRINGS))
    rows = {r["id"]: r for r in t.rows}
    fixed = [(LABEL_ID, LABELS), (HELP_ID, HELPS), (DEFAULT_ID, DEFAULTS), (MORE_ID, MORES)]
    fixed += [(sid, {L: text for L in LANGS}) for sid, text in sorted(names.items())]
    for sid, texts in fixed:
        row = rows.get(sid)
        if row is None:
            row = t.new_row()
            row.set("id", sid)
            t.rows.append(row)
            rows[sid] = row
        for L in LANGS:
            if f"name_{L}" in row:
                row.set(f"name_{L}", texts[L])
    t.rows.sort(key=lambda r: r["id"])
    ctx.put(STRINGS, t.to_bytes())


def _groups(pairs, names, rows=None, hidden=(), declared=()):
    """-> ([(group, class id, label id)] menu records, {string id: text}, bases, {base: [slots]}, {slot: outfit
    key}).  A generic pair [F, T] gives one group per rank: F+k with T+k (outfit key T: name, face).
    declared: outfit keys that are single declared looks (d5lib.outfits.load_colours): they never expand into
    ranks, whatever their class id.
    hidden: outfit keys taken out of the list (records with label 0: still members of the group, like legacy ids,
    so a unit wearing one keeps its character's identity and can switch back)."""
    bases, members, aliases, key_of = [], {}, [], {}
    for a, b in pairs:
        a, b = int(a), int(b)
        if a >= 1000 and b < 1000:      # legacy row that only leads back to a character
            aliases.append((a, b))
            continue
        ks = generic_tiers(rows, a) if (a >= 1000 and rows is not None and b not in declared) else [0]
        for k in ks:
            base, slot = a + k, b + k
            key_of[slot] = b
            if base not in members:
                bases.append(base)
                members[base] = []
            if slot not in members[base]:
                members[base].append(slot)
    strings, records, name_ids = {}, [], {}
    for g, base in enumerate(bases):
        records.append((g, base, DEFAULT_ID))
        k = 0
        for slot in members[base]:
            if key_of.get(slot, slot) in hidden:
                records.append((g, slot, 0))
                continue
            k += 1
            text = names.get(key_of.get(slot, slot)) or f"Outfit {k}"
            if text not in name_ids:
                name_ids[text] = NAME_BASE + len(name_ids)
                strings[name_ids[text]] = text
            records.append((g, slot, name_ids[text]))
    for a, b in aliases:
        g = next((g for g, c, _ in records if c == b), None)
        if g is not None:
            records.append((g, a, 0))
    return records, strings, bases, members, key_of


def own_colour(slot):
    """True when the outfit slot gets its own colour id (= the slot: own faces, banner, portrait and list icon --
    slots without a game cell for the list icon get a new one, see _add_icons)."""
    return OWN_COLOUR_IDS


def small_face_ids(colour):
    """(48px, 64px) texturedatabase ids of a colour id's small face (verified: 470, 550)."""
    colour = int(colour)
    if colour in SMALL_FACE_IDS:
        return SMALL_FACE_IDS[colour]
    if 10 <= colour < 500 and colour % 10 == 0:
        return 10835 + colour // 10, 11652 + colour // 10
    if 500 <= colour < 870 and colour % 10 == 0:
        return 10886 + (colour - 500) // 10, 11703 + (colour - 500) // 10
    return None


def _small_face_cell(ctx, tid):
    """(vpath, raw txf, rect) of a small face cell."""
    from . import txf
    tdb = database.load_table("texturedatabase.dat", ctx.get("Database/Database_0.dat/texturedatabase.dat"))
    rects = {r["id"]: (r["x_EN"], r["y_EN"], r["w_EN"], r["h_EN"]) for r in tdb.rows}
    name = next((n for lo, hi, n in SMALL_FACE_FILES if lo <= tid < hi), None)
    if not name or tid not in rects:
        return None
    vp = f"{TEXTURES}/{name}"
    return vp, ctx.get(vp), rects[tid]


def _copy_small_faces(ctx, src_ids, dst_ids):
    """Copy the base character's small faces into the outfit's cells (outfit without a face picture)."""
    from . import txf
    for s_id, d_id in zip(src_ids, dst_ids):
        src, dst = _small_face_cell(ctx, s_id), _small_face_cell(ctx, d_id)
        if not src or not dst:
            continue
        sx, sy, sw, sh = src[2]
        face = txf.to_image(src[1]).crop((sx, sy, sx + sw, sy + sh))
        vp, raw, (x, y, w, h) = dst
        atlas = txf.to_image(raw)
        from PIL import Image
        atlas.paste(Image.new("RGBA", (w, h), (0, 0, 0, 0)), (x, y))
        atlas.paste(face.resize((w, h), Image.LANCZOS), (x, y))
        ctx.put(vp, txf.from_image(atlas, raw))


def _paint_small_faces(ctx, tex_ids, img):
    """Draw the face picture into the small face atlas cells (texturedatabase ids)."""
    from PIL import Image
    from . import txf
    tdb = database.load_table("texturedatabase.dat", ctx.get("Database/Database_0.dat/texturedatabase.dat"))
    rects = {r["id"]: (r["x_EN"], r["y_EN"], r["w_EN"], r["h_EN"]) for r in tdb.rows}
    for tid in tex_ids:
        name = next((n for lo, hi, n in SMALL_FACE_FILES if lo <= tid < hi), None)
        if not name or tid not in rects:
            continue
        vp = f"{TEXTURES}/{name}"
        raw = ctx.get(vp)
        atlas = txf.to_image(raw)
        x, y, w, h = rects[tid]
        atlas.paste(Image.new("RGBA", (w, h), (0, 0, 0, 0)), (x, y))
        atlas.paste(img.resize((w, h), Image.LANCZOS), (x, y))
        ctx.put(vp, txf.from_image(atlas, raw))


def _sync_outfit_copies(ctx, mod):
    """Colour edits are made on the outfit sprite N (Sprites & Colors); its copy N+1 and the small
    standing pictures (N+2, slot+2) follow automatically."""
    from . import ownanim
    own = {int(x) for x in load_own(mod)}
    try:
        rows = {r["id"]: r for r in database.load_table("char.dat", ctx.get(CHAR)).rows}
    except Exception:
        return
    for a, slot in load(mod):
        if int(a) >= 1000 or slot not in rows:
            continue
        N = rows[slot]["sprite_id"]
        vp = f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs"
        if not mod.has_file(vp):
            continue
        raw = ctx.get(vp)
        main = None
        if N in own and N + 1 in own:
            ctx.put(f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs", ownanim.bytes_with_id(raw, N, N + 1))
        for icon_id in (N + 2, int(slot) + 2):
            ivp = f"Anime/ANM_HI_JP.dat/anm{icon_id:05d}.lzs"
            if mod.has_file(ivp):
                icon = anm.load(ctx.get(ivp))
                if icon.palettes and all(t.indexed for t in icon.textures):
                    main = main or anm.load(raw)
                    ctx.put(ivp, _sync_palettes(icon, main).to_bytes())


SYSTEM_FILE = "system.json"      # patches/outfits/system.json marks the Outfit System mod
SYSTEM_MOD_ID = "Outfit_System"


def is_system_mod(mod):
    return bool(mod.load_patch("outfits", SYSTEM_FILE))


def _handler(ctx, mod, patch_dir):
    if is_system_mod(mod):
        ctx._outfit_system = mod.name
    pairs = getattr(ctx, "_outfit_pairs", [])
    for p in load(mod):
        if tuple(p) not in {tuple(x) for x in pairs}:
            pairs.append(list(p))
    ctx._outfit_pairs = pairs
    hidden = getattr(ctx, "_outfit_hidden", set())
    hidden.update(int(x) for x in _data(mod).get("hide", []))
    ctx._outfit_hidden = hidden
    own_voice = getattr(ctx, "_outfit_own_voice", set())
    own_voice.update(load_own_voice(mod))
    ctx._outfit_own_voice = own_voice
    own_fields = getattr(ctx, "_outfit_own_fields", {})
    own_fields.update(load_own_fields(mod))
    ctx._outfit_own_fields = own_fields
    own = getattr(ctx, "_outfit_own", set())
    own.update(int(x) for x in load_own(mod))
    ctx._outfit_own = own
    names = getattr(ctx, "_outfit_names", {})
    names.update(load_names(mod))
    ctx._outfit_names = names
    colours = getattr(ctx, "_outfit_colours", {})
    colours.update(load_colours(mod))
    ctx._outfit_colours = colours
    colour_mods = getattr(ctx, "_outfit_colour_mods", {})
    colour_mods.update({int(v): mod for v in load_colours(mod).values()})   # keyed on the look's colour (its art N)
    ctx._outfit_colour_mods = colour_mods
    bodies = getattr(ctx, "_outfit_bodies", {})
    bodies.update(load_bodies(mod))
    ctx._outfit_bodies = bodies
    faces = getattr(ctx, "_outfit_faces", {})
    for a, b in load(mod):
        if os.path.exists(face_path(mod, b)):
            faces[int(b)] = face_path(mod, b)
    ctx._outfit_faces = faces
    from . import eventpose
    events = getattr(ctx, "_outfit_events", set())
    events.update((slot, e, n) for slot, v in eventpose.load(mod).items() for e, n in v.items())
    ctx._outfit_events = events
    if _data(mod).get("own_fields") or _data(mod).get("own_voice"):
        refmods = getattr(ctx, "_outfit_ref_mods", [])
        if mod not in refmods:
            refmods.append(mod)
        ctx._outfit_ref_mods = refmods
    if load(mod):
        _sync_outfit_copies(ctx, mod)


SKILL = "Database/Database_0.dat/Skill.dat"
OVERLOAD = "Database/Database_0.dat/OverlordSkill.dat"
_KIND_NAME = {"evility": "evility", "skill": "skill", "overload": "Overload", "voice": "voice"}


def _final_table_ids(ctx, vpath, table):
    try:
        return {int(r["id"]) for r in database.load_table(table, ctx.get(vpath)).rows}
    except Exception:
        return None


def _final_voice_ids(ctx):
    from . import voices as voicelib
    try:
        lines = voicelib.read_table(ctx.get(voicelib.TABLES["EN"]))
    except Exception:
        return None
    return {voicelib.split_set(l.group)[1] for l in lines}


def missing_own_refs(mods, known):
    """[(mod, Ref)] for every own_fields/own_voice id `mods` use that `known` (kind -> final ids, None = unread)
    lacks."""
    out = []
    for mod in mods:
        for r in outfit_references(mod):
            ids = known.get(r.kind)
            if ids is not None and r.id not in ids:
                out.append((mod, r))
    return out


def _warn_missing_own_refs(ctx):
    """OUTFITSRCDEL2: name every outfit and the id it uses that no enabled mod or the game defines any more (the
    mod that defined it was deleted or switched off) instead of installing the dangling id silently."""
    mods = list(dict.fromkeys(getattr(ctx, "_outfit_ref_mods", ())))
    if not mods:
        return []
    known = {"evility": _final_table_ids(ctx, SKILL, "Skill.dat"),
             "skill": _final_table_ids(ctx, MAGIC, "magic.dat"),
             "overload": _final_table_ids(ctx, OVERLOAD, "OverlordSkill.dat"),
             "voice": _final_voice_ids(ctx)}
    missing = missing_own_refs(mods, known)
    for mod, r in missing:
        ctx.log(f"  warning: {_outfit_label(r.slot, r.outfit)} of mod '{mod.name}' uses "
                f"{_KIND_NAME[r.kind]} {r.id}, which no enabled mod or the game defines (the mod that defined "
                "it was deleted or is switched off)")
    if missing:
        ctx.outfit_missing_refs = list(missing)
    return missing


def _finalize(ctx):
    """After every mod: the menu strings, colour ids, faces and the exe code for all collected outfits, and the
    own colour ids, faces and list icons of new unique characters (d5lib.newchars)."""
    from . import facepatch, newchars
    _warn_missing_own_refs(ctx)
    pairs = getattr(ctx, "_outfit_pairs", [])
    outfit_ids = {int(b) for _, b in pairs}
    hidden = getattr(ctx, "_outfit_hidden", set()) & outfit_ids
    if hidden:                                 # still outfits of their group (faces, identity), just not listed
        ctx.log(f"  outfits hidden from the Outfit list: {', '.join(map(str, sorted(hidden)))}")
    if pairs and not getattr(ctx, "_outfit_system", None):
        ctx.log("  warning: outfits found, but the 'Outfit System' mod is not enabled: no Outfit menu in game")
        pairs = []
    if not pairs and CHAR.lower() not in ctx.outputs:
        return
    t = database.load_table("char.dat", ctx.get(CHAR))
    rows = {r["id"]: r for r in t.rows}
    vanilla_chars = database.load_table("char.dat", ctx.fs.read(CHAR))
    synced = _follow_base(rows, pairs, getattr(ctx, "_outfit_own_voice", ()),
                          getattr(ctx, "_outfit_own_fields", {}))
    if synced:
        ctx.log(f"  outfits: {synced} outfit row(s) follow their character's changes (stats, skills, evilities ...)")
    registry = getattr(ctx, "_char_uniques", {})
    chars = newchars.find(t, database.load_table("char.dat", ctx.fs.read(CHAR)), outfit_ids, registry) \
        if OWN_COLOUR_IDS else {}
    classes = getattr(ctx, "_class_specs", {})
    declared_owner = {int(b): int(a) for a, b in pairs
                      if int(b) in {int(k) for k in getattr(ctx, "_outfit_colours", {})}}
    if not pairs and not chars and not classes:
        filled = [n for n in _portraits_for_sprites(ctx, t, vanilla_chars, declared_owner) if n >= 10000]
        if filled:                  # sprites numbered 10000+ (and their portraits 20000+) at the game's sizes
            from . import scalepatch
            ctx.put(EXE_FILE, scalepatch.patch(ctx.get(EXE_FILE), {m for n in filled for m in (n, n + 1)},
                                               log=ctx.log))
        return
    class_sprites = {n for fam, spec in classes.items()
                     for n in (int(spec.get('sprite_family', fam)), int(spec.get('sprite_family', fam)) + 1)}
    exe, face_list, banners, icon_owners, changed = None, [], [], [], False
    gfx = registry_gfx(chars, rows)
    if pairs:
        ctx._outfit_own = set(getattr(ctx, "_outfit_own", set())) | class_sprites
        exe, face_list, banners, icon_owners, changed = _finalize_outfits(ctx, pairs, t, rows, gfx)
    if chars:
        changed |= _finalize_characters(ctx, chars, rows, face_list, banners, icon_owners)
    if classes:
        _finalize_classes(ctx, classes, face_list, icon_owners)
    filled = [n for n in _portraits_for_sprites(ctx, t, vanilla_chars, declared_owner) if n >= 10000]
    if changed or synced:
        ctx.put(CHAR, t.to_bytes())
    if exe is None:
        exe = ctx.get(EXE_FILE)
        lone = set(getattr(ctx, "_outfit_own", set())) | class_sprites     # new characters' own animation sets too
        if lone:
            exe = exepatch.build_layer_patch(exe, lone)
        if gfx:
            exe = exepatch.build_gfx_patch(exe, gfx)
    if gfx:
        ctx.log(f"  new characters: own graphics id for {', '.join(f'{c} ({a - 10000})' for c, a in gfx)}")
    if icon_owners:
        exe = _install_icons(ctx, exe, icon_owners)
        # K5: the assigned pairs are a claim the pack must carry, so a share can move them (see _declare_icon_cells)
        _declare_icon_cells(ctx, {int(v) for v in getattr(ctx, "_outfit_colours", {}).values()})
    if pairs:
        # the game recognises its characters by class id: a unit in an outfit must still count as its character
        from . import identitypatch
        records, _, bases, _, _ = _groups(pairs, {}, rows)
        exe = identitypatch.patch(exe, identitypatch.class_map(records, bases), log=ctx.log)
        # OUTFITSKILL1: an outfit's own skills are usable only while it is worn (nothing is built without them)
        own_fields = {int(k): v for k, v in getattr(ctx, "_outfit_own_fields", {}).items()}
        # (the table is made here, where the final rows are; d5lib.skillgate's own finalizer patches the exe after
        # the evility extension, which redirects the same can_use_skill call and checks it is the game's own)
        if any("skills" in (g or {}) for g in own_fields.values()):
            from . import skillgate
            magic = {int(r["id"]): r for r in database.load_table("magic.dat", ctx.get(MAGIC)).rows}
            ctx._skill_gate = skillgate.hidden_pairs(records, bases, rows, own_fields, magic)
    # own animation blocks numbered 10000+ would be drawn at the portraits' 0.67 size
    from . import scalepatch
    own_all = set(getattr(ctx, "_outfit_own", set())) | class_sprites | {m for n in filled for m in (n, n + 1)}
    exe = scalepatch.patch(exe, own_all, log=ctx.log)
    # humanoid own sprites numbered above 2000 must not count as monsters (monster families keep their companion file)
    # a spec may borrow another family's sprites (`sprite_family`) and may say outright what it is (`kind`)
    monsters = {n for fam, spec in classes.items()
                if spec.get('kind', 'monster' if 2000 <= int(spec.get('template', 0)) < 3000 else 'humanoid') == 'monster'
                for n in (int(spec.get('sprite_family', fam)), int(spec.get('sprite_family', fam)) + 1)}
    exe = scalepatch.humanoid_patch(exe, own_all - monsters, log=ctx.log)
    # skill scripts branch on the caster's sprite number (event poses, offsets, hit timings per character)
    exe = scalepatch.script_sprite_patch(exe, _script_sprites(ctx, pairs, rows, chars, classes, own_all),
                                         log=ctx.log)
    # ... and the event poses they spawn come in the outfit's look (d5lib.eventpose)
    if pairs:
        from . import eventpose
        slots = {int(b) for _, b in pairs}
        exe = eventpose.patch(exe, [x for x in getattr(ctx, "_outfit_events", ()) if x[0] in slots], log=ctx.log)
    # a draw packet whose texture is NULL is skipped instead of faulting (PAGECRASH1: the Recruiter D4-page crash)
    from . import anmguard
    exe = anmguard.patch(exe, log=ctx.log)
    ctx.put(EXE_FILE, exe)
    for vp in (RESIDENT if face_list or banners else ()):
        try:
            raw = ctx.fs.read_raw(vp)
        except KeyError:
            continue
        ctx.put(vp, facepatch.add_faces(raw, face_list, banners=banners,
                                        grow_now=int(os.environ.get("D5_FACE_GROW_TEST") or 0)))


LOOK_FIELDS = {"id", "sprite_id", "color_id"}


def look_own_overload(van_rows, base_id):
    """OUTFITOVL1: the Overload an imported look of `base_id` starts with, or None to follow the character.

    A character the game does not have was added by an importer from a source row built on a motion donor, so its
    Overload id is the donor's (K6: Zed's costume showed Seraphina's, 2).  The look is its own source identity in the
    source game, so it must not carry the donor's: it starts with 0 (no Overload), recorded as the outfit's own
    Overload so _follow_base keeps it (`Outfits > Own values` can give it one).  A look of a character the game has
    follows that character's Overload as before."""
    if any(int(r["id"]) == int(base_id) for r in van_rows):
        return None
    return 0


def new_character_overload(overload=None):
    """OUTFITOVL2: the Overload a new DRPG character (a row the game does not have) starts with.

    create_drpg_character builds the row on a motion donor's body fields, and overload_id is one of them, so the row
    used to carry the donor's Overload (Zed's row 102 showed Seraphina's, 2).  The same rule as look_own_overload:
    0 (none) unless the caller maps a source special to an Overload id."""
    return int(overload) if overload else 0


def _follow_base(rows, pairs, own_voice=(), own_fields=None):
    """An outfit is its character in other clothes: its char.dat row (a copy of the character's, made when the outfit
    was) follows the character's row as all the mods left it -- stats, aptitudes, skills, evilities, Overload, names
    -- so a change to the character applies whatever it wears.  Its own: the look (sprite, colour id) and, for a
    humanoid outfit of a monster-type character, the body fields it got from its humanoid template; its voice_id
    ONLY when its pack declares it in `own_voice` (a source costume with its own voice bank); and the field groups
    its pack gives values for in `own_fields` (OUTFITOWN1: own evilities, stats, weapon mastery ...; OUTFITOVL1: own
    Overload -- read from the row live in game, so nothing else is needed).
    -> rows changed"""
    own_fields = own_fields or {}
    n = 0
    for a, b in pairs:
        a, b = int(a), int(b)
        if a >= 1000 or a == b or a not in rows or b not in rows:
            continue
        A, B = rows[a], rows[b]
        keep = set(LOOK_FIELDS)
        if b in own_voice:
            keep.add("voice_id")
        if A["body_type"] != B["body_type"]:
            keep |= set(HUMANOID_FIELDS) | {k for k in A.keys() if k.startswith("mastery_")}
        own = own_fields.get(b) or {}
        values = {f: v for g in own.values() for f, v in g.items()}
        if "skills" in own:
            # OUTFITSKILL1: an own learnset is the whole learnset: slots it does not give are empty
            values = {**{f: 0 for f in OWN_GROUPS["skills"][1]}, **values}
        keep |= set(values)
        if "evilities" in own:
            keep.add("evility_count")
        if "skills" in own:
            keep.add("learn_count")
        changed = False
        for f in A.keys():
            if f not in keep and A[f] != B[f]:
                B.set(f, A[f])
                changed = True
        for f, v in values.items():
            if f in B.keys() and B[f] != v:
                B.set(f, v)
                changed = True
        if "evilities" in own:
            # the game reads evility1..evility_count: own evilities are packed to the front, the count follows
            evs = [B[f] for f in dbpatch.EVILITIES if B[f]]
            evs += [0] * (len(dbpatch.EVILITIES) - len(evs))
            for f, v in zip(dbpatch.EVILITIES, evs):
                if B[f] != v:
                    B.set(f, v)
                    changed = True
            cnt = sum(1 for v in evs if v)
            if B["evility_count"] != cnt:
                B.set("evility_count", cnt)
                changed = True
        if "skills" in own:
            # OUTFITSKILL1: the game reads learn1..learn_count: own skills are packed to the front, the count follows
            pairs_ = [(B[f"learn{k}_skill"], B[f"learn{k}_level"]) for k in range(1, 17) if B[f"learn{k}_skill"]]
            pairs_ += [(0, 0)] * (16 - len(pairs_))
            for k, (sk, lv) in enumerate(pairs_, 1):
                for f, v in ((f"learn{k}_skill", sk), (f"learn{k}_level", lv)):
                    if B[f] != v:
                        B.set(f, v)
                        changed = True
            cnt = sum(1 for sk, _ in pairs_ if sk)
            if B["learn_count"] != cnt:
                B.set("learn_count", cnt)
                changed = True
        n += changed
    return n


def _script_sprites(ctx, pairs, rows, chars, classes, own):
    """{kit sprite: the vanilla sprite the skill scripts should see (scalepatch.script_sprite_patch)}: an outfit's
    own sprite -> its character's, a new class's -> its template class's (their animations follow those).  Outfits
    wearing another vanilla sprite (an alternate form) keep theirs: the scripts know those.  New characters and
    their outfits keep their own number too: they move like their template (Laharl-chan for the Disgaea RPG ones),
    which the scripts don't single out, while the character they show (Usalia) may have branches of her own."""
    van = {r["id"]: r for r in database.load_table("char.dat", ctx.fs.read(CHAR)).rows}

    def vanilla_sprite(cid):
        r = van.get(cid) if cid not in chars else None
        return int(r["sprite_id"]) if r is not None else None

    out = {}

    def put(sprite, target):
        if target is not None and int(sprite) in own and int(sprite) != target:
            out.setdefault(int(sprite), target)

    if pairs:
        _, _, bases, members, _ = _groups(pairs, {}, rows)
        for b in bases:
            target = vanilla_sprite(b)
            for slot in members[b]:
                if slot in rows:
                    put(rows[slot]["sprite_id"], target)
    # K4: a look whose body kind is its own (a monster costume of a humanoid character) is not an "own sprite", so
    # `put` skips it -- but it is still a kit sprite above 10000 whose scripts must see the donor body they were
    # built on (the monster's normal attack and every v62199 branch), not a number no vanilla branch knows.
    bodies = {int(k): int(v) for k, v in getattr(ctx, "_outfit_bodies", {}).items()}
    for slot, donor in bodies.items():
        sprite = int(rows[slot]["sprite_id"]) if slot in rows else None
        if sprite is not None and sprite != donor:
            out.setdefault(sprite, donor)
    for fam, spec in classes.items():
        put(int(spec.get('sprite_family', fam)), vanilla_sprite(int(spec.get("template", 0))))
    return out


def _finalize_outfits(ctx, pairs, t, rows, gfx=()):
    """-> (exe, face list, banners, list icon owners, char.dat changed)"""
    own = getattr(ctx, "_outfit_own", set())
    names = getattr(ctx, "_outfit_names", {})
    faces = getattr(ctx, "_outfit_faces", {})
    faces_by_key = dict(faces)
    colours = {int(k): int(v) for k, v in getattr(ctx, "_outfit_colours", {}).items()}
    declared = {int(b) for _, b in pairs} & set(colours)
    records, strings, bases, members, key_of = _groups(pairs, names, rows, getattr(ctx, "_outfit_hidden", ()),
                                                       declared)
    _ensure_strings(ctx, strings)
    changed = False
    for base in bases:
        for slot in members[base]:
            if slot in rows and base in rows:
                # a declared look takes the colour the mod declares (a source costume's own art number N);
                # every other outfit keys on its slot
                want = colours.get(slot, slot if own_colour(slot) else rows[base]["color_id"])
                if rows[slot]["color_id"] != want:
                    rows[slot].set("color_id", want)
                    changed = True
    # faces: the status panel / Status screen face is animation 10000 + colour id of resident block
    # 9017; an outfit with a face picture gets animation 10000 + its class id (a copy of the base
    # character's face animation showing the picture) and the exe picks it while the outfit is worn
    from PIL import Image
    face_list, face_map, banners = [], [], []
    declared_icons = {}
    anims = face_anim_ids(ctx.fs)
    faces = {slot: faces[key_of.get(slot, slot)] for b_ in bases for slot in members[b_]
             if key_of.get(slot, slot) in faces}
    for base in bases:
        tmpl = rows[base]["color_id"] if base in rows else base
        for slot in members[base]:
            if int(slot) in colours:
                # declared look: ONE colour-keyed look at the declared colour N (never a generic rank, whatever
                # its class id); this is the row's own art, shared with its sprite
                key = colours[int(slot)]
                img = Image.open(faces[slot]).convert("RGBA") if slot in faces else None
                banners.append((key, tmpl))
                face_list.append((10000 + key, 10000 + tmpl, img))   # status panel / Status screen
                face_list.append((key, tmpl, img))                   # framed face (battle)
                face_map.append((slot, 10000 + key))
                # K3: this entry is for the face redirect only.  exepatch.build_outfit_patch keeps a declared look
                # out of the graphics-id table (the natives derive the graphics id from the row's colour/sprite,
                # never from the class id), so the costume keeps graphics id = N and the list icon keyed on N.
                if img is not None:
                    # K2: the small list icon is ASSIGNED, never derived from the colour (the native
                    # `10835 + colour/10` is meaningless at N >= 14560).  The build allocates a dedicated
                    # texturedatabase row pair for this look's colour and paints the DRPG face into it, by the
                    # Kit's own new-icon path (_new_icons/_install_icons, the mechanism low outfit slots already
                    # use when the game has no cell); _declared_icon_cells reads the allocation back.
                    declared_icons[key] = (int(slot), img)
                continue
            if is_generic(slot):
                # generic rank: face anims of its own colour id, from the base rank's
                img = Image.open(faces[slot]).convert("RGBA") if slot in faces else None
                for new, src in ((slot, tmpl), (10000 + slot, 10000 + tmpl)):
                    if src in anims:
                        face_list.append((new, src, img))
                if img is not None:
                    face_map.append((slot, 10000 + slot))
                continue
            if own_colour(slot):
                banners.append((slot, tmpl))
                if slot not in faces:
                    face_list.append((10000 + slot, 10000 + tmpl, None))
                    face_list.append((slot, tmpl, None))
                    if small_face_ids(tmpl):
                        _copy_small_faces(ctx, small_face_ids(tmpl), SMALL_FACE_IDS[slot])
            if slot in faces:
                img = Image.open(faces[slot]).convert("RGBA")
                face_list.append((10000 + slot, 10000 + tmpl, img))   # status panel / Status screen
                face_list.append((slot, tmpl, img))                   # framed face (battle)
                face_map.append((slot, 10000 + slot))
                if slot in SMALL_FACE_IDS:
                    _paint_small_faces(ctx, SMALL_FACE_IDS[slot], img)
    # A monster body's normal attack is a script event keyed on the SPRITE (12010000 + sprite); a humanoid body has
    # none.  Key the copies on the LOOK's body kind (its char.dat row), never on the character's: a monster costume
    # worn by a humanoid character needs them too, and a humanoid costume of a monster must not get monster scripts.
    # The donor is the sprite the look was built on (its `bodies` declaration -- for a mixed look the character's own
    # sprite has no monster scripts), else the character's sprite as before.
    bodies = {int(k): int(v) for k, v in getattr(ctx, "_outfit_bodies", {}).items()}
    monster_pairs = _monster_attack_pairs(rows, bases, members, bodies)
    if monster_pairs:
        _monster_scripts(ctx, monster_pairs)
    exe = ctx.fs.read(EXE_FILE)  # vanilla exe (installer backup when already patched)
    from . import exemap
    exemap.reset_ledger()        # every earlier exe patch is dropped with the exe it was made on
    looks = _looks(records, rows)
    # generic families: the extra colours (ids T+6 .. T+9) get faces like the ranks
    for a, b in pairs:
        a, b = int(a), int(b)
        if a >= 1000 and b >= 1000:
            img = Image.open(faces_by_key[b]).convert("RGBA") if b in faces_by_key else None
            for j in range(GENERIC_COLOURS):
                if b + j in rows:
                    continue
                for new, src in ((b + j, a + j), (10000 + b + j, 10000 + a + j)):
                    if src in anims:
                        face_list.append((new, src, img))
    # OUTFITOWN2: outfits with their own stats / evilities ... apply them to the unit when it switches
    from . import outfitapply
    own_slots = {int(b) for _, b in pairs}
    own_masks = outfitapply.masks({k: v for k, v in getattr(ctx, "_outfit_own_fields", {}).items()
                                   if int(k) in own_slots})
    if own_masks:
        ctx.log(f"  outfits: {len(own_masks)} outfit(s) change the unit's own values when it switches to or from "
                f"them ({', '.join(map(str, sorted(own_masks)))})")
    exe = exepatch.build_outfit_patch(exe, records, LABEL_ID, HELP_ID, sorted(own), face_map, looks=looks,
                                      more_label=MORE_ID, gfx_ids=gfx, own_masks=own_masks)
    owners = _outfit_icon_owners(ctx, pairs, rows, faces_by_key) if OWN_COLOUR_IDS else []
    # K2: one assigned list icon per declared costume look (its DRPG face), allocated by the same new-icon path
    owners += [(key, [key], img) for key, (_slot, img) in sorted(declared_icons.items())]
    if declared_icons:
        ctx.log(f"  outfits: {len(declared_icons)} declared costume icon(s) assigned a list-icon cell of their own")
    if any(n > 3 for _, n in looks.values()):
        ctx.needs_runtime = True        # more looks than colour sets: the runtime keeps each look's colours
    ctx.log(f"  outfits: {sum(len(m) for m in members.values())} outfit(s) for {len(bases)} character(s), "
            f"{len(faces)} face picture(s), {len(own)} own-animation sprite(s)")
    return exe, face_list, banners, owners, changed


def _declare_icon_cells(ctx, declared_icons):
    """K5: write each declared look's assigned list-icon pair into the pack that declared it
    (`outfits.json` "icons": {class id: [48 px row, 64 px row]}).  The pair is allocated at build time from this
    machine's texturedatabase, so a shared pack must carry it as a claim for `modshare` to move it on import --
    otherwise two packs imported together point at the same rows."""
    cells = getattr(ctx, "_icon_cells", {})
    mods_of = getattr(ctx, "_outfit_colour_mods", {})
    by_mod = {}
    for key in declared_icons:
        pair = cells.get(int(key))
        mod = mods_of.get(int(key))
        if not pair or mod is None:
            continue
        by_mod.setdefault(id(mod), (mod, {}))[1][str(int(key))] = [int(pair[0]), int(pair[1])]
    for mod, decl in by_mod.values():
        data = dict(_data(mod))
        data["icons"] = dict(data.get("icons") or {}, **decl)
        mod.save_patch("outfits", "outfits.json", data)
        ctx.log(f"  outfits: {len(decl)} list-icon claim(s) recorded in '{mod.name}'")


def _anm_data(ctx, n):
    """anm n as the build has it (a mod's file, else the game's), or None"""
    vp = f"Anime/ANM_HI_JP.dat/anm{n:05d}.lzs"
    if vp.lower() in ctx.outputs:
        return ctx.outputs[vp.lower()][1]
    try:
        return ctx.fs.read(sprites.sprite_vpath(ctx.fs, n, "EN"))
    except Exception:
        return None


def _copy_anm(ctx, src, dst):
    """anm `src` (as the build has it) written as anm `dst` (its block renumbered) -> done"""
    data = _anm_data(ctx, src)
    if data is None:
        return False
    a = anm.load(data)
    hit = [b for b in a.blocks if b.id == src] or a.blocks[:1]     # (a portrait file has one block)
    for b in hit:
        b.id = dst
    ctx.put(f"Anime/ANM_HI_JP.dat/anm{dst:05d}.lzs", a.to_bytes())
    return True


def _portraits_for_sprites(ctx, t, vanilla, owners=None):
    """Every unique character a mod adds or changes needs anm (sprite number + 10000): the Status screen and the
    skill cut-ins draw it, and the Status screen crashes when it is missing (a look picked from a sprite that has no
    portrait).  A missing one is copied from the character's colour portrait (anm 10000 + colour id), else from its
    vanilla row's.  owners: {declared look: its base character} -- a declared costume's class id is high and has no
    char.dat row of its own in the vanilla table, but its sprite is a real high N and needs the same portrait.
    -> the sprite numbers given a portrait"""
    van = {r["id"]: r for r in vanilla.rows}
    declared = {int(k) for k in (owners or {})}
    owners = {int(k): int(v) for k, v in (owners or {}).items()}
    done = []
    for r in t.rows:
        cid, s = r["id"], r["sprite_id"]
        if (cid >= 1000 and cid not in declared) or s <= 0 or s + 10000 > 32767:
            continue
        v = van.get(cid) or van.get(owners.get(cid))
        if v is not None and v["sprite_id"] == s:
            continue
        if _anm_data(ctx, s + 10000) is not None:
            continue
        # a declared look's own colour portrait is its sprite's (colour == sprite); take its base's colour portrait
        picks = [r["color_id"] + 10000]
        if owners.get(cid):
            picks.insert(0, (van[owners[cid]]["color_id"] if owners[cid] in van else r["color_id"]) + 10000)
        picks += [10000 + cid, (v["sprite_id"] + 10000) if v is not None else None, 10010]
        for src in picks:
            if src and src != s + 10000 and _copy_anm(ctx, src, s + 10000):
                ctx.log(f"  portrait: {r['name_EN']} ({cid}) uses sprite {s}, which had no portrait "
                        f"(anm{s + 10000:05d}: the Status screen would crash); copied from anm{src:05d}")
                done.append(s)
                break
    return done


def _finalize_classes(ctx, classes, face_list, owners):
    """New generic classes (d5lib.newclasses): faces of colours family .. family+9 copied from the template class's
    (with the face picture), and one list icon for them."""
    from PIL import Image
    anims = face_anim_ids(ctx.fs)
    for fam, s in sorted(classes.items()):
        fam = int(s.get('sprite_family', fam))
        tmpl = int(s["template"])
        img = Image.open(s["_face"]).convert("RGBA") if s.get("_face") else None
        own = {int(j): Image.open(p).convert("RGBA") for j, p in (s.get("_faces") or {}).items()}
        for j in range(GENERIC_COLOURS):
            for new, src in ((fam + j, tmpl + j), (10000 + fam + j, 10000 + tmpl + j)):
                if src in anims:
                    face_list.append((new, src, own.get(j, img)))    # a colour's own face, else the class's
        icon = img if img is not None else base_face_image(ctx.fs, tmpl)
        if icon is not None:
            owners.append((fam, [fam + j for j in range(GENERIC_COLOURS)], icon))


def registry_gfx(chars, rows):
    """D4-GFX1: [(class id, 10000 + colour id)] for the graphics-id hook, one per new character with a class id >= 1000
    (a registry unique) whose colour id does not end in 0.  For such a class anm_id_for_variant (0x14021F4A0) returns
    palette + colour / 10 * 10: another character's graphics id (Pringer X 643 -> Mao's 640), so his status, battle
    and cut-in faces were Mao's.  The hook returns the row's own colour instead, as the game does for a low unique.
    The entries are built before the outfit patch, which carries the same hook (_finalize)."""
    return sorted((cid, 10000 + int(rows[cid]["color_id"])) for cid in chars
                  if cid >= 1000 and int(rows[cid]["color_id"]) % 10)


def _finalize_characters(ctx, chars, rows, face_list, banners, owners):
    """New unique characters (d5lib.newchars): colour id = class id, with the template's colour-keyed graphics
    copied to it (the face picture, when the mod has one, in its faces and list icon).  -> char.dat changed"""
    from PIL import Image
    from . import ownanim
    pics = getattr(ctx, "_char_faces", {})
    anims = face_anim_ids(ctx.fs)
    changed = False
    laid = []
    for cid, tmpl in sorted(chars.items()):
        r = rows[cid]
        # Graphics are keyed by colour id: the class id itself for a legacy low unique, the leased
        # physical row for a registry unique (its class id is >= 10000 and keys nothing).
        key = cid if cid < 1000 else int(r["color_id"])
        img = Image.open(pics[key]).convert("RGBA") if key in pics else (
            Image.open(pics[cid]).convert("RGBA") if cid in pics else None)
        if img is None and cid >= 1000:
            # a registry unique without face_<physical>.png would silently get the template's face, i.e. another
            # character's picture, at every colour-keyed lookup (U1, playtest 2026-10-29): say so at install time
            ctx.log(f"  warning: unique {cid} has no patches/characters/face_{key}.png: "
                    f"its faces and list icon show template colour {tmpl}'s picture")
        if cid < 1000 and f"anime/anm_hi_jp.dat/anm{10000 + key:05d}.lzs" in ctx.outputs:
            # a portrait of its own (Characters › Portrait…): the Status screen and the cut-ins draw anm
            # sprite + 10000, so a sprite only this character has gets the same picture there
            s = r["sprite_id"]
            if s != cid and sum(1 for x in rows.values() if x["sprite_id"] == s) == 1 and s + 10000 <= 32767:
                _copy_anm(ctx, 10000 + cid, s + 10000)
        if tmpl is not None:
            if cid < 1000:
                r.set("color_id", cid)
            changed = True
            for new, src in ((10000 + key, 10000 + tmpl), (key, tmpl)):
                if src in anims:
                    face_list.append((new, src, img))
            banners.append((key, tmpl))
            # cut-in / status portrait by colour id: the character's own portrait (sprite + 10000), else the template's
            vp = f"Anime/ANM_HI_JP.dat/anm{10000 + key:05d}.lzs"
            if _anm_data(ctx, 10000 + key) is None:
                for src in (r["sprite_id"] + 10000, 10000 + tmpl):
                    data = _anm_data(ctx, src)
                    if data is not None:
                        a = anm.load(data)
                        for b in a.blocks:
                            if b.id == src:
                                b.id = 10000 + key
                        ctx.put(vp, a.to_bytes())
                        break
        # the small standing picture by colour id (menus, the quest shop's 'has joined'), like an outfit's slot + 2:
        # its own sprite's (sprite + 2), else the template's -- without one the game showed another picture
        if _anm_data(ctx, key + 2) is None:
            for src in (r["sprite_id"] + 2, (tmpl if tmpl is not None else r["color_id"]) + 2):
                data = _anm_data(ctx, src) if src != key + 2 else None
                if data is not None:
                    a = anm.load(data)
                    for b in a.blocks:
                        if b.id == src:
                            b.id = key + 2
                    ctx.put(f"Anime/ANM_HI_JP.dat/anm{key + 2:05d}.lzs", a.to_bytes())
                    break
        # the Quest Shop's 'has joined' banner draws sprite + 1 with the shared humanoid motion: the stand picture
        # where that motion looks (ownanim.banner_layout; the mod's own files are only re-packed in the game's copy)
        for n in (r["sprite_id"], r["sprite_id"] + 1):
            vp = f"Anime/ANM_HI_JP.dat/anm{n:05d}.lzs"
            if vp.lower() in ctx.outputs:
                sa = anm.load(ctx.outputs[vp.lower()][1])
                if ownanim.banner_layout(sa):
                    ctx.put(vp, sa.to_bytes())
                    laid.append(n)
        icon = img if img is not None else (_small_face_image(ctx, tmpl) if tmpl is not None else None)
        if icon is not None:
            owners.append((key, [key], icon))
    ctx.log(f"  new characters: own colour ids for {', '.join(map(str, sorted(chars)))} "
            f"({sum(1 for c in chars if c in pics or (c >= 1000 and int(rows[c]['color_id']) in pics))} "
            f"face picture(s))"
            + (f"; 'has joined' picture laid out in anm {', '.join(map(str, laid))}" if laid else ""))
    return changed


# characters whose alternate forms already use the unit's colour set 1 (the game's own list): their outfits
# share one set of custom colours
FORM_CLASSES = {20, 80, 500, 780, 790, 800, 810}


def _looks(records, rows):
    """{class: (look index, looks in the group)}: the menu order of the visible members; a hidden legacy id is
    the visible look with the same sprite (else the first).  Groups touching FORM_CLASSES get 0 looks."""
    groups = {}
    for g, c, lab in records:
        groups.setdefault(g, []).append((int(c), int(lab)))
    out = {}
    for g, mem in groups.items():
        visible = [c for c, lab in mem if lab]
        n = len(visible)
        if any(c in FORM_CLASSES for c, _ in mem):
            n = 0
        spr = {c: rows[c]["sprite_id"] for c, _ in mem if c in rows}
        for c, lab in mem:
            if lab:
                k = visible.index(c)
            else:
                k = next((visible.index(v) for v in visible if spr.get(v) == spr.get(c)), 0)
            out[c] = (k, n)
    return out


register_patch_handler("outfits", _handler, order=40)
register_finalizer(_finalize)


# ------------------------------------------------------------------------------------------ authoring
def _char_tables(fs, mod):
    van = database.load_table("char.dat", fs.read(CHAR))
    ed = database.load_table("char.dat", fs.read(CHAR))
    patch = mod.load_patch("db", "char.dat.json")
    if patch:
        dbpatch.apply_patch(ed, patch)
    return van, ed


def char_row_anywhere(fs, mod, cid):
    """character `cid`'s row as the mods make it (every mod next to `mod`, last one wins), or None"""
    t = database.load_table("char.dat", fs.read(CHAR))
    for m in _all_mods(mod):
        patch = m.load_patch("db", "char.dat.json")
        if patch:
            dbpatch.apply_patch(t, patch)
    found = [r for r in t.rows if r["id"] == int(cid)]
    return found[-1].copy() if found else None


def _all_mods(mod):
    """Every mod next to `mod` (slots and sprite numbers must be unique across all mods)."""
    import os
    from .modsys import Mod
    root = os.path.dirname(mod.folder)
    return [Mod(os.path.join(root, d)) for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))]


def put_row(table, row):
    """a char.dat row into the table: over the row that has its id when there is one (the reserved dummy rows the
    id pool hands out are filled in place -- an appended second row with that id stays behind the dummy, and the
    game reads the dummy: its name, stats and description with the new sprites), else appended -> its index"""
    si = next((i for i, r in enumerate(table.rows) if r["id"] == row["id"]), None)
    if si is None:
        table.rows.append(row)
        return len(table.rows) - 1
    table.rows[si] = row
    return si


def used_slots(mod):
    return {b for m in _all_mods(mod) for a, b in load(m)}


def free_slot(mod, fs=None):
    """a free char.dat id below 1000 for a unique character's outfit (slots.unique_pool: ~570 ids)"""
    from . import slots
    if fs is None:
        used = used_slots(mod) | slots.used_dummy_ids(mod)
        for s in FREE_SLOTS + EXTRA_SLOTS:
            if s not in used:
                return s
        raise RuntimeError("all outfit slots are in use")
    ids = slots.free_unique_ids(fs, mod, extra_taken=used_slots(mod))
    if not ids:
        raise RuntimeError("no free character id below 1000 is left for an outfit")
    return ids[0]


def outfit_slots(mod):
    """the outfit rows of a mod (pairs whose first id is a real character; ids >= 1000 there are legacy links)"""
    return {int(b) for a, b in load(mod) if int(a) < 1000 or int(b) >= 1000}


# sprite numbers for new looks, in groups of 10 (N, N+1, N+2 and portraits 10000+N, +1): 9500 .. 22760 first (the
# portrait must stay below 32768: char.dat's sprite id is signed 16 bit), then the free groups between 3000 and 9500.
# Never 10000 .. 12999: those are the portraits of character ids 0 .. 2999 (10000 + id) -- an outfit sprite there was
# drawn as another character's portrait (Etna's Lioness Princess at 10970 = id 970's).  Below 3000: the game's class
# ranges and the class families new classes fill.
PORTRAITS_OF_IDS = range(10000, 13000)
SPRITE_NUMBERS = [n for n in range(9500, 22760, 10)
                  if not any(n + k in PORTRAITS_OF_IDS for k in (0, 1, 2, 10000, 10001))] + list(range(3000, 9500, 10))


def _free_sprite(fs, mod):
    used = sprites.used_sprite_numbers(fs)
    for f in (f for m in _all_mods(mod) for f in m.list_files()):
        n = f.split("/")[-1]
        if n.startswith("anm") and n[3:8].isdigit():
            used.add(int(n[3:8]))
    for n in SPRITE_NUMBERS:
        if not {n, n + 1, n + 2, n + 10000, n + 10001} & used:
            return n
    raise RuntimeError("no free sprite number (every free group 2400 .. 22760 is in use)")


def _clone(fs, mod, src, dst):
    """Copy anm `src` to `dst` in the mod (block ids renamed). Returns False if src doesn't exist."""
    try:
        vp = sprites.sprite_vpath(fs, src, "EN")
        a = anm.parse(fs.read(vp))
    except KeyError:
        return False
    for b in a.blocks:
        if b.id == src:
            b.id = dst
    mod.write_file(f"Anime/ANM_HI_JP.dat/anm{dst:05d}.lzs", a.to_bytes())
    return True


def _resident_icon(fs, block_id):
    """Standalone AnmFile holding resident block `block_id` (list icon) with its images (cached)."""
    import os
    path = os.path.join(sprites.CACHE_DIR, f"icon_{block_id}.pickle")
    if os.path.exists(path):
        with open(path, "rb") as f:
            return pickle.load(f)
    res = anm.parse(fs.read("Anime/ANM_HI_JP.dat/anm_resident.lzs"))
    os.makedirs(sprites.CACHE_DIR, exist_ok=True)
    found = None
    for b in res.blocks:
        if b.id % 10 != 2 or not b.texture_infos:
            continue
        tex = res.textures[b.tex_base:b.tex_base + len(b.texture_infos)]
        pal = res.palettes[b.pal_base:b.pal_base + len(b.palette_infos)]
        nb = pickle.loads(pickle.dumps(b))
        nb.tex_base = nb.pal_base = 0
        f = anm.AnmFile([nb], [pickle.loads(pickle.dumps(t)) for t in tex], [pickle.loads(pickle.dumps(p)) for p in pal])
        with open(os.path.join(sprites.CACHE_DIR, f"icon_{b.id}.pickle"), "wb") as fh:
            pickle.dump(f, fh)
        if b.id == block_id:
            found = f
    return found


def create_outfit(fs, mod, base_id, sheet_sequences=None, log=print, name=None):
    """Add an outfit to unique character `base_id`.
    sheet_sequences: {(anim name, 'front'|'back'): [PIL frames]} from a frame-dump sheet, or None to
    start from a copy of the character's own sprite (repaint it later in Sprites & Colors).
    Returns dict(slot, sprite)."""
    # an outfit row is a copy of its character (same name in lists): the outfit belongs to the character
    if base_id in outfit_slots(mod):
        base_id = base_of(mod, base_id) or base_id
    if is_generic(base_id):
        return create_generic_outfit(fs, mod, base_id, sheet_sequences, log, name)
    van, ed = _char_tables(fs, mod)
    base_row = next((r for r in ed.rows if r["id"] == base_id), None)
    if base_row is None:
        raise ValueError(f"character id {base_id} not found")
    if base_id >= 1000:
        raise ValueError("outfits are for unique characters (class id below 1000)")
    slot = free_slot(mod, fs)
    si = next((i for i, r in enumerate(ed.rows) if r["id"] == slot), None)
    base_sprite = base_row["sprite_id"]
    N = _free_sprite(fs, mod)
    twin = base_row.copy()
    twin.set("id", slot)
    twin.set("sprite_id", N)
    if si is None:
        ed.rows.append(twin)            # a new row (see EXTRA_SLOTS)
    else:
        ed.rows[si] = twin
    mod.save_patch("db", "char.dat.json", dbpatch.diff_table(van, ed))
    log(f"outfit slot {slot} (copy of {base_row['name_EN']}), sprite anm{N:05d}")

    names = load_names(mod)
    if name:
        names[slot] = name
    save(mod, load(mod) + [[base_id, slot]], names=names)
    try:
        _create_files(fs, mod, base_row, slot, N, sheet_sequences, log)
    except BaseException:
        # don't leave a half-made outfit behind
        try:
            remove_outfit(fs, mod, slot)
        except Exception:
            pass
        raise
    return {"slot": slot, "sprite": N}


def create_drpg_outfit(fs, mod, base_id, uid, name, log=print, roots=None, hybrid=None, template=None,
                       slot=None, colour=None, body=None, body_template=None, humanoid_timeline=False):
    """Outfit of unique character `base_id` from Disgaea RPG unit `uid`: the character's complete animation set
    (shared motions + its own idle and skill poses) drawn with the unit's drawings by the exact pose map
    (drpgmap.build, specials=True; the character's own poses must have been learned from its DRPG twin first:
    drpgmap.learn_unique / tools/drpg_outfits.py learn), colour presets per part from the character's presets, the
    small standing picture, and the unit's face icon (mirrored) and cut-in when the DRPG assets have them.
    slot / colour: a DECLARED look (d5lib.importers.drpg-leases.json): the row is written at the leased class id
    `slot` (a high id is fine -- it is one look, not a generic family) with `sprite_id = color_id = colour` = its
    leased high art number N.  Its files are the art group only (anm N, N+1, N+2, N+10000); no slot-keyed
    (slot+2 / slot+10000) copies and no sibling rows are written, and the colour declaration is saved in
    outfits.json so the build keys every colour-keyed resource on N instead of on the class id.
    Monster-type characters (char.dat body_type 1, e.g. Usalia) need `hybrid`: dict(template=humanoid template
    sprite drawing the unit, sources=animation table, keep=animation ids drawn as in the game) -- the outfit keeps
    the character's own animation set drawn by the humanoid unit (d5lib.hybridanim).
    body / body_template: a look that CHANGES body kind (the 8 mixed DRPG identities).  body='monster' builds the
    unit's own monster set on `body_template` (a 2000..2999 vanilla monster sprite: its motion set and companion),
    body='humanoid' patches the row humanoid on `body_template` (a humanoid sprite) and keeps the Kit's own-animation
    path.  The kind is recorded in outfits.json (`bodies`) so the finalize step copies the monster normal-attack
    events from the right donor and never lists a monster body as a humanoid sprite.  RPGCOSTUME1: body='monster'
    also for a MONSTER look of a monster-type character (not a kind change): the look then gets its own monster set
    on `body_template` (drpgmap.build with the monster timeline) instead of the hybridanim.compose path, which
    retimed its drawings to the template's motions; its bank plays the source timeline like the base look.
    template: the vanilla character sprite whose animation set the sprite gets (default: the character's own; a
    character a mod adds has its sprite only in the mod -- create_drpg_character passes its template).
    Returns dict(slot, sprite, report)."""
    from . import colorvariants, drpg, drpgmap, ownanim
    declared = slot is not None
    dslot = int(slot) if slot is not None else None
    dcolour = int(colour) if colour is not None else dslot
    if dslot is not None:
        if dslot < 1000 or dcolour < 1000 or dcolour % 10:
            raise ValueError(f"declared look {dslot}: needs a high class id and a step-10 colour id (= its art N)")
        if any(int(b) == dslot for _, b in load(mod)):
            raise ValueError(f"declared class id {dslot} is already an outfit of this mod")
    if base_id in outfit_slots(mod):
        base_id = base_of(mod, base_id) or base_id
    if is_generic(base_id) and slot is None:
        return create_drpg_class_outfit(fs, mod, base_id, uid, name, template, log=log, roots=roots)
    van, ed = _char_tables(fs, mod)
    base_row = next((r for r in ed.rows if r["id"] == base_id), None)
    if base_row is None or base_id >= 1000:
        raise ValueError(f"unique character id {base_id} not found")
    base_sprite = int(template) if template else base_row["sprite_id"]
    monster = int(base_row["body_type"]) == 1
    # a look that changes body kind: the LOOK's kind decides the row and the art set, not the character's.
    # RPGCOSTUME1: body='monster' always builds the look's own monster set (a monster costume of a monster character too).
    kind_given = body in ("monster", "humanoid")
    mixed = kind_given and (body == "monster") != monster
    own_monster = body == "monster"
    look_monster = own_monster if kind_given else monster
    if monster and not hybrid and not mixed and not own_monster:
        raise ValueError(f"{base_row['name_EN']} is a monster-type unit: a humanoid DRPG unit needs hybrid=... "
                         f"(d5lib.hybridanim)")
    if not monster and not mixed and not os.path.exists(drpgmap.own_map_path(base_sprite)):
        raise ValueError(f"{base_row['name_EN']}'s own poses are not mapped yet: run drpgmap.learn_unique "
                         f"(tools/drpg_outfits.py learn {base_id})")
    drpg.unit_sheets(uid, roots)                        # the unit's sprites must exist
    if dslot is None:
        slot = free_slot(mod, fs)
        N = _free_sprite(fs, mod)
    else:
        slot, N = dslot, int(dcolour)
    si = next((i for i, r in enumerate(ed.rows) if r["id"] == slot), None)
    twin = base_row.copy()
    twin.set("id", slot)
    twin.set("sprite_id", N)
    if declared:                    # the declared colour is the row's own art; nothing keyed on the class id
        twin.set("color_id", N)
    own_overload = look_own_overload(van.rows, base_id)
    if mixed:
        # the look's own body: the body fields (type, size, height, magichange, overload, motion group) and the
        # weapon masteries come from the vanilla sprite the look was built on, not from the character's row
        brow = next((r for r in van.rows if r["id"] == int(body_template or (2010 if look_monster else 40))), None)
        if brow is not None:
            for f in HUMANOID_FIELDS + tuple(k for k in brow.keys() if k.startswith("mastery_")):
                if f == "overload_id" and own_overload is not None:
                    continue        # OUTFITOVL1: a donor body's Overload is not the look's (see below)
                twin.set(f, brow[f])
    if own_overload is not None:
        twin.set("overload_id", own_overload)
    if monster and (hybrid or {}).get("template"):  # a humanoid drawing: the name tag / cursor height of the template
        hrow = next((r for r in van.rows if r["id"] == hybrid["template"]), None)
        if hrow is not None:
            twin.set("height2", hrow["height2"])
    if si is None:
        ed.rows.append(twin)
    else:
        ed.rows[si] = twin
    mod.save_patch("db", "char.dat.json", dbpatch.diff_table(van, ed))
    names = load_names(mod)
    names[slot] = name
    colours = load_colours(mod)
    if declared:
        colours[slot] = N
    bodies = load_bodies(mod)
    if mixed:
        bodies[slot] = int(body_template or (2010 if look_monster else 40))
    save(mod, load(mod) + [[base_id, slot]], names=names, colours=colours, bodies=bodies)
    if own_overload is not None:        # keep it through _follow_base (own group, see look_own_overload)
        set_own_fields(mod, slot, {**load_own_fields(mod).get(slot, {}),
                                   "overload": {"overload_id": own_overload}})
    log(f"outfit '{name}': slot {slot} (copy of {base_row['name_EN']}), DRPG unit {uid} -> sprite anm{N:05d}"
        + (f", declared colour {N} (one look)" if declared else "")
        + (f", {body or ('monster' if monster else 'humanoid')} body set on sprite {bodies[slot]}" if mixed else ""))
    if monster and not mixed and not own_monster:
        try:
            _create_hybrid_files(fs, mod, base_row, slot, N, uid, hybrid, log, roots, slot_files=not declared)
        except BaseException:
            try:
                remove_outfit(fs, mod, slot)
            except Exception:
                pass
            raise
        return {"slot": slot, "sprite": N, "report": _create_hybrid_files.report}
    ref_sprite = int(body_template) if body and body_template else int(base_sprite)   # the look's own body/motion set
    try:
        motion = sprites.motion_block(fs, 1, log)
        base = anm.parse(fs.read(sprites.sprite_vpath(fs, ref_sprite, "EN")))
        known = int(uid) in drpgmap.load_hands()
        out, rep = drpgmap.build(fs, uid, ref_sprite, N, log=log, roots=roots, auto_hands=not known, specials=True,
                                timeline=drpgmap.load_timeline(uid) if humanoid_timeline else None)   # DRPGHUM2
        save_source(mod, N, out)
        _save_parts(mod, N, colorvariants.repartition(out, base, fs=fs))
        mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs", out.to_bytes())
        if look_monster:
            # a monster body: N+1 is its companion (exactly the donor companion's animation ids -- a full copy hangs
            # counterattacks), and neither file is an "own sprite": monster units play their sprite's own animations
            from . import newclasses
            mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs",
                           newclasses.monster_companion(fs, out, ref_sprite, N).to_bytes())
        else:
            mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs", ownanim.with_id(out, N + 1).to_bytes())
            save(mod, load(mod), set(load_own(mod)) | {N, N + 1})
        icon = _resident_icon(fs, ref_sprite + 2)
        if icon is not None:
            icon = repaint_stand_icon(pickle.loads(pickle.dumps(icon)), base, motion, out)
            for new_id in ((N + 2,) if declared else (N + 2, slot + 2)):
                f = pickle.loads(pickle.dumps(icon))
                f.blocks[0].id = new_id
                mod.write_file(f"Anime/ANM_HI_JP.dat/anm{new_id:05d}.lzs", f.to_bytes())
        portrait = base_row["color_id"] + 10000 if not template else int(template) + 10000
        _clone(fs, mod, portrait, N + 10000)
        if not declared:            # a declared look owns only its art group: nothing keyed on the class id
            _clone(fs, mod, portrait, slot + 10000)
        ex = drpg.unit_extras(uid, roots)
        portrait_mode = "own"
        if declared:                # K2C: a look with no source cut-in keeps the base's portrait -- labelled, not silent
            from . import drpgcutin
            portrait_mode = set_portrait(mod, slot, ("illustration" if drpgcutin.is_own(ex["cutin"]) else "own")
                                         if "cutin" in ex else "donor", log)
        if "icon" in ex:
            set_face(mod, slot, ex["icon"], True)       # DRPG faces look right, the game's look left
        if "cutin" in ex:
            set_cutin(fs, mod, slot, ex["cutin"], drpg=True, portrait=(N + 10000 if declared else None))
    except BaseException:
        try:
            remove_outfit(fs, mod, slot)
        except Exception:
            pass
        raise
    return {"slot": slot, "sprite": N, "report": rep}


# a monster-type source made humanoid: the template's body, weapon masteries, (no) Magichange, overload and motion group
# (unk_0CA: Usalia's group 104 draws her companion next to her in attacks; a monster's overload plays its companion's
# animations, which the humanoid sprite doesn't have)
HUMANOID_FIELDS = ("body_type", "size_radius", "height", "height2", "magichange_type", "magichange_weapon",
                   "overload_id", "unk_0CA")


def needs_template(fs, mod, base_id):
    """True when character `base_id` is one a mod adds (its sprite is the mod's own, not one of the game's), so a
    DRPG outfit of it needs a 'Moves like' template: create_drpg_outfit(template=...)"""
    van, ed = _char_tables(fs, mod)
    row = next((r for r in ed.rows if r["id"] == int(base_id)), None)
    if row is None or int(base_id) >= 1000:
        return False
    vrow = next((r for r in van.rows if r["id"] == int(base_id)), None)
    return vrow is None or int(vrow["sprite_id"]) != int(row["sprite_id"])


def class_needs_template(fs, mod, base_id):
    """True when `base_id` is a character row at class id 1000 or more (a generic class, or a unique an importer
    leased a class id: D4 Ash 18160) that a DRPG outfit can be made for: humanoid, and not one of the game's learned
    characters.  Its outfit needs a 'Moves like' template (create_drpg_outfit(template=...)): ASHDRPG1"""
    if int(base_id) < 1000:
        return False
    _, ed = _char_tables(fs, mod)
    row = next((r for r in ed.rows if r["id"] == int(base_id)), None)
    return row is not None and int(row["body_type"]) != 1


def guess_template(fs, mod, base_id, candidates):
    """the 'Moves like' character a mod-added character was most likely made with: create_drpg_character copies the
    template's body fields (HUMANOID_FIELDS but the Overload) and weapon masteries, so the candidate (game character
    ids whose poses the kit knows) matching most of them; None when nothing matches the body type"""
    van, ed = _char_tables(fs, mod)
    row = next((r for r in ed.rows if r["id"] == int(base_id)), None)
    if row is None:
        return None
    best, score = None, -1
    for c in candidates:
        t = next((r for r in van.rows if r["id"] == int(c)), None)
        if t is None or t["body_type"] != row["body_type"]:
            continue
        keys = [f for f in HUMANOID_FIELDS if f != "overload_id"] + [k for k in t.keys() if k.startswith("mastery_")]
        s = sum(1 for k in keys if k in row and row[k] == t[k])
        if s > score:
            best, score = int(c), s
    return best


def create_drpg_character(fs, mod, source_id, template, uid, name, title=None, skills=None, desc=(), quest=None,
                          log=print, roots=None, stats_from=None, overload=None, humanoid_timeline=False, source_true=False):
    """A new recruitable unique character (an id below 1000 from slots.unique_pool) drawn from Disgaea RPG unit `uid`:
    a copy of character `source_id`'s row (stats, aptitudes, evilities ...) made a HUMANOID unit (body type, size and
    height of `template`), with the complete animation set of vanilla character sprite `template` drawn by the
    unit (drpgmap.build, specials=True; the template's own poses must be learned: drpgmap.learn_unique), its own
    face / list icon / portrait (newchars at install), the DRPG cut-in, optional description lines and a recruit
    quest (quest = dict(title, client, text); objective copied from 'Combat Lecture').
    skills: [(skill id, level)] replacing the learnset (None: keep the source's).
    stats_from: character whose base stats and aptitudes the new one gets (an NPC source is too weak to play).
    overload: Overload id of a mapped source special; None/0 = none (never the donor's, OUTFITOVL2).
    humanoid_timeline: the walk, cast and weapon attacks play the unit's own source clips (drpgmap.load_timeline, TECDRPG1:
    tools/drpg_humanoid_timeline.py writes the file of a unit that has none yet).
    source_true (TECDRPG3, with humanoid_timeline): drpgmap.build(source_true=True): the jump on the source arc, stand / hurt
    placed per look, resampled cells, the source idle clock on the source ground point.
    Returns dict(id, sprite, quest, report)."""
    from . import colorvariants, drpg, drpgmap, newchars, ownanim, slots
    van, ed = _char_tables(fs, mod)
    src = next((r for r in ed.rows if r["id"] == source_id), None)
    if src is None:                                  # a character another mod makes (Thunderlady, Future Usalia ...)
        src = char_row_anywhere(fs, mod, source_id)
    tpl = next((r for r in van.rows if r["id"] == template), None)
    if src is None:
        raise ValueError(f"the character to copy (id {source_id}) isn't in the game or any mod: pick another one "
                         f"in the list, then ✨ New character again")
    if tpl is None:
        raise ValueError(f"'Moves like' must be one of the game's characters (id {template} isn't)")
    if not os.path.exists(drpgmap.own_map_path(tpl["sprite_id"])):
        raise ValueError(f"the template's own poses are not mapped: tools/drpg_outfits.py learn {template}")
    ids = slots.free_unique_ids(fs, mod, extra_taken=used_slots(mod))
    if not ids:
        raise RuntimeError("no free character id below 1000")
    cid = ids[0]
    N = _free_sprite(fs, mod)
    r = src.copy()
    r.set("id", cid)
    r.set("sprite_id", N)
    for f in HUMANOID_FIELDS + tuple(k for k in tpl.keys() if k.startswith("mastery_")):
        r.set(f, tpl[f])
    r.set("overload_id", new_character_overload(overload))      # not the motion donor's (OUTFITOVL2)
    if stats_from is not None:
        sf = next(x for x in van.rows if x["id"] == stats_from)
        for f in (k for k in sf.keys() if k.startswith(("base_", "apt_"))):
            r.set(f, sf[f])
    for L in LANGS:
        if f"name_{L}" in r:
            r.set(f"name_{L}", name)
        if title and f"title_{L}" in r:
            r.set(f"title_{L}", title)
    if skills is not None:
        for k in range(1, 17):
            sk, lv = skills[k - 1] if k <= len(skills) else (0, 0)
            r.set(f"learn{k}_skill", sk)
            r.set(f"learn{k}_level", lv)
        r.set("learn_count", len(skills))
    desc = [d for d in (desc or ()) if d] or dbpatch.default_help(name, title)
    if any(desc):
        hv, he = _table_pair(fs, mod, "charhelp.dat")
        si = next((i for i, h in enumerate(he.rows) if h["char_id"] == src["help_id"]), None)
        hr = he.add_row(copy_from=si)
        hid = _free_help_id(fs, mod)
        hr.set("id", hid)
        hr.set("char_id", hid)
        lines = dbpatch.help_lines(desc)
        for k in range(3):
            for L in LANGS:
                if f"line{k + 1}_{L}" in hr:
                    hr.set(f"line{k + 1}_{L}", lines[k], truncate=True)
        for fl in ("flag_off1", "flag_off2", "flag_off3"):
            if fl in hr:
                hr.set(fl, 0)
        r.set("help_id", hid)
        mod.save_patch("db", "charhelp.dat.json", dbpatch.diff_table(hv, he))
    put_row(ed, r)                                   # a reserved dummy id: its row, in place
    mod.save_patch("db", "char.dat.json", dbpatch.diff_table(van, ed))
    qid = None
    if quest:
        qv, qe = _table_pair(fs, mod, "Quest.dat")
        qid, qslot = _free_quest(fs, mod)
        si = next((i for i, q in enumerate(qe.rows) if q["id"] == 1), 0)          # 'Combat Lecture'
        qr = qe.add_row(copy_from=si)
        qr.set("id", qid)
        text = dbpatch.quest_lines(quest.get("text", ""))
        for L in LANGS:
            for fld, val in (("name", quest.get("title", "A New Ally")), ("client", quest.get("client", name))):
                if f"{fld}_{L}" in qr:
                    qr.set(f"{fld}_{L}", val)
            for k in range(1, 6):
                if f"desc{k}_{L}" in qr:
                    qr.set(f"desc{k}_{L}", text[k - 1])
        qr.set("sort_order", qslot)
        qr.set("reward_type", 5)                      # recruit (questpatch creates the unit when needed)
        qr.set("reward_value", cid)
        qr.set("reward_count", 1)
        qr.set("important", 1)
        from . import questcheck
        questcheck.set_objective(qr, quest.get("cond"))
        mod.save_patch("db", "Quest.dat.json", dbpatch.diff_table(qv, qe))
    log(f"character '{name}': id {cid}, DRPG unit {uid} -> sprite anm{N:05d}" + (f", recruit quest {qid}" if qid else ""))
    tsprite = tpl["sprite_id"]
    motion = sprites.motion_block(fs, 1, log)
    base = anm.parse(fs.read(sprites.sprite_vpath(fs, tsprite, "EN")))
    known = int(uid) in drpgmap.load_hands()
    out, rep = drpgmap.build(fs, uid, tsprite, N, log=log, roots=roots, auto_hands=not known, specials=True,
                             timeline=drpgmap.load_timeline(uid) if humanoid_timeline else None,
                             source_true=bool(source_true and humanoid_timeline))
    tl = (drpgmap.load_timeline(uid) or {}) if source_true and humanoid_timeline else {}
    hands = tl.get("hand_from_body")
    if hands:           # TECDRPG8: the hand pieces take the body's own pixels (after the colour split: nothing else changes)
        from . import outfit_timeline
        full = pickle.loads(pickle.dumps(out))
        outfit_timeline.hand_from_body(full, hands, tl.get("hand_outline"))
        save_source(mod, N, full)
    else:
        save_source(mod, N, out)
    _save_parts(mod, N, colorvariants.repartition(out, base, fs=fs))
    if hands:
        outfit_timeline.hand_from_body(out, hands, tl.get("hand_outline"))
    mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs", out.to_bytes())
    mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs", ownanim.with_id(out, N + 1).to_bytes())
    save(mod, load(mod), set(load_own(mod)) | {N, N + 1})          # own animation set: the exe's layer hook
    icon = _resident_icon(fs, tsprite + 2)
    if icon is not None:
        icon = repaint_stand_icon(pickle.loads(pickle.dumps(icon)), base, motion, out)
        icon.blocks[0].id = N + 2
        mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 2:05d}.lzs", icon.to_bytes())
    ex = drpg.unit_extras(uid, roots)
    if "icon" in ex:
        newchars.set_face(mod, cid, ex["icon"], True)
    _clone(fs, mod, tpl["color_id"] + 10000, N + 10000)
    if "cutin" in ex:
        _set_portrait(mod, N + 10000, ex["cutin"])
    return {"id": cid, "sprite": N, "quest": qid, "report": rep}


def _free_help_id(fs, mod):
    """a charhelp id (>= 4000: the game doesn't round it) no mod uses yet"""
    vp = "Database/Database_0.dat/charhelp.dat"
    allh = database.load_table("charhelp.dat", fs.read(vp))
    for m in _all_mods(mod):
        patch = m.load_patch("db", "charhelp.dat.json")
        if patch:
            dbpatch.apply_patch(allh, patch)
    return max({h["id"] for h in allh.rows} | {h["char_id"] for h in allh.rows} | {3999}) + 1


def _free_quest(fs, mod):
    """(quest id, progress slot) no mod uses yet: every mod's Quest.dat patch applied together"""
    vp = "Database/Database_0.dat/Quest.dat"
    allq = database.load_table("Quest.dat", fs.read(vp))
    for m in _all_mods(mod):
        patch = m.load_patch("db", "Quest.dat.json")
        if patch:
            dbpatch.apply_patch(allq, patch)
    qid = dbpatch.new_quest_id(allq)
    probe = allq.add_row(copy_from=0)
    probe.set("id", qid)
    slot = dbpatch.free_quest_slot(allq, exclude=probe)
    return qid, slot


def rebuild_drpg_sprite(fs, mod, N, uid, template_sprite, log=print, roots=None):
    """Draw sprite N of this mod (a DRPG outfit or new character) again from Disgaea RPG unit `uid` with vanilla sprite
    `template_sprite`'s animation set, after a builder fix: same slot, number, faces, portraits and standing picture;
    new drawings, companion copy N+1, full-colour source and colour parts."""
    from . import colorvariants, drpgmap, ownanim
    base = anm.parse(fs.read(sprites.sprite_vpath(fs, template_sprite, "EN")))
    known = int(uid) in drpgmap.load_hands()
    out, rep = drpgmap.build(fs, uid, template_sprite, N, log=log, roots=roots, auto_hands=not known, specials=True)
    save_source(mod, N, out)
    _save_parts(mod, N, colorvariants.repartition(out, base, fs=fs))
    mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs", out.to_bytes())
    if N + 1 in {int(x) for x in load_own(mod)}:
        mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs", ownanim.with_id(out, N + 1).to_bytes())
    return rep


def _table_pair(fs, mod, name):
    """(vanilla, vanilla + this mod's patch) of database table `name`"""
    vp = f"Database/Database_0.dat/{name}"
    van = database.load_table(name, fs.read(vp))
    ed = database.load_table(name, fs.read(vp))
    patch = mod.load_patch("db", f"{name}.json")
    if patch:
        dbpatch.apply_patch(ed, patch)
    return van, ed


# Cut-in / Status screen portraits are 336 x 1080 textures (about 1:3) and the game's own are full-bleed close-ups.
# Disgaea RPG cut-ins (260 x 836) have exactly these proportions and fill the texture.  A picture of any other shape
# (a square illustration, a wide one) is no longer scaled until its height fills the texture and cut down to its
# middle third (PORTRAITFIT1, Tec): it is scaled to the texture's width with its top at the top (head first), and the
# rest stays transparent; a taller picture loses its bottom.  The user can zoom / move it: `framing`
# (imgtools.portrait_framing).  (A portrait that looked too big and spilled out of the frame was drawn at the wrong
# scale: scalepatch.)
def fit_portrait(img, size=(336, 1080), framing=None):
    """an RGBA cut-in -> a portrait texture (imgtools.portrait_placement: fills it when the proportions match,
    else scaled to its width, kept at the top; `framing` = the user's zoom / position)"""
    from .imgtools import fit_portrait_image
    return fit_portrait_image(img, size, framing)


def _set_portrait(mod, anm_id, image, framing=None):
    """the cut-in / status portrait file anm `anm_id` (in the mod) painted with the picture `image` (a Disgaea RPG
    cut-in or the user's own; framing: where the user put it, imgtools.portrait_framing)"""
    import numpy as np
    from PIL import Image
    from .imgtools import screen_picture
    vp = f"Anime/ANM_HI_JP.dat/anm{anm_id:05d}.lzs"
    a = anm.load(mod.read_file(vp))
    t = a.textures[0]
    img = Image.open(image) if isinstance(image, str) else image
    img = fit_portrait(screen_picture(img, PORTRAIT_MATTE), (t.width, t.height), framing)
    t.data = anm._rgba_to_argb(np.asarray(img)).tobytes()
    mod.write_file(vp, a.to_bytes())
    from . import portraitfix
    portraitfix.remember_source(mod, anm_id, image, fit="frame" if framing is not None else "cover", framing=framing)


def _create_hybrid_files(fs, mod, base_row, slot, N, uid, hybrid, log, roots=None, slot_files=True):
    """sprite files of a monster-type character's outfit drawn by a humanoid DRPG unit (create_drpg_outfit).
    slot_files: write the slot-keyed copies (slot+2, slot+10000); a declared look owns only its art group."""
    from . import colorvariants, drpg, drpgmap, hybridanim, newclasses
    base_sprite = base_row["sprite_id"]
    tmpl = anm.parse(fs.read(sprites.sprite_vpath(fs, base_sprite, "EN")))
    if hybrid.get("pairs"):
        # a monster-type DRPG variant of the character (Santa Usalia on her companion): the monster pipeline, pose
        # for pose against the character's own twin (d5lib/data/monster_twins/<sprite>.json)
        from . import monstermap
        out, rep = monstermap.build(fs, uid, base_sprite, N, hybrid["pairs"], log=log, roots=roots)
    else:
        known = int(uid) in drpgmap.load_hands()
        hum, rep = drpgmap.build(fs, uid, hybrid["template"], N, log=log, roots=roots, auto_hands=not known,
                                 specials=True)
        if hybrid.get("monster_look"):
            # DRPGHUM2: a monster costume of a monster character (Colossal Prinny Red): `hum` is already the monster pipeline's
            # bank on the template's animation set (the character's own look takes this route unchanged).  compose would
            # re-time every motion onto the template's control keys and drop the source-clip timeline (97 ticks -> 186).
            out = hum
        else:
            out = hybridanim.compose(tmpl, hum, N, hybrid.get("sources"), hybrid.get("keep", ()), log)
            rep = dict(rep, animations=hybridanim.compose.report)
    save_source(mod, N, out)
    _save_parts(mod, N, colorvariants.repartition(out, tmpl, fs=fs))
    mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs", out.to_bytes())
    # the companion file keeps exactly the template companion's animation ids (a full copy hangs counterattacks);
    # neither file is an 'own sprite': monster-type units always play their sprite's own animations
    mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs",
                   newclasses.monster_companion(fs, out, base_sprite, N).to_bytes())
    icon = _resident_icon(fs, base_sprite + 2)
    if icon is not None:
        icon = repaint_stand_icon(pickle.loads(pickle.dumps(icon)), tmpl, None, out)
        for new_id in ((N + 2,) if not slot_files else (N + 2, slot + 2)):
            f = pickle.loads(pickle.dumps(icon))
            f.blocks[0].id = new_id
            mod.write_file(f"Anime/ANM_HI_JP.dat/anm{new_id:05d}.lzs", f.to_bytes())
    _clone(fs, mod, base_row["color_id"] + 10000, N + 10000)
    if slot_files:
        _clone(fs, mod, base_row["color_id"] + 10000, slot + 10000)
    ex = drpg.unit_extras(uid, roots)
    if "icon" in ex:
        set_face(mod, slot, ex["icon"], True)
    if "cutin" in ex:
        set_cutin(fs, mod, slot, ex["cutin"], drpg=True, portrait=(N + 10000 if not slot_files else None))
    _create_hybrid_files.report = rep


def _monster_attack_pairs(rows, bases, members, bodies=None):
    """[(donor sprite, look sprite)]: every look whose char.dat row is a MONSTER body (body_type 1) and whose sprite
    differs from its donor.  Keyed on the look's body kind, not the character's -- a monster costume worn by a
    humanoid character gets the copies too, and a humanoid costume of a monster does not.  donor: the `bodies`
    declaration (the vanilla sprite the look's body/motion set was built on), else the character's sprite
    (unchanged for every existing outfit)."""
    bodies = bodies or {}
    out = []
    for b_ in bases:
        for sl in members[b_]:
            if b_ not in rows or sl not in rows or int(rows[sl]["body_type"]) != 1:
                continue
            donor = bodies.get(int(sl), int(rows[b_]["sprite_id"]))
            if int(rows[sl]["sprite_id"]) != donor:
                out.append((donor, int(rows[sl]["sprite_id"])))
    return out


def _monster_scripts(ctx, sprite_pairs):
    """Monster-type characters' outfits: the engine starts a monster-type unit's normal attack as script event
    12010000 + sprite (12110000 / 12210000 when effects are skipped) -- without copies for the outfit sprite a
    counterattack waits forever (as the Dragon class did).  sprite_pairs: [(base sprite, outfit sprite)]"""
    from . import newclasses, script, scriptpatch, skills
    sf = ctx.parsed(skills.SCRIPT, script.ScriptFile.from_bytes)
    vev = {}
    for e in newclasses.vanilla_script(ctx).events:
        vev.setdefault(e.id, e)
    have = {e.id for e in sf.events}
    add = {}
    for bs, ns in sprite_pairs:
        for p in newclasses.MONSTER_SCRIPTS:
            for k in range(10):
                src = vev.get(p + bs + k)
                nid = p + ns + k
                if src is None or nid in have:
                    continue
                add[str(nid)] = scriptpatch.event_text(src, annotate=False).replace(f"event {src.id}",
                                                                                    f"event {nid}", 1)
    if add:
        scriptpatch.apply(sf, {"events": add})
        ctx.changed(skills.SCRIPT, script.ScriptFile.to_bytes)
        ctx.log(f"  outfits: {len(add)} normal-attack script(s) for monster-type characters' outfits")


def _create_files(fs, mod, base_row, slot, N, sheet_sequences, log):
    base_sprite = base_row["sprite_id"]
    # body sprite (+ companion)
    if sheet_sequences:
        write_sheet_sprite(fs, mod, base_sprite, N, sheet_sequences, log)
    else:
        _clone(fs, mod, base_sprite, N)
        _clone(fs, mod, base_sprite + 1, N + 1)
    # portrait / cut-in: the game loads anm (sprite number + 10000) -- the Status screen crashes when
    # it is missing -- and, with own colour ids, anm (10000 + colour id)
    _clone(fs, mod, base_row["color_id"] + 10000, N + 10000)
    _clone(fs, mod, base_row["color_id"] + 10000, slot + 10000)
    icon = _resident_icon(fs, base_sprite + 2)
    if icon is not None:
        for new_id in (N + 2, slot + 2):
            f = pickle.loads(pickle.dumps(icon))
            f.blocks[0].id = new_id
            mod.write_file(f"Anime/ANM_HI_JP.dat/anm{new_id:05d}.lzs", f.to_bytes())


def write_sheet_sprite(fs, mod, base_sprite, N, sheet_sequences, log=print):
    """Convert a frame-dump sheet into outfit sprite N (and its companion N+1): a sprite with its own
    complete animation set (see ownanim), registered so the exe patch lets the game use it."""
    from . import ownanim
    from .frameconvert import HUMAN_ROWS, MONSTER_ROWS
    base = anm.parse(fs.read(sprites.sprite_vpath(fs, base_sprite, "EN")))
    # a monster carries every animation itself (the game never gives it the shared humanoid motions): its own
    # poses are redrawn.  Built with the humanoid motions, a monster showed nothing but the one pose whose
    # animation number both sets share (a dodge), and stood invisible otherwise.
    monster = not sprites.needs_motion_set(base)
    motion = None if monster else sprites.motion_block(fs, 1, log)
    rep = {"monster": monster}
    out = ownanim.build(sheet_sequences, base, motion, N, report=rep,
                        prefer=MONSTER_ROWS if monster else HUMAN_ROWS)
    save_source(mod, N, out)
    from . import colorvariants
    # every part (hair, hoodie, skin ...) gets its own palette colours, presets derived per part
    _save_parts(mod, N, colorvariants.repartition(out, base, fs=fs))
    mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs", out.to_bytes())
    mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs", ownanim.with_id(out, N + 1).to_bytes())
    # small standing picture (N+2, and the outfit class slot's copy) redrawn from the new sprite
    icon = _resident_icon(fs, base_sprite + 2)
    if icon is not None:
        icon = repaint_stand_icon(pickle.loads(pickle.dumps(icon)), base, motion, out)
        ids = [N + 2] + [p[1] + 2 for p in load(mod) if outfit_sprite(fs, mod, p[1]) == N]
        for new_id in ids:
            f = pickle.loads(pickle.dumps(icon))
            f.blocks[0].id = new_id
            mod.write_file(f"Anime/ANM_HI_JP.dat/anm{new_id:05d}.lzs", f.to_bytes())
    if not monster:              # (the outfit hook gives listed humanoid sprites their own animations)
        save(mod, load(mod), set(load_own(mod)) | {N, N + 1})
    log(f"converted the sprite sheet: {rep.get('matched')} of {rep.get('cells')} original poses matched, "
        f"{rep.get('frames')} sheet frames used")
    return rep


def _quantize_variants(rgba, npal):
    """RGBA array -> (index array, [npal palettes]) using the outfit colour variants."""
    from PIL import Image
    import numpy as np
    from .frameconvert import recolor
    from .ownanim import VARIANTS
    q = Image.fromarray(rgba, "RGBA").quantize(colors=255, method=Image.Quantize.FASTOCTREE,
                                               dither=Image.Dither.NONE)
    qp = np.array(q.getpalette("RGBA")[:255 * 4], np.uint8).reshape(-1, 4)
    pal0 = np.zeros((256, 4), np.uint8)
    pal0[1:1 + len(qp)] = qp
    idx = np.asarray(q, np.int32) + 1
    idx[rgba[:, :, 3] == 0] = 0
    pals = []
    for p in range(npal):
        hue, sat, light = VARIANTS[p % len(VARIANTS)]
        pals.append(recolor(pal0, hue, sat, light) if (hue or sat or light) else pal0)
    return idx.astype(np.uint8), pals


def repaint_stand_icon(icon: anm.AnmFile, base_sprite: anm.AnmFile, motion_block, new_sprite: anm.AnmFile):
    """The small front/back standing picture (resident block N+2, 256x512, front left half, back right
    half) redrawn from the outfit sprite at the same scale and place as the original drawing.
    motion_block None: base_sprite has its own animations (monsters)."""
    import numpy as np
    from PIL import Image
    tex = np.asarray(anm.texture_to_image(icon, 0, 0))
    H, W = tex.shape[:2]
    if motion_block is None:            # monsters: the sprite carries its own animations
        view = base_sprite
    else:
        view = anm.bind_motion_set(anm.AnmFile([motion_block], [], []), 0, base_sprite)
    B = (-160, -300, 160, 40)
    out = np.zeros_like(tex)
    ids_old = {x["id"]: x["index"] for x in anm.list_animations(view)}
    ids_new = {x["id"]: x["index"] for x in anm.list_animations(new_sprite)}
    for half, aid in ((0, 1), (1, 7)):
        x0 = half * W // 2
        region = tex[:, x0:x0 + W // 2]
        ys, xs = np.nonzero(region[:, :, 3] > 0)
        if not len(ys) or aid not in ids_old or aid not in ids_new:
            continue
        old = np.asarray(anm.render_frame(view, ids_old[aid], time=0, bounds=B))
        oy, ox = np.nonzero(old[:, :, 3] > 0)
        scale = (ys.max() - ys.min() + 1) / (oy.max() - oy.min() + 1)
        # the original drawing's bottom-centre in the icon <-> in the full-size rendering
        tx = (xs.min() + xs.max()) / 2 - (ox.min() + ox.max()) / 2 * scale
        ty = ys.max() - oy.max() * scale
        new = anm.render_frame(new_sprite, ids_new[aid], time=0, bounds=B)
        nw, nh = max(1, round(new.width * scale)), max(1, round(new.height * scale))
        small = new.resize((nw, nh), Image.LANCZOS)
        canvas = Image.new("RGBA", (W // 2, H), (0, 0, 0, 0))
        canvas.paste(small, (int(round(tx)), int(round(ty))), small)   # paste clips negative offsets
        out[:, x0:x0 + W // 2] = np.asarray(canvas)
    idx, pals = _quantize_variants(out, len(icon.palettes))
    icon.textures[0].data = idx.tobytes()
    for p, pal in enumerate(pals):
        anm.set_palette(icon, p, pal)
    return icon


def repaint_single_cell_monster_icon(icon: anm.AnmFile, new_sprite: anm.AnmFile):
    """Paint complete monster stands into a resident icon with one cell per view.

    Some resident icons draw several independent pieces and cannot be repainted
    as two halves of an atlas. This variant requires a single-cell template and
    fits each complete rendered pose inside its actual cell, without clipping.
    """
    import numpy as np
    from PIL import Image

    ids = {x['id']: x['index'] for x in anm.list_animations(icon)}
    source_ids = {x['id']: x['index'] for x in anm.list_animations(new_sprite)}
    tex = icon.textures[0]
    out = np.zeros((tex.height, tex.width, 4), dtype=np.uint8)
    occupied = []
    for aid in (1, 7):
        if aid not in ids or aid not in source_ids:
            raise ValueError(f'missing resident stand motion {aid}')
        items = anm.evaluate(icon, ids[aid], 0)
        if len(items) != 1 or items[0].tex_global != 0:
            raise ValueError(f'resident stand motion {aid} is not single-cell')
        c = items[0].cell
        rect = (c.x, c.y, c.x + c.w, c.y + c.h)
        if not c.w or not c.h or rect[2] > tex.width or rect[3] > tex.height:
            raise ValueError('resident stand cell outside texture')
        if any(rect[0] < r[2] and r[0] < rect[2] and rect[1] < r[3] and r[1] < rect[3] for r in occupied):
            raise ValueError('resident stand cells overlap')
        occupied.append(rect)
        img = anm.render_frame(new_sprite, source_ids[aid], time=0, bounds=(-320, -440, 320, 140))
        bbox = img.getchannel('A').getbbox()
        if not bbox or bbox[0] == 0 or bbox[1] == 0 or bbox[2] == img.width or bbox[3] == img.height:
            raise ValueError(f'empty or clipped source stand motion {aid}')
        img = img.crop(bbox)
        scale = min(c.w / img.width, c.h / img.height)
        size = (max(1, min(c.w, round(img.width * scale))), max(1, min(c.h, round(img.height * scale))))
        img = img.resize(size, Image.Resampling.LANCZOS)
        x, y = c.x + (c.w - size[0]) // 2, c.y + c.h - size[1]
        out[y:y + size[1], x:x + size[0]] = np.asarray(img)
    idx, pals = _quantize_variants(out, len(icon.palettes))
    tex.data = idx.tobytes()
    for p, pal in enumerate(pals):
        anm.set_palette(icon, p, pal)
    return icon


def base_of(mod, slot):
    """the character (or generic family) an outfit belongs to"""
    return next((int(a) for a, b in load(mod) if int(b) == int(slot) and (int(a) < 1000 or int(b) >= 1000)), None)


def set_cutin(fs, mod, slot, image, drpg=False, portrait=None, framing=None):
    """Replace the outfit's cut-in / status portrait (anm 10000 + slot, one tall ARGB picture) with
    `image` (path or PIL image), resized to the original picture's size.  drpg: a Disgaea RPG cut-in (pure
    white background, close-up): only the white around it goes, scaled to fill (fit_portrait).  portrait: the
    portrait file's number when it is not class id + 10000 (a declared look's portrait is colour id + 10000).
    framing: a user's picture placed as imgtools.portrait_framing says (zoom, position; fit_portrait's shape rule, no
    stretching); None keeps the importers' behaviour (drpg: fit_portrait, otherwise stretched to the texture).
    (The parameter is not called `anm`: it would shadow this module's `anm` import.)"""
    import numpy as np
    from PIL import Image
    target = slot + 10000 if portrait is None else int(portrait)
    vp = f"Anime/ANM_HI_JP.dat/anm{target:05d}.lzs"
    if not mod.has_file(vp):
        base = base_of(mod, slot)
        if base is None or not _clone(fs, mod, base + 10000, target):
            raise ValueError("the base character has no portrait file to start from")
    a = anm.load(mod.read_file(vp))
    t = a.textures[0]
    N = next((int(r["sprite_id"]) for r in _char_tables(fs, mod)[1].rows if r["id"] == slot), None)
    img = Image.open(image) if isinstance(image, str) else image
    from .imgtools import screen_picture
    if drpg or framing is not None:
        img = fit_portrait(screen_picture(img, PORTRAIT_MATTE), (t.width, t.height), framing)
    else:
        img = screen_picture(img, PORTRAIT_MATTE).resize((t.width, t.height), Image.LANCZOS)
    if t.indexed:
        raise ValueError("unexpected indexed portrait texture")
    t.data = anm._rgba_to_argb(np.asarray(img)).tobytes()
    mod.write_file(vp, a.to_bytes())
    from . import portraitfix
    portraitfix.remember_source(mod, target, image, fit=("frame" if framing is not None else "cover") if drpg or framing is not None
                                else "stretch", framing=framing)
    if N and target != N + 10000:              # the copy the game loads by sprite number (the Status screen draws it)
        sync_cutin(mod, target, N + 10000)
        portraitfix.remember_source(mod, N + 10000, image, fit=("frame" if framing is not None else "cover") if drpg or framing is not None
                                    else "stretch", framing=framing)


def sync_cutin(mod, src, dst):
    """copy the mod's portrait file anm`src` to anm`dst` (block id renamed)"""
    a = anm.load(mod.read_file(f"Anime/ANM_HI_JP.dat/anm{src:05d}.lzs"))
    for b in a.blocks:
        if b.id == src:
            b.id = dst
    mod.write_file(f"Anime/ANM_HI_JP.dat/anm{dst:05d}.lzs", a.to_bytes())


def drawn_cutin_id(fs, mod, slot):
    """the portrait anm the Status screen draws for outfit `slot`: its sprite number + 10000 (slot + 10000 when the
    sprite is unknown)"""
    N = outfit_sprite(fs, mod, slot)
    return (N if N else slot) + 10000


def cutin_fix_target(fs, mod, slot):
    """(anm to open in the background fixer, anm that must receive the result too or None, anm whose remembered
    state the fixer reads when the drawn block has none of its own or None) for outfit `slot`: the drawn block
    (sprite + 10000), else the slot block when that is all the mod has (None when it has neither).  Reads only:
    nothing is written until the fixer saves."""
    from . import portraitfix
    drawn, own = drawn_cutin_id(fs, mod, slot), slot + 10000
    has = lambda n: mod.has_file(f"Anime/ANM_HI_JP.dat/anm{n:05d}.lzs")
    if has(drawn):
        other = own if drawn != own and has(own) else None
        legacy = other if other is not None and portraitfix.state_anm(mod, drawn, other) != drawn else None
        return drawn, other, legacy
    if has(own):
        return own, (drawn if drawn != own else None), None
    return None, None, None


def finish_cutin_fix(mod, drawn, other):
    """after the fixer saved anm`drawn`: the other copy gets the picture and the remembered state too"""
    if other is not None:
        from . import portraitfix
        sync_cutin(mod, drawn, other)
        portraitfix.inherit_state(mod, other, drawn, force=True)


def regenerate_presets(fs, mod, slot, log=print):
    """Colour variants 1.. of the outfit sprite re-derived from the base character's own presets."""
    from . import colorvariants, ownanim
    N = outfit_sprite(fs, mod, slot)
    base_id = base_of(mod, slot)
    base_sprite = next(r for r in _char_tables(fs, mod)[1].rows if r["id"] == base_id)["sprite_id"]
    base = anm.parse(fs.read(sprites.sprite_vpath(fs, base_sprite, "EN")))
    vp = f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs"
    a = anm.load(mod.read_file(vp))
    info = _load_parts(mod, N)
    if info and all(0 < int(k) < 256 for k in info.get("entries", {})):
        # parts known: follow the current colours; strict: on an error the presets the outfit has stay
        colorvariants.derive_parts(a, base, info, fs=fs, log=log, strict=True)
        _save_parts(mod, N, info)                                     # (her skin may have been split off)
    else:
        _save_parts(mod, N, colorvariants.repartition(a, base, fs=fs, strict=True))
    mod.write_file(vp, a.to_bytes())
    if N in load_own(mod):
        mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs", ownanim.with_id(a, N + 1).to_bytes())
    log(f"colour presets of anm{N:05d} re-derived from the character's presets (per part)")


def _sync_palettes(dst, src):
    """Give dst (e.g. the small standing picture) the colour variants of src: every colour of dst's
    first palette follows its nearest colour of src's first palette."""
    import numpy as np
    s0 = anm.get_palette(src, 0).astype(np.int32)
    d0 = anm.get_palette(dst, 0).astype(np.int32)
    valid = np.nonzero(s0[:, 3] > 0)[0]
    near = valid[np.argmin(((d0[:, None, :3] - s0[None, valid, :3]) ** 2).sum(-1), axis=1)]
    for p in range(1, len(dst.palettes)):
        sp = anm.get_palette(src, min(p, len(src.palettes) - 1))
        pal = d0.copy().astype(np.uint8)
        pal[1:, :3] = sp[near[1:], :3]
        anm.set_palette(dst, p, pal)
    return dst


def outfit_sprite(fs, mod, slot):
    _, ed = _char_tables(fs, mod)
    r = next((r for r in ed.rows if r["id"] == slot), None)
    return r["sprite_id"] if r is not None else None


def outfit_sprites(fs, mod):
    """{slot: sprite id} of all of a mod's outfits (one table load for all of them)"""
    slots = {int(s) for _, s in load(mod)}
    if not slots:
        return {}
    _, ed = _char_tables(fs, mod)
    return {r["id"]: r["sprite_id"] for r in ed.rows if r["id"] in slots}


def outfit_anm_files(slot, N, family):
    """the anm files one outfit owns (virtual paths): its sprite N, N+1, standing picture N+2, portraits, and (not for a
    generic family) the files keyed by the slot itself.  What remove_outfit deletes and move_outfits carries."""
    extra = range(N + 10000, N + 10000 + GENERIC_COLOURS) if family else (N + 10000, N + 10001)
    nums = [N, N + 1, N + 2, *extra] + ([] if family else [slot + 2, slot + 10000])
    return [f"Anime/ANM_HI_JP.dat/anm{n:05d}.lzs" for n in nums]


def remove_outfit(fs, mod, slot):
    pairs = load(mod)
    pair = next((p for p in pairs if p[1] == slot), None)
    if not pair:
        return
    N = outfit_sprite(fs, mod, slot)
    van, ed = _char_tables(fs, mod)
    family = is_generic(slot) and int(slot) not in load_colours(mod)   # a declared look is one row, not a family
    ids = set(range(slot, slot + 10)) if family else {slot}
    vrows = {r["id"]: r for r in van.rows}
    keep = []
    for r in ed.rows:
        if r["id"] in ids:
            if r["id"] in vrows:             # a dummy row: back to the game's own
                keep.append(vrows[r["id"]].copy())
            continue                         # a row the outfit added
        keep.append(r)
    ed.rows[:] = keep
    d = dbpatch.diff_table(van, ed)
    mod.save_patch("db", "char.dat.json", None if dbpatch.is_empty(d) else d)
    if family:
        jvan, jed = _jobrank_tables(fs, mod)
        jed.rows[:] = [r for r in jed.rows if r["id"] not in ids]
        d = dbpatch.diff_table(jvan, jed)
        mod.save_patch("db", "JobRank.dat.json", None if dbpatch.is_empty(d) else d)
    if N:
        for vp in outfit_anm_files(slot, N, family):
            mod.remove_file(vp)
    if os.path.exists(face_path(mod, slot)):
        os.remove(face_path(mod, slot))
    if N and not any(outfit_sprite(fs, mod, p[1]) == N for p in pairs if p[1] != slot):
        for p in (parts_path(mod, N), source_path(mod, N)):
            if os.path.exists(p):
                os.remove(p)
    save(mod, [p for p in pairs if p[1] != slot],
         [x for x in load_own(mod) if not N or x not in (N, N + 1)])


def preview_image(fs, mod, slot):
    """One picture of an outfit for the kit: standing (front / back), walk frames, face, cut-in."""
    from PIL import Image, ImageDraw
    N = outfit_sprite(fs, mod, slot)
    tiles = []
    if N:
        vp = f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs"
        try:
            a = anm.load(mod.read_file(vp) if mod.has_file(vp) else fs.read(vp))
            src = a if sum(len(b.animations) for b in a.blocks) > 20 else sprites.preview_file(fs, a)
            ids = {x["id"]: x["index"] for x in anm.list_animations(src)}
            B = (-110, -230, 110, 20)
            for label, aid, times in (("front", 1, (0,)), ("back", 7, (0,)),
                                      ("walk", 21, (0, 6, 12, 18, 24, 30)), ("walk (back)", 27, (0, 12, 24))):
                if aid in ids:
                    for k, t in enumerate(times):
                        tiles.append((label if k == 0 else "", anm.render_frame(src, ids[aid], time=t, bounds=B)))
            # the colour presets (Strategy Assembly extra colours)
            while len(tiles) % 6:
                tiles.append(("", Image.new("RGBA", (220, 250))))
            if 1 in ids:
                for p in range(min(6, len(a.palettes))):
                    tiles.append((f"colour {p}" + (" (default)" if p == 0 else ""),
                                  anm.render_frame(src, ids[1], time=0, palette_index=p, bounds=B)))
        except Exception as e:
            tiles.append((f"sprite: {e}", Image.new("RGBA", (220, 250))))
    face = Image.open(face_path(mod, slot)).convert("RGBA") if os.path.exists(face_path(mod, slot)) else None
    cut = None
    for n in ([N + 10000] if N else []) + [int(slot) + 10000]:
        vp = f"Anime/ANM_HI_JP.dat/anm{n:05d}.lzs"
        if mod.has_file(vp):
            cut = anm.texture_to_image(anm.load(mod.read_file(vp)), 0, 0)
            break
    W = 220 * max(1, min(6, len(tiles))) + 20
    rows = (len(tiles) + 5) // 6
    cut_w = 190
    img = Image.new("RGBA", (W + cut_w + 230, max(rows * 270 + 20, 640)), (38, 70, 52, 255))
    d = ImageDraw.Draw(img)
    for k, (label, t) in enumerate(tiles):
        x, y = 10 + (k % 6) * 220, 10 + (k // 6) * 270
        img.alpha_composite(t.resize((220, 250)) if t.size != (220, 250) else t, (x, y + 18))
        if label:
            d.text((x + 4, y), label, fill=(255, 230, 120, 255))
    x0 = W + 10
    d.text((x0, 10), "face", fill=(255, 230, 120, 255))
    if face:
        f = face.copy()
        f.thumbnail((204, 204))
        img.alpha_composite(f, (x0, 30))
    else:
        d.text((x0, 40), "(character's normal face)", fill=(200, 200, 200, 255))
    d.text((x0 + 220, 10), "cut-in", fill=(255, 230, 120, 255))
    if cut:
        c = cut.copy()
        c.thumbnail((cut_w, 600))
        img.alpha_composite(c, (x0 + 220, 30))
    return img


# ------------------------------------------------------------------------------ hand-painted colour parts
def source_path(mod, sprite):
    """the outfit sprite as converted, before it was split into parts (full colours): parts are always rebuilt
    from it, so repeated part edits never lose shades"""
    return os.path.join(mod.patches_dir, "outfits", f"source_{int(sprite)}.anm")


def save_source(mod, sprite, a):
    p = source_path(mod, sprite)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(a.to_bytes())


def load_source(mod, sprite):
    """the full-colour source sprite, or None (older outfits: the current, already split sprite is used)"""
    p = source_path(mod, sprite)
    return anm.load(p) if os.path.exists(p) else None


def partmap_dir(mod, sprite):
    """painted parts kept in the mod (reapplied when the outfit's colours are rebuilt)"""
    return os.path.join(mod.patches_dir, "outfits", f"partmap_{int(sprite)}")


def export_folder(mod, slot, sprite):
    from .modsys import KIT_DIR
    safe = "".join(ch if ch.isalnum() else "_" for ch in outfit_name(mod, slot))
    return os.path.join(KIT_DIR, "partmaps", mod.id, f"{safe}_anm{int(sprite):05d}")


def export_partmap(fs, mod, slot, folder=None):
    """Sheets + current parts + legend of the outfit sprite for painting.  -> folder"""
    from . import partmap
    N = outfit_sprite(fs, mod, slot)
    a = anm.load(mod.read_file(f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs"))
    folder = folder or export_folder(mod, slot, N)
    rows = None
    if os.path.isdir(partmap_dir(mod, N)):          # continue from the last painted parts
        try:
            rows = partmap.propagate(a, partmap.read_painted(a, partmap_dir(mod, N)))
        except Exception:
            rows = None
    partmap.export(a, folder, name=f"{outfit_name(mod, slot)} (anm{N:05d})", rows=rows)
    return folder


def painting_sprite(fs, mod, slot):
    """(sprite number, the sprite parts are painted on: the full-colour source, duplicate colours merged)"""
    from . import colorvariants
    N = outfit_sprite(fs, mod, slot)
    a = load_source(mod, N) or anm.load(mod.read_file(f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs"))
    colorvariants._dedupe(a)
    return N, a


def painter_path(mod, sprite):
    return os.path.join(partmap_dir(mod, sprite), "painter.json")


def load_painter(mod, sprite):
    """saved part-painter state: names {part: name}, assign {colour index: part}, cleanup, eyes"""
    import json
    p = painter_path(mod, sprite)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        d = json.load(f)
    d["names"] = {int(k): v for k, v in d.get("names", {}).items()}
    d["assign"] = {int(k): int(v) for k, v in d.get("assign", {}).items()}
    return d


def save_painter(mod, sprite, state, overrides=None, learned=None):
    """state as load_painter; overrides {texture position: part per pixel (-1 = not painted)} -> override_<k>.png,
    learned (parts carried over from the reference poses, same form) -> learned_<k>.png"""
    import json
    from . import partmap
    d = partmap_dir(mod, sprite)
    os.makedirs(d, exist_ok=True)
    out = dict(state)
    out["names"] = {str(k): v for k, v in state.get("names", {}).items()}
    out["assign"] = {str(k): int(v) for k, v in state.get("assign", {}).items()}
    with open(painter_path(mod, sprite), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    for layer, rows in (("override", overrides), ("learned", learned)):
        if rows is None:
            continue
        for k, r in rows.items():
            p = os.path.join(d, f"{layer}_{k}.png")
            if (r >= 0).any():
                partmap.rows_image(r).save(p)
            elif os.path.exists(p):
                os.remove(p)


def load_overrides(mod, sprite, shapes, layer="override"):
    """{texture position: part per pixel (-1 = not painted)} from <layer>_<k>.png (override / learned)"""
    from . import partmap
    import numpy as np
    from PIL import Image
    leg = np.array(partmap.LEGEND, np.float64)
    out = {}
    for k, shape in enumerate(shapes):
        r = np.full(shape, -1, np.int32)
        p = os.path.join(partmap_dir(mod, sprite), f"{layer}_{k}.png")
        if os.path.exists(p):
            img = np.asarray(Image.open(p).convert("RGBA"))
            if img.shape[:2] == shape:
                d = np.linalg.norm(img[..., :3].astype(np.float64)[..., None, :] - leg[None, None], axis=-1)
                ok = (img[..., 3] >= 128) & (d.min(-1) <= partmap.MATCH)
                r[ok] = d.argmin(-1)[ok]
        out[k] = r
    return out


def base_sprite(fs, mod, slot):
    """the outfit's base character sprite (its colour presets are what the outfit's presets follow)"""
    base_id = base_of(mod, slot)
    num = next(r for r in _char_tables(fs, mod)[1].rows if r["id"] == base_id)["sprite_id"]
    return anm.parse(fs.read(sprites.sprite_vpath(fs, num, "EN")))


def apply_rows(fs, mod, slot, rows, log=print, sprite=None):
    """Rebuild the outfit sprite from parts: rows {texture index: part per pixel (-1 transparent)} on the
    painting sprite (painting_sprite).  Part N = in-game "Part N"; the colour presets are derived per part."""
    from . import colorvariants, ownanim, partmap
    N = outfit_sprite(fs, mod, slot)
    a = sprite if sprite is not None else painting_sprite(fs, mod, slot)[1]
    base_id = base_of(mod, slot)
    base_sprite = next(r for r in _char_tables(fs, mod)[1].rows if r["id"] == base_id)["sprite_id"]
    base = anm.parse(fs.read(sprites.sprite_vpath(fs, base_sprite, "EN")))
    info = colorvariants.repartition_rows(a, base, rows, log=log, fs=fs)
    vp = f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs"
    mod.write_file(vp, a.to_bytes())
    if N in load_own(mod):
        mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs", ownanim.with_id(a, N + 1).to_bytes())
    _save_parts(mod, N, info)
    keep = partmap_dir(mod, N)
    os.makedirs(keep, exist_ok=True)
    texs = [i for i, t in enumerate(a.textures) if t.indexed]
    for k, t in enumerate(texs):
        partmap.rows_image(rows[t]).save(os.path.join(keep, f"parts_{k}.png"))
    log(f"parts of anm{N:05d} rebuilt ({len({int(v) for r in rows.values() for v in set(r.ravel().tolist())} - {-1})} "
        "parts)")
    return N


def import_partmap(fs, mod, slot, folder, log=print):
    """Rebuild the outfit sprite's palette from painted parts_<k>.png files (see d5lib.partmap)."""
    import shutil
    from . import colorvariants, ownanim, partmap
    N = outfit_sprite(fs, mod, slot)
    vp = f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs"
    a = load_source(mod, N) or anm.load(mod.read_file(vp))
    base_id = base_of(mod, slot)
    base_sprite = next(r for r in _char_tables(fs, mod)[1].rows if r["id"] == base_id)["sprite_id"]
    base = anm.parse(fs.read(sprites.sprite_vpath(fs, base_sprite, "EN")))
    rows = partmap.import_rows(a, folder)
    info = colorvariants.repartition_rows(a, base, rows, log=log, fs=fs)
    mod.write_file(vp, a.to_bytes())
    if N in load_own(mod):
        mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs", ownanim.with_id(a, N + 1).to_bytes())
    _save_parts(mod, N, info)
    keep = partmap_dir(mod, N)
    os.makedirs(keep, exist_ok=True)
    for f in os.listdir(folder):
        if f.startswith("parts_") and f.endswith(".png"):
            shutil.copy2(os.path.join(folder, f), os.path.join(keep, f))
    log(f"parts of anm{N:05d} rebuilt from the painted map ({folder})")
    return N


def parts_preview(fs, mod, slot):
    """poses of the outfit with every part in its legend colour"""
    from . import partmap
    N = outfit_sprite(fs, mod, slot)
    a = anm.load(mod.read_file(f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs"))
    motion = None if N in load_own(mod) else sprites.motion_block(fs, 1)
    return partmap.preview(a, motion)


def stabilize_outfit(fs, mod, slot, ref_slot, log=print):
    """Steady placement for an outfit made from unlabelled (DRPG) frames: its feet follow those of `ref_slot`
    (an outfit of the same character made from a labelled sheet) key by key -- see d5lib.stabilize.  Only
    pivots change; the sheets and the painted parts stay.  The full-colour source gets the same fix, so part
    edits later keep it."""
    from . import ownanim, stabilize
    N, R = outfit_sprite(fs, mod, slot), outfit_sprite(fs, mod, ref_slot)
    vp = f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs"
    a = anm.load(mod.read_file(vp))
    ref = sprites.preview_file(fs, anm.load(mod.read_file(f"Anime/ANM_HI_JP.dat/anm{R:05d}.lzs")))
    pa = sprites.preview_file(fs, a)
    if pa is not a:
        raise ValueError(f"anm{N:05d} is not an own-animation sprite")
    fixes = stabilize.corrections(a, ref, log=log)
    n = stabilize.apply(a, fixes)
    stand = stabilize.stand_like_idle(a)
    stabilize.apply_cells(a, stand)
    mod.write_file(vp, a.to_bytes())
    if N in load_own(mod):
        mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs", ownanim.with_id(a, N + 1).to_bytes())
    src = load_source(mod, N)
    if src is not None:
        if len(src.blocks[0].keys) == len(a.blocks[0].keys):
            stabilize.apply(src, fixes)
            stabilize.apply_cells(src, stand)
            save_source(mod, N, src)
        else:
            log(f"  source_{N}.anm has other animation tables: not changed")
    log(f"anm{N:05d}: {n} frames placed steadily (following anm{R:05d}), stand pose = idle frame in "
        f"{len(stand)} places")
    return n


def lock_idle(fs, mod, slot, log=print, ref_slot=None):
    """Idle loops of the outfit sprite with the feet exactly still (stabilize.lock_idle_feet), in the sprite, its
    companion and the full-colour source"""
    from . import ownanim, stabilize
    N = outfit_sprite(fs, mod, slot)
    vp = f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs"
    a = anm.load(mod.read_file(vp))
    fixes = stabilize.lock_idle_feet(sprites.preview_file(fs, a), log=log)
    stabilize.apply(a, fixes)
    if ref_slot is not None:
        R = outfit_sprite(fs, mod, ref_slot)
        ref = sprites.preview_file(fs, anm.load(mod.read_file(f"Anime/ANM_HI_JP.dat/anm{R:05d}.lzs")))
        ground = stabilize.idle_ground(sprites.preview_file(fs, a), ref, log=log)
        stabilize.apply(a, ground)
        fixes = {**fixes, **{k: fixes.get(k, 0) + v for k, v in ground.items()}}
    mod.write_file(vp, a.to_bytes())
    if N in load_own(mod):
        mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs", ownanim.with_id(a, N + 1).to_bytes())
    src = load_source(mod, N)
    if src is not None and len(src.blocks[0].keys) == len(a.blocks[0].keys):
        stabilize.apply(src, fixes)
        save_source(mod, N, src)
    return len(fixes)


# ------------------------------------------------------------------------------------------ list icons
# Every outfit gets its own colour id (= its slot) and its own small face in the character list.  The game picks
# the list icon with 0x1401a2460(category, colour id) -> texturedatabase id (48 px; the 64 px one is +817), and
# 0x14019fbc0 finds the texture of a texturedatabase id by fixed id ranges.  Outfit slots without one of the
# game's own cells (SMALL_FACE_IDS) get new texturedatabase rows after the last one, drawn into the free cells of
# wf_unique02_48px / _64px (512 x 128: 20 / 16 cells, the game uses 4): one hook returns an outfit colour's row,
# the other gives those rows the unique02 textures.
ICON_SECTION = b".d5fi"
ICON_PICK_VA = 0x1401A2460        # sub rsp, 0x28 / movsx r11, cx
ICON_PICK_ORIG = bytes.fromhex("4883ec284c0fbfd9")
ICON_RES_VA = 0x14019FBC0         # xor eax, eax / mov [rip+..], rax   (texture of a texturedatabase id)
ICON_RES_ORIG = bytes.fromhex("33c0488905b70be607")
ICON_RES_STRUCT = 0x148000780     # the resolver's result: texture pointer, +8 row index
ICON_TEX48 = 0x140AA04B0          # wf_unique02_48px texture (ids 10881-10885)
ICON_TEX64 = 0x140AA0520          # wf_unique02_64px texture (ids 11698-11702)
ICON_64 = 817                     # the 64 px row = 48 px row + 817 (the list adds it)
ICON_FILES = ("wf_unique02_48px.txf", "wf_unique02_64px.txf")
ICON_USED = 4                     # cells of those atlases the game itself uses
ICON_BLOCK = 2 * ICON_64          # texture rows come in blocks: 817 48 px rows, then their 817 64 px rows
TEX_MAX = 16384                   # largest texture side (D3D11)


def icon_atlas_size(count):
    """(width, height) of the enlarged list icon atlases for `count` icons: 1024 wide (the game's 512 x 128 stays top
    left), as tall as needed in steps of 128; wider when 16384 isn't tall enough"""
    for w in (1024, 2048, 4096, 8192, TEX_MAX):
        need = max(-(-(ICON_USED + count) // (w // size)) * size for size in (48, 64))
        h = max(1024, -(-need // 128) * 128)
        if h <= TEX_MAX:
            return w, h
    raise ValueError(f"{count} list icons don't fit a {TEX_MAX} x {TEX_MAX} texture")


def icon_rows(first, k):
    """texture rows (48 px, 64 px) of icon k: blocks of 817 + 817, since the list adds 817 for the 64 px row"""
    b, i = divmod(k, ICON_64)
    r = first + b * ICON_BLOCK + i
    return r, r + ICON_64


def _icon_src(table):
    """table [(colour id, 48 px row id)]"""
    nl = chr(10)
    rows = ", ".join(f"{c}, {t}" for c, t in table) + ", 0, 0"
    return nl.join([
        "    movzx eax, dx",
        "    lea r9, [rip + icons]",
        "icon_loop:",
        "    mov r10d, dword ptr [r9]",
        "    test r10d, r10d",
        "    je icon_none",
        "    cmp r10d, eax",
        "    je icon_hit",
        "    add r9, 8",
        "    jmp icon_loop",
        "icon_hit:",
        "    mov eax, dword ptr [r9 + 4]",
        "    ret",
        "icon_none:",
        "    sub rsp, 0x28",
        "    movsx r11, cx",
        f"    jmp {exemap.at(ICON_PICK_VA, 8)}",
        "    .align 4",
        "icons:",
        "    .long " + rows,
    ])


def _icon_res_src(first, count):
    """texture rows first .. (blocks of 817 48 px rows + 817 64 px rows) -> the enlarged unique02 textures"""
    nl = chr(10)
    S = ICON_RES_STRUCT
    last48, last64 = icon_rows(first, count - 1)
    return nl.join([
        "    xor eax, eax",
        "    mov qword ptr [rip + res_struct], rax",
        f"    cmp edx, {first}",
        "    jl res_back",
        f"    cmp edx, {last64}",
        "    jg res_back",
        # (edx - first) % 1634 < 817: a 48 px row, else a 64 px one; past the last icon of its kind: not ours
        "    push rdx",
        f"    lea eax, [rdx - {first}]",
        "    xor edx, edx",
        f"    mov r10d, {ICON_BLOCK}",
        "    div r10d",
        "    mov r10d, edx",
        "    pop rdx",
        f"    cmp r10d, {ICON_64}",
        "    jl res_48",
        f"    cmp edx, {last64}",
        "    jg res_back",
        "    mov rax, qword ptr [rip + res_tex64]",
        "    jmp res_set",
        "res_48:",
        f"    cmp edx, {last48}",
        "    jg res_back",
        "    mov rax, qword ptr [rip + res_tex48]",
        "res_set:",
        "    mov qword ptr [rip + res_struct], rax",
        "    lea eax, [rdx - 0x2710]",
        "    mov dword ptr [rip + res_index], eax",
        "    lea rax, [rip + res_struct]",
        "    ret",
        "res_back:",
        "    xor eax, eax",
        f"    jmp {exemap.at(ICON_RES_VA, len(ICON_RES_ORIG))}",
        # symbols after their use: keystone makes [rip + symbol] rip-relative
        f"res_struct = {S:#x}",
        f"res_index = {exemap.at(S, 8)}",
        f"res_tex48 = {ICON_TEX48:#x}",
        f"res_tex64 = {ICON_TEX64:#x}",
    ])


def _new_icons(ctx, slots, images):
    """New list icons for `slots` (no cell of their own in the game): texturedatabase rows + atlas cells.
    images: {slot: PIL face}.  -> ([(colour id, 48 px row id)], first new row id, count)"""
    from PIL import Image
    from . import txf
    tpath = "Database/Database_0.dat/texturedatabase.dat"
    tdb = database.load_table("texturedatabase.dat", ctx.get(tpath))
    first = max(r["id"] for r in tdb.rows) + 1
    skip = int(os.environ.get("D5_ICON_TEST") or 0)       # testing: icons start at position `skip`
    count = len(slots) + skip
    langs = [k[2:] for k in tdb.rows[0].keys() if k.startswith("x_")]
    rects = {}
    atlas_size = icon_atlas_size(count)
    W = atlas_size[0]
    pos = {slot: skip + k for k, slot in enumerate(slots)}
    for k, slot in enumerate(slots):
        cell = ICON_USED + pos[slot]
        r48, r64 = icon_rows(first, pos[slot])
        rects[r48] = (cell % (W // 48) * 48, cell // (W // 48) * 48, 48)
        rects[r64] = (cell % (W // 64) * 64, cell // (W // 64) * 64, 64)
    # rows up to the last 64 px one (the ones in between stay empty): the table is indexed by id - 10000
    for tid in range(first, icon_rows(first, count - 1)[1] + 1):
        row = tdb.new_row()
        row.set("id", tid)
        x, y, s = rects.get(tid, (0, 0, 0))
        for L in langs:
            for key, v in (("x", x), ("y", y), ("w", s), ("h", s), ("draw_w", s), ("draw_h", s)):
                if f"{key}_{L}" in row:
                    row.set(f"{key}_{L}", v)
        tdb.rows.append(row)
    ctx.put(tpath, tdb.to_bytes())
    for name, size in zip(ICON_FILES, (48, 64)):
        vp = f"{TEXTURES}/{name}"
        raw = ctx.get(vp)
        old = txf.to_image(raw).convert("RGBA")
        atlas = Image.new("RGBA", atlas_size, (0, 0, 0, 0))
        atlas.paste(old, (0, 0))
        for k, slot in enumerate(slots):
            img = images.get(slot)
            if img is None:
                continue
            x, y, s = rects[icon_rows(first, pos[slot])[1 if size == 64 else 0]]
            atlas.paste(Image.new("RGBA", (s, s), (0, 0, 0, 0)), (x, y))
            atlas.paste(img.resize((s, s), Image.LANCZOS), (x, y))
        ctx.put(vp, txf.from_image(atlas, raw))
    return [(slot, icon_rows(first, pos[slot])[0]) for slot in slots], first, count


def _small_face_image(ctx, colour):
    """the game's small (64 px) face of a colour id, or None"""
    from . import txf
    ids = small_face_ids(colour)
    if not ids:
        return None
    cell = _small_face_cell(ctx, ids[1])
    if not cell:
        return None
    x, y, w, h = cell[2]
    return txf.to_image(cell[1]).crop((x, y, x + w, y + h)).convert("RGBA")


def _declared_icon_cells(ctx, colour):
    """Small list-icon texture cells of a declared look's colour id -> (48 px row, 64 px row), or () .

    K2: at N >= 14560 the native `10835 + colour/10` derivation is meaningless, so the cell is ASSIGNED by the
    build, not derived.  `_finalize_outfits` collects one face picture per declared colour and hands it to the
    Kit's own new-icon path (`_install_icons` -> `_new_icons`, the mechanism list-icon-less low slots already
    use); `_install_icons` records the allocated row pair here, so a build can read back exactly which cell the
    look got (the art contract in d5lib/importers/drpg_art.py checks it has pixels)."""
    return tuple(getattr(ctx, "_icon_cells", {}).get(int(colour), ()))


def _outfit_icon_owners(ctx, pairs, rows, faces):
    """[(outfit key, [colour ids], image)] for every outfit without a game cell of its own.  faces: {key: path}"""
    from PIL import Image
    declared = set(int(k) for k in getattr(ctx, "_outfit_colours", {}))
    owners = []
    for a, b in pairs:
        a, b = int(a), int(b)
        if a >= 1000 and b < 1000:
            continue                 # legacy link
        if b in SMALL_FACE_IDS or (b not in rows):
            continue
        if b in declared:
            continue                 # K2: a declared look's icon cell is declared, not derived from its colour
        if b in faces:
            img = Image.open(faces[b]).convert("RGBA")
        elif a >= 1000:
            img = base_face_image(ctx.fs, a)
        else:
            img = _small_face_image(ctx, rows[a]["color_id"] if a in rows else a)
        colours = [b + j for j in range(GENERIC_COLOURS)] if a >= 1000 else [b]
        owners.append((b, colours, img))
    return owners


def _install_icons(ctx, exe, owners):
    """owners [(key, [colour ids], image)] (outfits, new characters) -> exe with the list icon hooks"""
    if not owners:
        return exe
    keys = [k for k, _, _ in owners]
    rows_of, first, count = _new_icons(ctx, keys, {k: img for k, _, img in owners})
    row_of = dict(rows_of)
    # K2: record the assigned list-icon cells per outfit key, so a declared look's cell can be read back
    cells = getattr(ctx, "_icon_cells", None)
    if cells is None:
        ctx._icon_cells = cells = {}
    for k, r48 in rows_of:
        cells[int(k)] = (int(r48), int(r48) + ICON_64)
    table = [(c, row_of[k]) for k, cs, _ in owners if k in row_of for c in cs]
    exe = exepatch.add_hook_section(exe, ICON_SECTION, [
        (ICON_PICK_VA, ICON_PICK_ORIG, _icon_src(table), 0xE9),
        (ICON_RES_VA, ICON_RES_ORIG, _icon_res_src(first, count), 0xE9)])
    w, h = icon_atlas_size(count)
    ctx.log(f"  {count} list icon(s) of their own (texture rows {first}+, atlases {w} x {h})")
    return exe


# ------------------------------------------------------------------------------------------ generic classes
# A generic class is a family of char.dat rows F .. F+5 (the ranks Fighter, Warrior ... Battle Master), all drawn
# by sprite F with one palette per rank (colour id = the row id), portraits anm 10000+F .. +9, faces 9017 anims
# F+j / 10000+F+j and a rank chain in JobRank.dat.  An outfit for it is a whole new family T .. T+5 laid out the
# same way with T = its sprite number N: the game finds every graphic by the same rules as for its own classes.
# In the Outfit menu a unit of rank F+k switches to T+k (one menu group per rank), and ranking up inside the
# outfit follows the copied JobRank chain.  outfits.json keeps it as the pair [F, T] (both >= 1000).
JOBRANK = "Database/Database_0.dat/JobRank.dat"
GENERIC_COLOURS = 10           # palettes / portraits / faces per generic family (6 ranks + extra colours)


def is_generic(cls):
    return int(cls) >= 1000


def generic_family(cls):
    return int(cls) // 10 * 10


def generic_tiers(rows, fam):
    """rank offsets k with a char.dat row fam + k"""
    return [k for k in range(10) if fam + k in rows]


def _jobrank_tables(fs, mod):
    van = database.load_table("JobRank.dat", fs.read(JOBRANK))
    ed = database.load_table("JobRank.dat", fs.read(JOBRANK))
    patch = mod.load_patch("db", "JobRank.dat.json")
    if patch:
        dbpatch.apply_patch(ed, patch)
    return van, ed


def _free_generic_family(fs, mod, chars, jobs):
    """a sprite number N (multiple of 10) usable as a whole generic family: char.dat / JobRank ids N .. N+9 and
    anm N .. N+2, 10000+N .. 10000+N+9 all free, in every mod"""
    used = sprites.used_sprite_numbers(fs)
    for f in (f for m in _all_mods(mod) for f in m.list_files()):
        n = f.split("/")[-1]
        if n.startswith("anm") and n[3:8].isdigit():
            used.add(int(n[3:8]))
    ids = {r["id"] for r in chars.rows} | {r["id"] for r in jobs.rows}
    from . import slots
    for m in _all_mods(mod):
        ids |= slots.used_dummy_ids(m) if m.folder != mod.folder else set()
        for a, b in load(m):
            ids.add(int(b))
    n = 9500
    while n + 10000 + GENERIC_COLOURS <= 32767:
        fam = set(range(n, n + 10))
        if not fam & ids and not {n, n + 1, n + 2} & used and \
                not set(range(n + 10000, n + 10000 + GENERIC_COLOURS)) & used:
            return n
        n += 10
    raise RuntimeError("no free sprite number for a generic outfit")


def create_drpg_class_outfit(fs, mod, base_id, uid, name, template, log=print, roots=None):
    """Disgaea RPG outfit of a character row at class id 1000 or more (a generic class family, or a unique an importer
    gave a class id such as D4 Ash 18160): the family is copied like create_generic_outfit (new family id T = sprite
    number N, one row per rank), and the sprite is the unit's drawings on the animation set of `template`, the game
    character whose learned poses it moves like (the same 'Moves like' as a character a mod adds).  The rows get the
    template's body fields (not its Overload or masteries) so the body fits the animations.  -> dict(slot, sprite, report)"""
    from . import colorvariants, drpg, drpgmap, ownanim
    if not template:
        raise ValueError(f"class {base_id} has no poses of its own that the kit has learned: choose which game "
                         f"character it moves like (template=...)")
    template = int(template)
    if not os.path.exists(drpgmap.own_map_path(template)):
        raise ValueError(f"character {template}'s poses are not mapped yet (drpgmap.learn_unique)")
    F = generic_family(base_id)
    van, ed = _char_tables(fs, mod)
    rows = {r["id"]: r for r in ed.rows}
    tiers = generic_tiers(rows, F)
    if not tiers or F not in rows:
        raise ValueError(f"class {base_id} not found")
    if any(int(rows[F + k]["body_type"]) == 1 for k in tiers):
        raise ValueError(f"{rows[F]['name_EN']} is a monster-type unit: a humanoid DRPG unit needs hybrid=... "
                         f"(d5lib.hybridanim)")
    trow = next((r for r in van.rows if r["id"] == template), None)
    if trow is None:
        raise ValueError(f"template character {template} not found")
    drpg.unit_sheets(uid, roots)
    jvan, jed = _jobrank_tables(fs, mod)
    T = N = _free_generic_family(fs, mod, ed, jed)
    for k in tiers:
        r = rows[F + k].copy()
        r.set("id", T + k)
        r.set("sprite_id", N)
        r.set("color_id", T + k)
        for f in HUMANOID_FIELDS:
            if f != "overload_id":
                r.set(f, trow[f])
        ed.rows.append(r)
    mod.save_patch("db", "char.dat.json", dbpatch.diff_table(van, ed))
    jrows = {r["id"]: r for r in jed.rows}
    for k in tiers:
        if F + k in jrows:
            r = jrows[F + k].copy()
            r.set("id", T + k)
            nxt = jrows[F + k]["next_id"]
            if nxt and generic_family(nxt) == F:
                r.set("next_id", T + nxt - F)
            jed.rows.append(r)
    mod.save_patch("db", "JobRank.dat.json", dbpatch.diff_table(jvan, jed))
    names = load_names(mod)
    names[T] = name
    save(mod, load(mod) + [[F, T]], names=names)
    log(f"outfit family {T}-{T + max(tiers)} (copy of {rows[F]['name_EN']}), DRPG unit {uid} on the poses of "
        f"character {template} -> sprite anm{N:05d}")
    try:
        motion = sprites.motion_block(fs, 1, log)
        base = anm.parse(fs.read(sprites.sprite_vpath(fs, template, "EN")))
        known = int(uid) in drpgmap.load_hands()
        out, rep = drpgmap.build(fs, uid, template, N, log=log, roots=roots, auto_hands=not known, specials=True)
        save_source(mod, N, out)
        _save_parts(mod, N, colorvariants.repartition(out, base, fs=fs))
        mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs", out.to_bytes())
        mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs", ownanim.with_id(out, N + 1).to_bytes())
        save(mod, load(mod), set(load_own(mod)) | {N, N + 1})
        icon = _resident_icon(fs, template + 2)
        if icon is not None:
            icon = repaint_stand_icon(pickle.loads(pickle.dumps(icon)), base, motion, out)
            icon.blocks[0].id = N + 2
            mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 2:05d}.lzs", icon.to_bytes())
        for k in tiers:                                 # each rank's portrait (colour id + 10000)
            _clone(fs, mod, template + 10000, N + 10000 + k)
        ex = drpg.unit_extras(uid, roots)
        if "icon" in ex:
            set_face(mod, T, ex["icon"], True)          # DRPG faces look right, the game's look left
        if "cutin" in ex:
            set_cutin(fs, mod, T, ex["cutin"], drpg=True)
    except BaseException:
        try:
            remove_outfit(fs, mod, T)
        except Exception:
            pass
        raise
    return {"slot": T, "sprite": N, "report": rep}


def create_generic_outfit(fs, mod, base_id, sheet_sequences=None, log=print, name=None):
    """Outfit for generic class family of `base_id` (any rank).  -> dict(slot = new family id, sprite)"""
    F = generic_family(base_id)
    van, ed = _char_tables(fs, mod)
    rows = {r["id"]: r for r in ed.rows}
    tiers = generic_tiers(rows, F)
    if not tiers:
        raise ValueError(f"class {base_id} not found")
    jvan, jed = _jobrank_tables(fs, mod)
    T = N = _free_generic_family(fs, mod, ed, jed)
    for k in tiers:
        r = rows[F + k].copy()
        r.set("id", T + k)
        r.set("sprite_id", N)
        r.set("color_id", T + k)
        ed.rows.append(r)
    mod.save_patch("db", "char.dat.json", dbpatch.diff_table(van, ed))
    jrows = {r["id"]: r for r in jed.rows}
    for k in tiers:
        if F + k in jrows:
            r = jrows[F + k].copy()
            r.set("id", T + k)
            nxt = jrows[F + k]["next_id"]
            if nxt and generic_family(nxt) == F:
                r.set("next_id", T + nxt - F)
            jed.rows.append(r)
    mod.save_patch("db", "JobRank.dat.json", dbpatch.diff_table(jvan, jed))
    log(f"outfit family {T}-{T + max(tiers)} (copy of {rows[F]['name_EN']}), sprite anm{N:05d}")
    names = load_names(mod)
    if name:
        names[T] = name
    save(mod, load(mod) + [[F, T]], names=names)
    try:
        if sheet_sequences:
            write_sheet_sprite(fs, mod, F, N, sheet_sequences, log)
        else:
            _clone(fs, mod, F, N)
            _clone(fs, mod, F + 1, N + 1)
        for j in range(GENERIC_COLOURS):
            _clone(fs, mod, F + 10000 + j, N + 10000 + j)
        icon = _resident_icon(fs, F + 2)
        if icon is not None:
            f = pickle.loads(pickle.dumps(icon))
            f.blocks[0].id = N + 2
            mod.write_file(f"Anime/ANM_HI_JP.dat/anm{N + 2:05d}.lzs", f.to_bytes())
    except BaseException:
        try:
            remove_outfit(fs, mod, T)
        except Exception:
            pass
        raise
    return {"slot": T, "sprite": N}


def _face_file(fs=None, fresh=False):
    """the game's face block 9017 as an AnmFile (cached).  fresh: read it from `fs` as it is NOW (an installed game's
    resident pack holds the imported characters' faces; the cache holds the clean game's block) and leave the cache alone"""
    path = os.path.join(sprites.CACHE_DIR, "face_block_9017.pickle")
    if not fresh and os.path.exists(path):
        with open(path, "rb") as f:
            return pickle.load(f)
    res = anm.parse(fs.read("Anime/ANM_HI_JP.dat/anm_resident.lzs"))
    b = next(x for x in res.blocks if x.id == 9017)
    tex = res.textures[b.tex_base:b.tex_base + len(b.texture_infos)]
    nb = pickle.loads(pickle.dumps(b))
    nb.tex_base = nb.pal_base = 0
    out = anm.AnmFile([nb], tex, [])
    if fresh:
        return out
    os.makedirs(os.path.dirname(path), exist_ok=True)   # a fresh kit has no cache/ yet
    with open(path, "wb") as f:
        pickle.dump(out, f)
    return out


def face_anim_ids(fs=None):
    return {a.id for a in _face_file(fs).blocks[0].animations}


def base_face_image(fs, colour, fresh=False):
    """the game's 204 px face picture of a colour id (status panel), or None.  fresh: see `_face_file`"""
    try:
        f = fresh if hasattr(fresh, "blocks") else _face_file(fs, fresh)      # fresh may also be an AnmFile already read
        items = anm.evaluate(f, ("id", 10000 + int(colour)), 0)
    except Exception:
        return None
    face = next((it for it in items if it.cell.w == 204), None)
    if face is None:
        return None
    c = face.cell
    return anm.texture_to_image(f, face.tex_global, 0).crop((c.x, c.y, c.x + c.w, c.y + c.h)).convert("RGBA")


# ------------------------------------------------------------------------------ moving a sprite to another number
def sprite_group(mod, N):
    """the files of the mod's own sprite N: N, its copy N+1, standing picture N+2, event-pose sheets (event_sheets.json)
    and portraits 10000 + N, 10001 + N -- {number: vpath} of those the mod has"""
    nums = {N, N + 1, N + 2, N + 10000, N + 10001}
    for slot, sheets in (mod.load_patch("outfits", "event_sheets.json") or {}).items():
        nums.update(int(v) for v in sheets.values() if N < int(v) < N + 10)
    out = {}
    for n in sorted(nums):
        vp = f"Anime/ANM_HI_JP.dat/anm{n:05d}.lzs"
        if mod.has_file(vp):
            out[n] = vp
    return out


def renumber_sprite(fs, mod, old, new, all_mods=None, log=print):
    """Move the mod's own sprite `old` (and its copy, standing picture, portraits, event sheets) to number `new`:
    the files (block ids inside renamed), every character row using it (any mod), the own-sprite list, colour parts,
    full-colour source, painted parts, weapon grips, event sheets and new-character records.  Saves refer to
    characters by id, never by sprite number: nothing in them changes."""
    import shutil
    group = sprite_group(mod, old)
    if old not in group:
        raise ValueError(f"{mod.id} has no sprite anm{old:05d}")
    slot_keyed = {int(s) + k for _, s in load(mod) for k in (2, 10000)}
    clash = sorted(n for n in group if n in slot_keyed and n not in (old, old + 1))
    if clash:
        raise ValueError(f"anm{clash[0]:05d} is also a file of an outfit slot: rebuild that outfit instead")
    d = new - old
    for n, vp in group.items():
        a = anm.load(mod.read_file(vp))
        for b in a.blocks:
            if b.id == n:
                b.id = n + d
        mod.write_file(f"Anime/ANM_HI_JP.dat/anm{n + d:05d}.lzs", a.to_bytes())
    for n, vp in group.items():
        if n + d not in group:
            mod.remove_file(vp)
    for m in (all_mods if all_mods is not None else _all_mods(mod)):
        p = m.load_patch("db", "char.dat.json")
        if not p:
            continue
        hit = False
        for r in list(p.get("added") or []) + list((p.get("rows") or {}).values()):
            if isinstance(r, dict) and int(r.get("sprite_id", -1)) == old:
                r["sprite_id"] = new
                hit = True
        if hit:
            m.save_patch("db", "char.dat.json", p)
    data = _data(mod)
    if data.get("own_sprites"):
        data["own_sprites"] = [int(x) + d if int(x) in group else int(x) for x in data["own_sprites"]]
        mod.save_patch("outfits", "outfits.json", data)
    sheets = mod.load_patch("outfits", "event_sheets.json")
    if sheets:
        for s_ in sheets.values():
            for k, v in list(s_.items()):
                if int(v) in group:
                    s_[k] = int(v) + d
        mod.save_patch("outfits", "event_sheets.json", sheets)
    rec = mod.load_patch("outfits", "drpg_character.json")
    if rec and int(rec.get("sprite", -1)) == old:
        rec["sprite"] = new
        mod.save_patch("outfits", "drpg_character.json", rec)
    for a_, b_ in ((parts_path(mod, old), parts_path(mod, new)), (partmap_dir(mod, old), partmap_dir(mod, new))):
        if os.path.exists(a_):
            shutil.move(a_, b_)
    if os.path.exists(source_path(mod, old)):
        src = anm.load(source_path(mod, old))
        for b in src.blocks:
            if b.id == old:
                b.id = new
        save_source(mod, new, src)
        os.remove(source_path(mod, old))
    from . import grips
    for n in (old, old + 1):
        p = mod.load_patch(grips.HANDLER, f"{n}.json")
        if p is not None:
            mod.save_patch(grips.HANDLER, f"{n + d}.json", p)
            mod.save_patch(grips.HANDLER, f"{n}.json", None)
    if log:
        log(f"{mod.id}: sprite anm{old:05d} -> anm{new:05d} ({len(group)} files)")
    return group


# ------------------------------------------------------------------------------------------ moving outfits to another mod
class OutfitMoveError(ValueError):
    """a move that is refused before anything changed; `problems` says why, one line each"""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("Cannot move: " + "; ".join(self.problems))


# the per-outfit keys of outfits.json that are dicts keyed by slot (save() filters these by the slots in `pairs`)
_SLOT_KEYS = ("names", "colours", "bodies", "portraits", "icons", "own_fields")
_MOVE_PATCHES = (("db", "char.dat.json"), ("db", "JobRank.dat.json"), ("outfits", "outfits.json"),
                 ("outfits", "event_sheets.json"), ("outfits", "drpg_units.json"))


def _defined_ids(mod):
    """ids the mod itself defines: {"skill": set (magic.dat), "evility": set (Skill.dat), "overload": set}"""
    from . import skills as skills_mod

    def added(name):
        out = set()
        for r in (mod.load_patch("db", f"{name}.json") or {}).get("added") or []:
            try:
                out.add(int(r["id"]))
            except (KeyError, TypeError, ValueError):
                pass
        return out
    out = {"skill": added("magic.dat"), "evility": added("Skill.dat"), "overload": added("OverlordSkill.dat")}
    for k in ((mod.load_patch("skills", "skills.json") or {}).get("skills") or {}):
        try:
            k = int(k)
        except (TypeError, ValueError):
            continue
        if skills_mod.is_ovl_key(k):
            out["overload"].add(k - skills_mod.OVL_KEY)
        else:
            out["skill"].add(k)
    return out


def _own_id_clashes(groups, defined):
    """[(kind, id)] an outfit's own_fields name that the source mod itself defines"""
    hits = []
    sk = (groups.get("skills") or {})
    for f, v in sk.items():
        if f.endswith("_skill") and int(v) in defined["skill"]:
            hits.append(("skill", int(v)))
    for f, v in (groups.get("evilities") or {}).items():
        if int(v) and int(v) in defined["evility"]:
            hits.append(("evility", int(v)))
    ov = (groups.get("overload") or {}).get("overload_id")
    if ov is not None and int(ov) in defined["overload"]:
        hits.append(("overload", int(ov)))
    return hits


def _listdir(path):
    return os.listdir(path) if os.path.isdir(path) else []


def _outfit_patch_paths(mod, slot, arts, portraits):
    """the files / folders under patches/ that belong to one outfit and exist in `mod`: relative paths"""
    out = []
    for rel in [f"outfits/face_{slot}.png", f"characters/face_{slot}.png"] + \
            [x for n in sorted(arts) for x in (f"outfits/parts_{n}.json", f"outfits/source_{n}.anm",
                                               f"outfits/partmap_{n}", f"grips/{n}.json", f"grips/{n + 1}.json")]:
        if os.path.exists(os.path.join(mod.patches_dir, *rel.split("/"))):
            out.append(rel)
    for d in ("outfits", "characters"):
        for fn in sorted(_listdir(os.path.join(mod.patches_dir, d))):
            for pn in portraits:
                if fn.startswith((f"portrait_{pn}.", f"portrait_mask_{pn}.")):
                    out.append(f"{d}/{fn}")
    return out


def _anm_nums(vpaths):
    return {int(v[-9:-4]) for v in vpaths}


def _outfit_info(fs, mod, slot, sprites_of, colours, sheets):
    """everything one outfit of `mod` consists of (see move_outfits)"""
    N = sprites_of.get(slot)
    family = is_generic(slot) and slot not in colours
    arts = {N} if N else set()
    if slot in colours:
        arts.add(colours[slot])
    vps = []
    if N:
        vps += outfit_anm_files(slot, N, family)
    sheet = {k: int(v) for k, v in (sheets.get(str(slot)) or {}).items()}
    vps += [f"Anime/ANM_HI_JP.dat/anm{v:05d}.lzs" for v in sorted(set(sheet.values()))]
    portraits = set()
    if N:
        portraits |= set(range(N + 10000, N + 10000 + (GENERIC_COLOURS if family else 2)))
    portraits.add(slot + 10000)
    for a in arts:
        portraits |= {a + 10000, a + 10001}
    return {"slot": slot, "N": N, "family": family, "arts": arts,
            "ids": set(range(slot, slot + 10)) if family else {slot},
            "files": [v for v in dict.fromkeys(vps) if mod.has_file(v)],
            "paths": _outfit_patch_paths(mod, slot, arts, portraits),
            "sheet": sheet}


def plan_move(fs, src, dst, slots):
    """Work out what moving outfit `slots` from mod `src` to mod `dst` carries (dst None: a new, empty mod).
    -> list of dicts (one per outfit: slot, pair, N, family, ids, files, paths, sheet, uids, rec).
    Raises OutfitMoveError, changing nothing, when the move would clash or is out of scope."""
    slots = [int(s) for s in slots]
    problems = []
    if dst is not None and dst.folder == src.folder:
        raise OutfitMoveError(["the target is the source mod"])
    if not slots:
        raise OutfitMoveError(["no outfit selected"])
    pairs = load(src)
    have = {int(p[1]): [int(p[0]), int(p[1])] for p in pairs}
    for s in slots:
        if s not in have:
            problems.append(f"{s} is not an outfit of '{src.name}'")
    if problems:
        raise OutfitMoveError(problems)
    data = _data(src)
    colours, bodies = load_colours(src), load_bodies(src)
    sprites_of = outfit_sprites(fs, src)
    sheets = src.load_patch("outfits", "event_sheets.json") or {}
    infos = {s: _outfit_info(fs, src, s, sprites_of, colours, sheets) for s in have}
    # a sprite another outfit (staying behind) also uses cannot move: it would break that outfit
    staying = [s for s in have if s not in slots]
    for s in slots:
        mine = infos[s]
        for o in staying:
            other = infos[o]
            common = (mine["arts"] & other["arts"]) | (_anm_nums(mine["files"]) & _anm_nums(other["files"]))
            if common and (mine["N"] or other["N"]):
                problems.append(f"outfit {s} shares sprite art {sorted(common)[0]} with outfit {o}, which stays in "
                                f"'{src.name}': move them together")
    # skill / overload ids the source mod itself defines are not carried (out of scope)
    defined = _defined_ids(src)
    own = load_own_fields(src)
    for s in slots:
        for kind, i in _own_id_clashes(own.get(s) or {}, defined):
            problems.append(f"outfit {s} uses {kind} id {i}, which '{src.name}' defines itself "
                            f"(moving that is not supported)")
    own_voice = set(load_own_voice(src))
    if own_voice & set(slots) and _listdir(os.path.join(src.patches_dir, "voices")):
        problems.append(f"outfit {sorted(own_voice & set(slots))[0]} has its own voice and '{src.name}' holds voice "
                        f"files (they are not moved)")
    uids = {str(k): int(v) for k, v in (src.load_patch("outfits", "drpg_units.json") or {}).items()}
    plans = []
    for s in slots:
        info = infos[s]
        key = str(s)
        rec = {k: (data.get(k) or {}).get(key) for k in _SLOT_KEYS}
        info.update(pair=have[s], uids={u: v for u, v in uids.items() if v == s}, rec=rec,
                    own_voice=s in own_voice, hidden=s in {int(h) for h in data.get("hide") or []},
                    own_sprites=[n for n in load_own(src) if info["N"] and n in (info["N"], info["N"] + 1)])
        plans.append(info)
    if dst is not None:
        problems += _move_clashes(fs, dst, plans)
    if problems:
        raise OutfitMoveError(problems)
    return plans


def _move_clashes(fs, dst, plans):
    """what in `dst` is already where the moved outfits would go"""
    out = []
    dpairs = load(dst)
    taken_slots = {int(b) for _, b in dpairs}
    _, ded = _char_tables(fs, dst)
    dvan = database.load_table("char.dat", fs.read(CHAR))
    van_rows = {r["id"]: r for r in dvan.rows}
    changed = {r["id"] for r in ded.rows if r["id"] not in van_rows or r.to_dict() != van_rows[r["id"]].to_dict()}
    dsprites = {r["sprite_id"] for r in ded.rows if r["id"] in {int(b) for _, b in dpairs}}
    dcolours, dsheets = load_colours(dst), dst.load_patch("outfits", "event_sheets.json") or {}
    dunits = dst.load_patch("outfits", "drpg_units.json") or {}
    dicons = {int(x) for v in (_data(dst).get("icons") or {}).values() for x in v}
    d_own = set(load_own(dst))
    jvan, jed = _jobrank_tables(fs, dst)
    jchanged = {r["id"] for r in jed.rows} - {r["id"] for r in jvan.rows}
    for p in plans:
        s = p["slot"]
        if s in taken_slots:
            out.append(f"'{dst.name}' already has an outfit in slot {s}")
        if p["ids"] & changed:
            out.append(f"'{dst.name}' already changes character row {sorted(p['ids'] & changed)[0]}")
        if p["family"] and p["ids"] & jchanged:
            out.append(f"'{dst.name}' already has JobRank row {sorted(p['ids'] & jchanged)[0]}")
        if p["N"] and p["N"] in dsprites:
            out.append(f"'{dst.name}' already has an outfit on sprite {p['N']}")
        if p["N"] and p["N"] in dcolours.values() and s not in dcolours:
            out.append(f"'{dst.name}' already declares art {p['N']}")
        if set(p["own_sprites"]) & d_own:
            out.append(f"'{dst.name}' already lists own sprite {sorted(set(p['own_sprites']) & d_own)[0]}")
        for v in p["files"]:
            if dst.has_file(v):
                out.append(f"'{dst.name}' already has the file {v.split('/')[-1]}")
        for rel in p["paths"]:
            if os.path.exists(os.path.join(dst.patches_dir, *rel.split("/"))):
                out.append(f"'{dst.name}' already has patches/{rel}")
        if str(s) in dsheets:
            out.append(f"'{dst.name}' already has event-pose sheets for slot {s}")
        for u in p["uids"]:
            if u in dunits:
                out.append(f"'{dst.name}' already maps Disgaea RPG unit {u}")
        icons = p["rec"].get("icons")
        if icons and {int(x) for x in icons} & dicons:
            out.append(f"'{dst.name}' already uses the list-icon cell of outfit {s}")
    return list(dict.fromkeys(out))


def _merge_slot_json(dst, plans, extra_sheets, extra_units):
    """add the moved outfits' records to dst's outfits.json / event_sheets.json / drpg_units.json"""
    data = dict(_data(dst))
    data["pairs"] = [list(map(int, p)) for p in load(dst)] + [p["pair"] for p in plans]
    for k in _SLOT_KEYS:
        d = dict(data.get(k) or {})
        for p in plans:
            if p["rec"].get(k) is not None:
                d[str(p["slot"])] = p["rec"][k]
        if d:
            data[k] = d
    voice = sorted({int(x) for x in data.get("own_voice") or []} | {p["slot"] for p in plans if p["own_voice"]})
    if voice:
        data["own_voice"] = voice
    own = sorted({int(x) for x in data.get("own_sprites") or []} | {n for p in plans for n in p["own_sprites"]})
    if own:
        data["own_sprites"] = own
    hide = sorted({int(x) for x in data.get("hide") or []} | {p["slot"] for p in plans if p["hidden"]})
    if hide:
        data["hide"] = hide
    dst.save_patch("outfits", "outfits.json", data)
    if extra_sheets:
        dst.save_patch("outfits", "event_sheets.json",
                       dict(dst.load_patch("outfits", "event_sheets.json") or {}, **extra_sheets))
    if extra_units:
        dst.save_patch("outfits", "drpg_units.json",
                       dict(dst.load_patch("outfits", "drpg_units.json") or {}, **extra_units))


def _copy_rows(fs, src, dst, plans, name, tables):
    """rows of char.dat / JobRank.dat of the moved outfits, from src's table into dst's (vanilla + its own diff)"""
    sv, sed = tables(fs, src)
    dv, ded = tables(fs, dst)
    ids = set().union(*[p["ids"] for p in plans]) if name == "char.dat" else \
        set().union(*[p["ids"] for p in plans if p["family"]]) if plans else set()
    for r in sed.rows:
        if r["id"] in ids:
            put_row(ded, r.copy())
    d = dbpatch.diff_table(dv, ded)
    dst.save_patch("db", f"{name}.json", None if dbpatch.is_empty(d) else d)


def _row_dicts(table, ids):
    return {r["id"]: dbpatch._row_values(r) for r in table.rows if r["id"] in ids}


def move_outfits(fs, src_mod, dst_mod, slots, log=print):
    """Move outfits `slots` of mod `src_mod` into mod `dst_mod`, slots and sprite numbers unchanged.

    What one outfit carries: its pair and outfits.json records (name, declared colour / body / portrait mode / list
    icon cells, own voice flag, own values, own sprites, hidden flag), its char.dat row (a generic family: all ten rows
    and its JobRank rows), its anm files (sprite N, N+1, standing picture N+2, portraits, slot-keyed files, event-pose
    sheets), face pictures, painter / colour-part / source files, painted part maps, weapon grips, cut-in portrait
    settings, event-pose sheet records and Disgaea RPG unit records.  The target gets the Outfit System requirement.

    All or nothing: everything is copied into the target and checked first (the target is put back as it was if
    that fails); only then are the outfits removed from the source.  Refuses (OutfitMoveError, nothing changed) when
    the target already has any of the slots / sprites / files, when a sprite is shared with an outfit that stays, or
    when an outfit uses skill / overload ids the source mod itself defines.  -> the plans of the moved outfits"""
    import shutil
    slots = [int(s) for s in slots]
    plans = plan_move(fs, src_mod, dst_mod, slots)
    # --- copy into the target
    saved, created = {}, []

    def snap(path):
        if path not in saved:
            saved[path] = open(path, "rb").read() if os.path.isfile(path) else None
    for h, n in _MOVE_PATCHES:
        snap(dst_mod.patch_path(h, n))
    snap(os.path.join(dst_mod.folder, "mod.json"))
    try:
        seen = set()                                       # outfits that share a sprite share its files
        for p in plans:
            for vp in p["files"]:
                if vp in seen:
                    continue
                seen.add(vp)
                created.append(dst_mod.file_path(vp))
                dst_mod.write_file(vp, src_mod.read_file(vp))
            for rel in p["paths"]:
                if rel in seen:
                    continue
                seen.add(rel)
                a = os.path.join(src_mod.patches_dir, *rel.split("/"))
                b = os.path.join(dst_mod.patches_dir, *rel.split("/"))
                os.makedirs(os.path.dirname(b), exist_ok=True)
                created.append(b)
                if os.path.isdir(a):
                    shutil.copytree(a, b)
                else:
                    shutil.copy2(a, b)
        _copy_rows(fs, src_mod, dst_mod, plans, "char.dat", _char_tables)
        if any(p["family"] for p in plans):
            _copy_rows(fs, src_mod, dst_mod, plans, "JobRank.dat", _jobrank_tables)
        _merge_slot_json(dst_mod, plans, {str(p["slot"]): p["sheet"] for p in plans if p["sheet"]},
                         {u: v for p in plans for u, v in p["uids"].items()})
        save(dst_mod, load(dst_mod))                       # normalises the records, adds the Outfit System requirement
        _verify_move(fs, src_mod, dst_mod, plans)
    except BaseException:
        for path in created:
            if os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
            elif os.path.exists(path):
                os.remove(path)
        for path, raw in saved.items():
            if raw is None:
                if os.path.exists(path):
                    os.remove(path)
            else:
                with open(path, "wb") as f:
                    f.write(raw)
        raise
    # --- the target is complete: take the outfits out of the source
    for p in plans:
        remove_outfit(fs, src_mod, p["slot"])
    for p in plans:
        for vp in p["files"]:
            src_mod.remove_file(vp)
        for rel in p["paths"]:
            a = os.path.join(src_mod.patches_dir, *rel.split("/"))
            if os.path.isdir(a):
                shutil.rmtree(a, ignore_errors=True)
            elif os.path.exists(a):
                os.remove(a)
    moved = {p["slot"] for p in plans}
    data = dict(_data(src_mod))
    if data.get("hide"):
        data["hide"] = [h for h in data["hide"] if int(h) not in moved]
        if not data["hide"]:
            data.pop("hide")
        src_mod.save_patch("outfits", "outfits.json", data or None)
    sheets = src_mod.load_patch("outfits", "event_sheets.json")
    if sheets:
        src_mod.save_patch("outfits", "event_sheets.json", {k: v for k, v in sheets.items() if int(k) not in moved})
    units = src_mod.load_patch("outfits", "drpg_units.json")
    if units:
        src_mod.save_patch("outfits", "drpg_units.json", {k: v for k, v in units.items() if int(v) not in moved})
    for p in plans:
        log(f"  outfit {p['slot']}: moved to '{dst_mod.name}' ({len(p['files'])} sprite file(s), "
            f"{len(p['paths'])} other file(s), {len(p['ids'])} character row(s))")
    return plans


def _verify_move(fs, src, dst, plans):
    """the target holds every piece (bytes equal to the source's); raises RuntimeError otherwise"""
    import filecmp
    bad = []
    _, sed = _char_tables(fs, src)
    _, ded = _char_tables(fs, dst)
    dpairs = {(int(a), int(b)) for a, b in load(dst)}
    names, cols = load_names(dst), load_colours(dst)
    for p in plans:
        s = p["slot"]
        if tuple(p["pair"]) not in dpairs:
            bad.append(f"pair of {s}")
        if p["rec"].get("names") and names.get(s) != p["rec"]["names"]:
            bad.append(f"name of {s}")
        if p["rec"].get("colours") is not None and cols.get(s) != int(p["rec"]["colours"]):
            bad.append(f"colour of {s}")
        if _row_dicts(sed, p["ids"]) != _row_dicts(ded, p["ids"]):
            bad.append(f"character row(s) of {s}")
        for vp in p["files"]:
            if not dst.has_file(vp) or dst.read_file(vp) != src.read_file(vp):
                bad.append(vp.split("/")[-1])
        for rel in p["paths"]:
            a = os.path.join(src.patches_dir, *rel.split("/"))
            b = os.path.join(dst.patches_dir, *rel.split("/"))
            if os.path.isdir(a):
                if not os.path.isdir(b) or sorted(os.listdir(a)) != sorted(os.listdir(b)):
                    bad.append(rel)
            elif not os.path.isfile(b) or not filecmp.cmp(a, b, shallow=False):
                bad.append(rel)
    if bad:
        raise RuntimeError("the target mod does not hold everything after copying (" + ", ".join(bad[:8]) +
                           "); nothing was removed from the source")
