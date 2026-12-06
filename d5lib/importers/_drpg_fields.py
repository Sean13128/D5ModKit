"""DRPGFIELDS1: the Disgaea RPG character's own values on the Core / Sample packs (importer option ``drpg_fields``).

Until now every Core / Sample pack kept the donor's (vanilla Seraphina) values; SRCFID2-DRPG measured 146 of 146 packs.
With ``drpg_fields='source'`` the build writes what the source master (`masters/character`, read through the verified
prepared folder, never UnityPy) holds, and labels each field in ``mod.json`` ``source_import.field_labels`` /
``adaptations``:

========================  =========================================  ============
field                     value                                      label
========================  =========================================  ============
base_HP ATK DEF INT RES   STATORACLE1 A2 (``statfidelity.drpg_map``)  rule (scaled)
base_SPD                  A2, scaled on its own                      rule (scaled)
base_SP, base_HIT, apt_*  the donor's (no RPG equivalent)            donor
res_fire/ice/wind/star    attr_fire/water/wind/star, same % scale    source-exact
kind_gender               ``gender`` (1 male, 2 female)              source-exact
mastery_<weapon>          weapon_mastery_rank_1..9 through RANK_TO_D5 rule
mastery_armor             the donor's (no RPG armour mastery)        donor
immunity_flags            the donor's (percent chances, no D5 rule)  donor
name_JP                   ``name`` (the Japanese name)               source-exact
========================  =========================================  ============

Reused, not re-derived: ``statfidelity.drpg_map`` / ``drpg_medians`` (STATORACLE1 A2, kept by Sean 2026-11-18, applied to
the 164 outfits by DRPGOWN1) and ``statfidelity.drpg_res_map`` (DRPGOWN1's resistance copy).
"""
from __future__ import annotations

import json

from .. import statfidelity as sf

OPTION = 'drpg_fields'
SOURCE = 'source'

# RPG weapon type i (weapon_mastery_rank_i) -> D5 char.dat field (drpg-class-registry.json; STATORACLE1 / SRCFID2 audit)
WEAPON_FIELDS = ('mastery_sword', 'mastery_fist', 'mastery_spear', 'mastery_bow', 'mastery_gun', 'mastery_axe',
                 'mastery_staff', 'mastery_monster_phys', 'mastery_monster_mag')

# RULE (DRPGFIELDS1): the RPG rank 0..10 -> the D5 mastery value, the value D5 itself gives most often to the RPG twin
# of the same character.  Measured over the 26 characters that exist in both games (drpg_outfit_catalog twins) x the 7
# weapon types with a D5 field, 182 pairs: rank 1 5, 2 5, 3 10, 4 10, 5 15, 6 15, 7 20, 8 20, 9 20, 10 25 (the modal D5
# value of each rank; D5 uses 0, 5, 10, 15, 20, 25).  Rank 0 is no aptitude: 0.  Evidence and the exact-match rate:
# ``tools/drpg_source_audit.py --mastery-evidence``.
RANK_TO_D5 = {0: 0, 1: 5, 2: 5, 3: 10, 4: 10, 5: 15, 6: 15, 7: 20, 8: 20, 9: 20, 10: 25}

LABELS = {
    'stats': 'rule: STATORACLE1 A2 source-profile mapping (statfidelity.drpg_map; Sean kept A2 2026-11-18): HP ATK DEF INT RES SPD '
             'from the source level-1 values relative to the RPG cast median, five-stat total kept at the donor tier; '
             'SP, HIT and aptitudes donor',
    'resistances': 'source-exact: attr_fire / attr_water / attr_wind / attr_star -> res_fire / res_ice / res_wind / res_star '
                   '(same percent scale)',
    'kind_gender': 'source-exact: character.gender (1 male, 2 female)',
    'mastery': 'rule: weapon_mastery_rank_1..9 through RANK_TO_D5 (rank 0 0, 1-2 5, 3-4 10, 5-6 15, 7-9 20, 10 25: the value D5 '
               'gives most often to the RPG twin of the same character, 182 pairs); mastery_armor donor',
    'immunity_flags': 'donor: the source holds four percent chances (resist_poison/paralyze/sleep/forget), D5 a bit mask; '
                      'no conversion rule',
    'name_JP': 'source-exact: character.name (the Japanese name; every character is in the D5 Japanese text columns)',
    'aptitudes': 'donor: no RPG equivalent',
    'sp_hit': 'donor: no RPG equivalent',
}


def enabled(options):
    return (options or {}).get(OPTION) == SOURCE


def master_rows(data):
    """{character id: master row} of the verified prepared folder's ``masters/character.json``"""
    return {int(r['id']): r for r in json.loads(data.read('masters/character.json'))}


def mastery_values(row):
    """{D5 mastery field: value} for the nine RPG weapon types of a master row"""
    return {f: RANK_TO_D5[max(0, min(10, int(row[f'weapon_mastery_rank_{i}'])))]
            for i, f in enumerate(WEAPON_FIELDS, 1)}


def row_values(row):
    """everything one master row sets on a D5 char row apart from the A2 stats"""
    out = dict(sf.drpg_res_map(row))
    out.update(mastery_values(row))
    if int(row['gender']) in (1, 2):
        out['kind_gender'] = int(row['gender'])
    out['name_JP'] = row['name']
    return out


def apply(mod_dir, base_id, master, notes):
    """Write the source values into every char row of the pack (base and costume rows are one character).  Returns the
    ``{field group: label}`` the pack declares (the A2 stats are written by ``_drpg_build.apply_source_stats``)."""
    from pathlib import Path
    row = master.get(int(base_id))
    path = Path(mod_dir) / 'patches/db/char.dat.json'
    if row is None or not path.is_file():
        notes.append(f'Source fields: donor (no RPG master row {base_id})')
        return {}
    vals = row_values(row)
    patch = json.loads(path.read_text(encoding='utf-8'))
    for r in patch.get('added') or []:
        r.update(vals)
    path.write_text(json.dumps(patch, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    notes.append('Source fields (DRPGFIELDS1): resistances %s, kind_gender %s, weapon mastery %s, name_JP from the source'
                 % ({k: vals[k] for k in ('res_fire', 'res_ice', 'res_wind', 'res_star')}, vals.get('kind_gender', 'donor'),
                    {k[8:]: v for k, v in mastery_values(row).items() if v}))
    labels = {k: LABELS[k] for k in ('resistances', 'mastery', 'name_JP')}
    if 'kind_gender' in vals:
        labels['kind_gender'] = LABELS['kind_gender']
    return labels


def own_skill_names(mod_dir, base_id):
    """The Japanese name on the pack's own magic.dat rows (class A of the DRPGSKILL1 overlay).  Returns the row ids set."""
    from pathlib import Path
    from . import drpg_skills
    path = Path(mod_dir) / 'patches/db/magic.dat.json'
    if not path.is_file():
        return []
    jp = {int(s['d5_id']): s['name_jp'] for s in drpg_skills.own(base_id) if s['cls'] == 'A' and s.get('name_jp')}
    doc = json.loads(path.read_text(encoding='utf-8'))
    done = []
    for r in doc.get('added') or []:
        if int(r['id']) in jp:
            r['name_JP'] = jp[int(r['id'])]
            done.append(int(r['id']))
    if done:
        path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    return done


def declare(mod, labels, stats_label, own_rows, idle=None):
    """mod.json ``source_import.field_labels`` + ``adaptations``: each field named with its label and evidence"""
    si = mod.meta.setdefault('source_import', {})
    full = dict(labels)
    full['stats'] = LABELS['stats'] if stats_label == 'scaled' else 'donor'
    full['aptitudes'] = LABELS['aptitudes']
    full['sp_hit'] = LABELS['sp_hit']
    full['immunity_flags'] = LABELS['immunity_flags']
    if own_rows:
        full['own_skill_name_JP'] = 'source-exact: charactercommand -> command.name (Japanese skill name) on own magic.dat rows ' \
                                    + str(sorted(own_rows))
    if idle is not None:
        full['idle_clock'] = idle
    si['field_labels'] = full
    si['adaptations'] = [f'{k}: {v}' for k, v in full.items()]
    mod.save_meta()
    return full


# ------------------------------------------------------------------------------------------------ idle clock
IDLE_MANIFEST = 'rpg-idle-timings.json'


def stage_idle_sources(idle_dir, uids, root):
    """Copy the exported source idle clocks (``tools/drpg_idle_export.py``: ``rpg-idle-timings.json`` + one picture folder
    per unit) of this pack's looks into the pack's asset root, where ``rpgidle.source_for`` finds them.  Only listed units
    are copied; a look with no export keeps the donor clock (labelled)."""
    from pathlib import Path
    import shutil
    idle_dir = Path(idle_dir)
    doc = json.loads((idle_dir / IDLE_MANIFEST).read_text(encoding='utf-8'))
    units = {str(u): v for u, v in doc['units'].items() if int(u) in {int(x) for x in uids}}
    if not units:
        return []
    dest = Path(root) / 'rpg-idle-sources'
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for u in units:
        shutil.copytree(idle_dir / u, dest / u)
    (dest / IDLE_MANIFEST).write_text(json.dumps({'units': units}, indent=1), encoding='utf-8')
    return sorted(units, key=int)


def lenient_idle(events, allow_shape=False):
    """Make ``rpgidle.repair_sprite`` report instead of raise, and refuse to change a bank's shape.

    * a look whose body geometry the idle tool does not support (it fails by design) keeps the donor clock;
    * the tool appends the source's wait drawings when the bank lacks them, which adds texture pages (Virunga 3 -> 5,
      Melodia's look 15130 3 -> 8).  A bank-shape change is the hire-wheel freeze class and Sean's decision
      (the `replacement_wheel` gate refuses it), so unless ``allow_shape`` the repair is dropped, the donor clock kept
      and the would-be shape recorded.
    Every outcome is appended to ``events`` -> the receipt and the idle_clock label."""
    from .. import rpgidle
    if getattr(rpgidle.repair_sprite, '_drpgfields', False):
        events.clear()
        rpgidle.repair_sprite._events = events
        rpgidle.repair_sprite._allow = allow_shape
        return
    original = rpgidle.repair_sprite

    def repair(before, unit):
        ev = repair._events
        try:
            out, audit = original(before, unit)
        except Exception as exc:            # noqa: BLE001  (the tool's explicit refusals are ValueError / AssertionError)
            ev.append(dict(unit=unit.get('name'), applied=False, reason=f'{type(exc).__name__}: {exc}'))
            return before, dict(error=f'{type(exc).__name__}: {exc}', applied=False)
        was = (len(before.textures), len(before.palettes))
        now = (len(out.textures), len(out.palettes))
        if was != now and not repair._allow:
            ev.append(dict(unit=unit.get('name'), applied=False, shape_change=dict(textures=[was[0], now[0]], palettes=[was[1], now[1]]),
                           reason=f'bank shape would change: textures {was[0]}->{now[0]}, palettes {was[1]}->{now[1]} '
                                  '(hire-wheel freeze class: Sean decides); donor clock kept'))
            return before, dict(applied=False, shape_change=True)
        ev.append(dict(unit=unit.get('name'), applied=True, shape_change=None if was == now else dict(textures=[was[0], now[0]], palettes=[was[1], now[1]]),
                       clocks={v: unit['facings'][v]['duration_ticks60'] for v in ('front', 'back')}))
        return out, audit
    repair._drpgfields = True
    repair._events = events
    repair._allow = allow_shape
    rpgidle.repair_sprite = repair


def idle_label(events, options):
    """the idle_clock field label of the pack, from what the idle tool did for its looks"""
    if not (options or {}).get('drpg_idle_sources'):
        return None
    done = [e for e in events if e['applied']]
    bad = [e for e in events if not e['applied']]
    if not events:
        return ('donor: no exported source idle clock for this pack\'s looks (a monster-route body has no 6001 / 6007 idle '
                'animations, or the look is a twin of a vanilla unit)')
    lab = (f'source-exact: the source front_wait / back_wait AnimationClip (pose order, switch ticks, loop length) on '
           f'{len(done)} look(s) through rpgidle.repair_sprite (docs/RPG_IDLE_TIMING.md)') if done else \
        'donor: the source idle clock was not applied to any look of this pack'
    if bad:
        lab += '; donor clock kept on ' + ', '.join(f"{e['unit']} ({e['reason'][:90]})" for e in bad)
    return lab


# ------------------------------------------------------------------------------------------------ gate
def gate(char_rows, master, base_id, tag=''):
    """(ok, why): every char row of the pack carries the values ``row_values`` derives from the master row"""
    row = master.get(int(base_id))
    if row is None:
        return True, 'no RPG master row; donor'
    want = row_values(row)
    def got(r, k):      # DRPGTEXT1: the playtest tag after name_JP is "by rule", compared with the tag stripped
        v = r.get(k)
        return v[:-len(tag) - 3] if k == 'name_JP' and tag and isinstance(v, str) and v.endswith(f' ({tag})') else v
    bad = [f'{r["id"]}.{k}={r.get(k)!r} want {v!r}' for r in char_rows for k, v in want.items() if got(r, k) != v]
    return (not bad), '; '.join(bad[:3])
