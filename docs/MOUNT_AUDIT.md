# Weapon mount audit (`tools/mount_audit.py`)

Where a built pack holds each weapon, compared with the source game it was imported from (MOUNTAUDIT1, 2026-12-19).
Read-only, no game process.  Report and gate, in the shape of `d1c_motion_audit.py` / `d4_motion_audit.py` /
`dd2_motion_audit.py`.

```
python tools/mount_audit.py d4  MODS_DIR [--only PACK,..] [--gate] [--pictures] [--families] [--json OUT] [--selftest]
python tools/mount_audit.py dd2 MODS_DIR ...      # needs the prepared DD2 source (D5_SOURCE_DIR) and the Forge readers (D5_DD2_FORGE)
python tools/mount_audit.py d1c MODS_DIR ...      # needs the prepared D1C source
```

`--d5-root` is a clean Disgaea 5 copy (default: `Disgaea Source/Disgaea 5 Complete (Steam 803600)`); only `--pictures` and
`--families` read it.  `--allow-param` lets the gate accept differences that are only the model-motion parameter;
`--max-tip PX` also gates the picture measure.  Python API: `audit_pack`, `audit_views`, `gate`, `mount_states`,
`picture_rows`, `family_table`, `nudge`, `gate_dd2_pack` (the DD2 importer's gate `source_mounts`).

## What a mount is

A humanoid's weapon is not part of its picture.  Each motion has attachment nodes: **11 sword, 12 spear, 13 bow, 14 gun,
15 axe, 16 staff** (slot A, the hand), **111-116** the same in slot B (second hand), **10** a special mount, **17** a
seventh (`docs/WEAPON_GRIPS.md`).  The engine draws the equipped weapon's own model on the node, the model's origin on
the node's origin, turned and mirrored with the node.  Two key fields matter:

* the **flag high byte**: 1 shows the weapon from that key on, 2 hides it;
* the **param**: the motion of the *weapon model's file* to play (1, 11, 21, 31, 101, 111, 211 ...).  It is not a motion of
  the character's bank.  Disgaea 5's own humanoid block (anm_resident block 1) has 1,753 show keys on mount nodes and
  53 of them name a model motion that is not a bank motion (201, 211, 111 ...).

All three source games use the same node ids; D4, DD2 and D1C even use Disgaea 5's weapon-model numbering (3100 sword,
3200 spear, 3300 bow, 3400 gun, 3500 axe, 3600 staff; D1C blocks 9201 ... 9701).

## Measure 1: the mount

For every motion of the pack with a source twin (D4 and DD2: the same id; D1C: `d1crig.D5_TO_D1C`) and every mount node,
at every key time of either side and the midpoint between neighbouring times: the world matrix (position, rotation,
mirror), shown / hidden, and the model-motion param.  Both sides are evaluated through the stubs the game plays
(1001 -> the body's own 6001, with the clock starting at the spawn key), node root+1 and its children only.  A state is
equal when both sides hide the node, or position <= 0.5 px, rotation <= 1 degree, same mirror, same shown state, same
param (a source key whose param index is past the end of its table names no param: nothing to compare).  A source motion with mounts that the pack does not hold is `missing` (D4, DD2; D1C's source-only motions are not
shipped by design).  Sides: D4 source = body block, then shared block anm00001 (as `d4_motion_audit`); DD2 = the body's
block, then anm00001 block 0, pivots swapped as `hybrid()` does; D1C = `d1c_motion_audit.combined`.

## Measure 2: where the weapon picture lands (`--pictures`)

Per weapon type, for every state where the source shows the node: the source's own model of the type (D4 / DD2 file
3x00, D1C block 9x01) played on the motion the source key names, on the source mount, against Disgaea 5's base model of
the type on the pack's mount and the motion the pack key names.  Reported in body space as distances between the two
pictures' grip (the node origin), hilt (the end of the picture's long axis nearer the grip), tip, the angle between the
long axes, and where the grip sits along the picture.  The ends of a picture cut symmetrically about its grip (a bow) are
interchangeable.  A state where one model lacks the named motion (the game plays the file's first motion instead) is
counted as `fallback` and left out of the maxima.

Limit: the base model of a type is one item among many (item.dat `weapon_anm`), and the two games' base bow, gun and
axe are different items.  A tip error there says the two base items are cut differently, not that the mount is wrong.
`--families` therefore also compares the **median picture centre relative to the grip** over every model of a type in
the source game and in Disgaea 5, per model motion.  Measured 2026-12-19 on the three sources: the medians agree within
3 px for every type and motion (D4 spear motion 1: 8 px), so none of the games uses a different grip convention from
Disgaea 5, and a per-type grip correction has no basis in the data.

## Gate and negative control

`--gate` exits 1 when any pack has a non-equal state in measure 1, a pack cannot be read, or the game has no pack.
`--selftest` is the negative control: the first audited pack with one shown mount track moved by 3 px must fail
(`nudge()` makes the copy; `tests/test_mount_audit.py` also does 1 px, rotation, param and shown/hidden mutations).
The DD2 importer runs the measure as gate `source_mounts` on every humanoid it builds with option `dd2_source_mounts`.

## Format facts learned

* A mount node's 0x100 key is a weapon show flag, not an attachment spawn.  `dd2source.drop_unresolved_attachments`
  cleared every 0x100 cell-less key whose param was not a bank motion, so a DD2 humanoid pack lost the show key of its
  sword / spear / bow / axe / staff / 17 mounts in 83 shared motions (10001, 10011, 11011 ... 14087: the weapon-skill
  motions).  Position, rotation, flip and param were already the source's.  Fixed behind `dd2_source_mounts`
  (`--no-dd2-source-mounts` = the old clear).
* A source key may name a param index one past the end of the params table (D4 and DD2 shared block, 14087 node 116,
  index 12567 of 12567).  The merged pack appends the body's params after the shared ones, so the same index reads the
  body's first param (11).  One key; the source's own reading of it is unknown, so the audit does not compare a param the
  source does not have.
* D1C rig packs carry D5's resident motions, so the audit finds D5's own differences from D1C: motions 1111/1117 (D5's
  weapon variant of 1101/1107, which `D5_TO_D1C` also maps to D1C 1091/1097) show and place the weapon where D1C's
  1091 does not; 1131/1137 (lift) have slot-B mounts D1C's 2671/2677 lacks; param differences in 2047, 2057, 3017, 1007.
