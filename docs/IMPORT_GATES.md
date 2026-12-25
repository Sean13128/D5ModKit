# Import gates and what they taught us (2026-11)

Every importer (`tools/import_game.py d4|d1c|dd2|drpg`) runs the gates in `d5lib/importcore.py` on each pack it
builds. A pack that fails a gate is built but reported as not installable. This page lists the gates added in
November 2026 and the game fact behind each one. Format facts live in the format docs (`ANM.md`, `DATABASE.md`);
this page is about ids, slots and skills.

## A merge must not make a donor's dead child reference live (`ownanim.merge_live_child_gate`, DRPGOUTFIT1, 2026-11-29)

The game plays an anonymous node's cell-less 0x100 key as a child actor looked up in the actor's own record and draws
nothing when the target id is absent (decomp `anm_actor_select_motion` 0x1402f4ba0: falls back to the empty motion 0;
DRPGCHILD1). Eight vanilla donor banks (anm00520/521/670/671/780/781/790/791, node 6007 -> 1001) carry such a dead
reference. `ownanim._merge` puts the donor's own animations into one block with the shared motion set, whose stub 1001
exists, so the reference became live and the back idle drew a second, front-facing body (DRPG_Outfits_Etna 30 banks,
Almaz 4). `_merge` now clears the 0x100 flag of every anonymous child start whose target is not an animation of the donor
(`neutralize_dangling_children`; a reference that resolves in its own bank is untouched, named nodes are bindings and
are untouched) and then runs `merge_live_child_gate`, which raises ValueError when a donor reference that dangled in the
donor resolves in the merged block. `_merge(..., neutralize_children=False)` is the old behaviour and fails the gate on
those eight donors. Run over all 2006 vanilla banks as donors: exactly those eight. Tests `tests/test_ownanim_dangling_child.py`.

## A caster copy draws only if the bank it binds holds the motions (`importcore.copy_bank_gate`, COPYBANK1, 2026-12-06)

A script's `6410 dest, 1256` / `11256` (modes 0 and 1, "copy the caster") calls `unit_copy_appearance` (0x14014a220): the
copy requests `char row sprite id + k` (`unit_set_appearance` 0x14014ea10), with k = the last digit of the caster's bound anm
id when that digit is 1 or 2 and the id is below 3000, else 0. Native layout: a base id ends in 0 (k = 0, or the +1 companion
for ids above 2000), the +1 bank is a reduced companion, the +2 bank is a small standing picture no copy plays a motion on.
An imported unique whose art id ends in 1 or 2 breaks that: **Prinny Kurtis (art 922) binds the copy to anm924 and Maderas
(862) to anm864, three-animation stubs (0, 1, 7)**, so the copy stood on screen and drew nothing (TWINFIX15LIVE, measured
live: 20231 Electron Explosion, 20232 Final Arm; predicted: Maderas 29104 / 29105).

The gate (`d5lib/copybank.py`) resolves, for every learn-list skill and normal-attack event of a char row whose copy binds
another bank than the caster's own, the copies the kit's simulator makes (4 facings x 5 `$60730` branches), the motions
(`6510` pose m -> animations m*10+1 / m*10+7) and exact animations (`6500`) they play, and fails when one is absent from
the copy's bank while the caster's bank holds it. A motion absent from both is `skill_motion_gate`'s business; copies of
the target or of units the script did not copy are not decidable offline. Offline report: `tools/check_copy_banks.py MODS`.
Measured on the 292 installed packs: 97 rows have copy offset 1 or 2, 7 of them bind another bank than the caster's
own, 2 fail (Kurtis, Maderas). Rows with an art id of 3000 or more (407) bind the main bank B, a superset of the B + 1
bank the caster binds in all 405 shipped pairs. Tests `tests/test_copybank.py`.

**Fix (COPYBANK2, 2026-12-06): re-lease, not a bigger bank.** Both art ids move to a window whose base ends in 6, so a copy
binds the base bank (offset 0): Kurtis 922 -> **586** (`d4-leases.json` `physical_supersedes`, `d4-unique-commands.json`,
`unique_art_leases.json`), Maderas 862 -> **886** (`d1c-roster.json`). The two windows were the art leases of
D1C_Unique_3000 (586) and D1C_Unique_2910 (886), packs Sean descoped for good on 2026-11-22
(`Research/class-registry/IMPORT-EXCLUSIONS.json`); their art leases are released (`art_released` in the roster, `released`
in `unique_art_leases.json`) and keep their identity / help / quest / slot claims. 922-924 and 862-864 are released, not
handed on. A bank is a pure re-id: the banks, face and cut-in of the new numbers equal the old ones byte for byte except the
u16 block id at byte 36. Tests: `tests/test_copybank2.py`.

## Used ids across importers (`UsedIds`, `tools/check_used_ids.py`)

A pack claims ids in several tables (char, charPersonal, magic, evility, Quest ids, quest progress slots, sprite
numbers, string rows). The gate checks each claim against three sources:

1. the original game's tables (a clean backup, never the modded install);
2. every importer's lease file (`d5lib/importers/*-leases.json`, `data/unique_art_leases.json`);
3. the mods that are installed (`D5_INSTALLED_MODS`, `offlinepaths.installed_mods_root()`).

Rules that came out of real collisions:

- **Installed keeps its ids; the uninstalled side moves.** Renumbering an installed pack breaks saves.
- **Ids handed out per run are not leases.** The first Disgaea RPG build gave out quest ids from "next free" on
  every run; 110 of 146 packs then collided with D1C and DD2 packs installed in between. Quest id, quest slot and
  help rows are now pinned per base character in `drpg-leases.json`.
- **A lease check against a holding folder is not a check against the game.** Point the gate at what is installed.
- **Test packs are claims too.** A leftover test bank in an installed folder replaced another character's body;
  remove test packs before the next install.
- Sprite numbers below 2000 are scarce: count what is left before leasing a low window.

## Quest progress slots and saves (`tools/save_quest_slots.py`)

`Quest.dat` `sort_order` is the quest's progress slot in the save: three bytes per slot (completed, accepted,
seen), 0x400 slots (`d5lib/savegame.py`, `dbpatch.check_quest_slots`). Two consequences:

- A slot must stay with one quest whatever is installed, or a save shows one quest's progress on another.
- **A slot can be dirty in a player's save** from an older mod that used it. A new recruit quest on such a slot
  shows as already seen, accepted or done. `save_quest_slots.py SAVEDATA_COPY --out dirty-slots.json` lists the
  slots that are not all-zero in any save; the DRPG lease allocator takes the file (`--dirty-slots`) and never
  hands those slots out. Run it on a backup copy of the saves. Importers never open saves themselves.

### The Quest Shop board only lists slots below the row count (QBOARD1, 2026-11-10)

The board builder (`FUN_1407ec450`) walks `Quest.dat` rows in id order, stops at the first id >= 2000, and only
looks at progress slots 0 .. row count - 1. A recruit quest on a higher slot is never listed. The installer keeps
high slots listed by adding hidden rows (`dbpatch.check_quest_slots`: own id as prerequisite, so never offered).
Their id pool was 1900-1999; with 161 mods the table needed 112 and quests on slots 709-711 and 761-781 vanished
from the board. The pool is now 1490-1999 (510 ids; 1024 slots - 516 vanilla rows = 508 is the most ever needed),
so **new shop quest ids must stay below 1490**. When no unscanned slot is left, a hidden row shares the highest
real quest's slot: the board takes the first row on a slot, which is the real quest.

Other rules of the builder (source-read): a quest is skipped when its slot is completed or is one of the 10
accepted quests; it is listed when its prerequisites are completed, its story flags are set and `min_level` is
at most the highest army level; a slot already marked seen skips the prerequisite and flag tests (another reason
dirty slots matter). No reward check, no randomness. The builder stops at 1000 candidates; the display array
holds 512 entries with no bounds check, so keep the listed total well under 512.

## Skills on imported uniques (`unique_skill_gate`, `skill_motion_gate`)

- **A unique that learns nothing is recruitable but not playable.** `unique_skill_gate` fails a `D1C_Unique_N` or
  `D4_Unique_N` with `learn_count` 0 unless the reviewed source map (`d5lib/sourcemaps/d1c.json`, `d4.json`)
  says the source game gives it no skills (`no_source_skills`) or none has a D5 twin (`donor_only`).
- Each mapped skill carries its `basis`: same name, another reviewed map, same mechanics, or donor. A donor
  pairing is an approximation and is labelled as one.
- **A mapped skill must be playable by the body.** `skill_motion_gate` (`tools/check_skill_motions.py`, built on
  `d5lib/choreo.py`) resolves the caster motions of every learn-list skill and fails when the unit's battle bank
  lacks one, unless vanilla D5 runs the same skill with that motion absent for the same body type ("fallback",
  counted in the message). Pairing by name alone produced skills whose caster pose did not exist.
- `nativeimports.ability_sourcemap(game)` refuses a source map without `skills` and `evilities` keys, so a
  unique-skill map cannot be used as an ability map by accident.

## Monster bodies need a resident placeholder (`resident_placeholder_gate`)

See `ANM.md` section 5a. Short form: while a monster's body bank loads, the game binds sprite number N+2, and it
only finds that number in the always-loaded animation pack. A monster unique whose N+2 is a loose file is
invisible and the game freezes when it is hit. The installer adds the block (Cryswar's design); the gate fails
any monster-kind pack without one.

"Monster-kind" is the char row's `body_type` 1 (row+0x386, read by `unit_set_appearance` 0x14014ea10), not only
a registry unique declared `kind: "monster"`. NODRAW2 (2026-11-10): the 37 DRPG monster-template uniques (Beatrice
743/16730, Hanako, Suisen, Colossal Prinny...) and a few monster-body costume rows are plain `char.dat.json` rows;
neither the installer nor the gate looked at them, so their N+2 stayed loose and real recruits drew no body. Both
now also take every added row with `body_type` 1: the installer when the build ships anm N+2 loose
(`newclasses.char_monster_sprites`), the gate when the pack ships body bank N. A memory class swap onto a
humanoid army unit does not reproduce the failure, so survey invisible bodies on quest-recruited units.

## A low-row character needs a face template (`face_template_gate`, SMALLFIX1)

The status-panel portrait is a face animation the installer clones from a template (`outfits._finalize_characters`).
It learns the template from `patches/characters/unique.json` (`template_colour`), or from a row whose colour id differs
from its id. A low row (id < 1000) whose sprite id and colour id both equal its id and that has no declaration looks
"already faced" to `newchars.find()`: no animation is cloned and the portrait is blank in game (Shark King 931 and
Xenolith 941, found live 2026-11-10; the installed resident face block 9017 lacked 931/10931 and 941/10941).
`nativeimports.build_entry` now writes the declaration for the legacy low shape too; the gate fails a pack without it.

## DRPG class titles (`class_title`, SMALLFIX1)

Every DRPG pack used to write the group label "Disgaea RPG" into the title fields the status panel prints under the
name. `importers/drpg-titles.json` holds the character's own title (JP characterclassname at the base rarity; English
documented on the Disgaea RPG Wiki where it exists (DRPGTITLE2, below), otherwise a labelled provisional translation;
Disgaea RPG Global is not a source, JP supersedes it); `drpg_titles.gate` fails a pack
whose rows do not carry it. Two characters (60019, 60025) have no source title and keep the label, named in the table.

DRPGTITLE2 (rework 2026-11-19): every entry says whether its English is documented. `en_kind` "community" (9
characters) cites the Disgaea RPG Wiki (Fandom) character page in `en_source` by URL, revision, author and the
rendered star-rarity title; the title-name template (`Template:Enum/JP/Titles`) supplies the string, and the archived
Global master is cited beside it as corroboration where the two agree. Seven pair verbatim (the JP string we ship is
the JP character row's `class_name_N` and the same column has the English); two (20009, 20010) have no JP class-name
columns, so the wiki's own rarity-slot assignment is the pairing evidence. The archived Global master is not a
source (the project reads JP; Global is not used), so no row is sourced from it alone. Where the two documented names
disagree (55 Noel "Yuletide Mage" vs "Holy Night Mage", 20011 Tink "Boy-Turned-Frog" vs "Frog the Former Cute Boy")
the title stays provisional. The other 135 stay `en_kind` "provisional" and name the reason: no row in the archived
Global master snapshot (81), its Global class-name columns are empty (34), a different title set (18), or the
documented-name conflict (2). `drpg_titles.apply` rewrites every row, so a staged pack can be re-titled in place
without a rebuild.

## A body must draw on its idle motions (`idle_drawable_gate`, NODRAW1)

Every sprite bank (N and N+1) a mod ships for a char row must hold animations 1001 and 1007, and the first frame of
each (shared-pose stubs shown) must put an opaque pixel on screen. The game selects the idle motion by id and falls
back to the bank's first animation, the empty id 0, when the id is missing (`anm_actor_select_motion` 0x1402f4ba0);
the tile then shows a shadow and a HP bar only. Swept over all 302 installed D4/D1C/DD2/DRPG packs on 2026-11-10 it
flags none, including the 11 packs SURVEY1 saw empty: their banks are sound, so the gate guards the importer output
and does not explain those 11 (see `NODRAW1-REPORT.md`).

## Palette counts must fit the game's buffer (`palette_count_gate`, WRITEWATCH1, 2026-11-21)

A bank's PaletteInfo rows carry a colour count that the attack set-up copies, unclamped, into a 256-colour buffer. D2's big-endian
count read as 0x01000000 in D5 and overran it on any attack (details in `docs/ANM.md` section 10). The gate fails a bank with any row count
outside 1..256; `d2anm.d5_palette_counts` is the importer fix. The software write-watch (`watch` command, `d5lib/wwatch.py`) found the
writer; it is off unless armed through the remote pipe.

## Required motions (`required_motion_gate`, SHARKBANK1, 2026-11-21)

A shipped main bank must hold the motion ids that all clean-game banks of its body kind hold (`d5lib/data/required_motions.json`,
written by `tools/required_motions.py`). It is a guard, not the Shark Dragon explanation (that was the palette count above).

## Class names carry the source game (CLASSTAG1, 2026-11-21)

Generic classes built by `nativeimports.build_entry` are named `<name> (D1C)` / `<name> (DD2)` (`class_display_name`), like D4's
`(D4)`, so two source games' Gargoyle or Masked Hero do not double in the recruit list. Uniques are not tagged.

## The game draws node root+1 (`render_root_gate`, BACKVIEW1)

The game builds an animation's picture from node `root+1` and its children; the root is only the control track and
its own `child`/`next` links are never followed (`anm_actor_build_render_root` 0x1402f5450). Every native animation
(all 5,484 in `anm_resident`) has `root.child == -1`, `root.next == root+1` and no siblings at `root+1`. The gate
fails a pack when, at some key time, the game model (`anm.evaluate(game=True)`) draws other parts than the kit's
walk (`anm.render_root_mismatches`). PT1030ANIM's wheel stubs broke it: in game 1001 played the back idle and 1007
drew nothing (Kojiro/Chief/Garatea/Baltis seen from behind). Repair: `ownanim.fix_render_roots`. 2026-11-10 sweep:
52 of 319 installed folders failed (26 D4, 20 D1C HURTSLOT1 hit motions, 6 DRPG); see `BACKVIEW1-REPORT.md`.

ASAGI4P2 (2026-11-19): `ownanim.assemble` (the monster/DRPG atlas build) now ends with `fix_render_roots`. The monster
template's roots link the drawing through `next`, so a fresh rebuild of Creator Asagi (look 20055) had 76 + 53 animations
that the game draws differently; `game_truth` `body: render root` failed on INSTALL1119A run 1 (the installed bank had the
BACKVIEW1 sweep's repair, the rebuild did not). A no-op for banks already laid out natively.

## D1 Complete humanoids are D5 humanoids: the source rig (D1CRIG1, 2026-11-23)

Format facts (D1C Switch v0 `start.dat[98]`, D1C decomp, D5 Steam build; offline):
- D1C draws an HD humanoid with D5's ANM module. The character ids `FUN_7100046000` lists (1-9, 1002-1999, 2410,
  2700, 2907-2915, 3060, 3150, 3160, 3180, 3500, 5590) bind the owner to shared **block 1** with binding key 1 -> the
  body; any other HD character plays its body block's own motions (monsters). `FUN_7100045a70` = 0 draws classic
  sprites instead (Dark Cannon 2300-2302; our packs draw them on Laharl's HD body 10, which D1C never does).
- Block 1 is D5's `anm_resident` block 1 renumbered: its 124 cells are D5's rectangles, and 93 of its 105 motions equal
  a D5 resident motion key for key (`d1crig.D5_TO_D1C`: 1501 = 2001, 2511 = 3001, 2671 = the lift hold 1131 ...).
  A body supplies only textures, palettes and 0/6001/6007 (some bodies also 7001-7031). Its pages fill D5's sheet
  layout except cells 1, 3, 105-108 (empty) and 124 (page 8, absent).
- So D5's resident motions draw a D1C body exactly as D1C does. The motion audit below measures 0 differing pixels at
  every key of all 59 twinned motions for body 1140, with every motion on one feet line.

What the importer does (`--d1c-rig auto`, the default): a block-1 humanoid whose body fills the layout is built by
`d5lib/d1crig.build_bank`. That is ANIMALL2's merger (`tools/animall2_tracks.build`, with D4CELL1's off-page rule)
run on D5's block: the 135 resident motions are copied, the body's own animations appended, and the body's pages
and palettes kept byte for byte (palettes padded to 10 with copies of palette 0). Missing 7001-7031 are held on the
stand. The bank stays an own-animation sprite (`own_sprites`, the same exe path as every kit sprite). N+1 is the
same bank; N+2 is the builder's standing picture. A rig bank skips three passes: grounding, the HURTSLOT1 remap and
the BLANKKEYS1 hold. Those passes repair a flattened bank (held reaction pages, resampled blank keys, a donor pivot);
the reasons do not hold for D5's own motions. `ownanim.banner_layout` leaves a bank alone when its own stand already
draws the banner rectangles (`d1crig.standard_banner`), which a rig bank does. `--d1c-rig off` keeps the flattened
path (`d1cart.poses` + `ownanim.build`) for comparison; `on` fails an entry the rig cannot build.

Gates:
- The bank's page count is the body's (Scout: 4 pages, against 2 flattened). The importer records the change in
  `mod.json` `source_import.shape_changes`, and `wheel_gate` / `_wheel_freeze` compare the bank with that
  declaration (equality, page sizes too; `importcore.declared_shapes`).
- The declaration is not an approval. A rig pack needs the owner's go-ahead and a live Hire-wheel check before
  install: WHEELMEM1 found that image objects grow the wheel's resident set. Vanilla humanoid banks carry 6 pages
  + 10 palettes; a rig bank carries 4-6 + 10.
- `hurt_slots` reads n/a for a rig bank.
- The new gate `source_motions` (rig packs only) requires every motion with a D1C twin to equal the source at every
  key.

Audit: `tools/d1c_motion_audit.py MODS [--gate]` renders each D1C pack's battle bank against the D1C source playback
at every source key time. Per motion it reports an origin class (source / offset / held / stand / differs /
no-source / missing / blank), the percent of drawn pixels that differ, the feet-line offset and the cycle length.

Rank titles: class ranks take the character table's title column (Scout, Surveyor, Ranger, Strider, Geo Master,
Lord for 1140-1145), not the name column ("Strider 2" ...). Grounding: a rig bank has one feet origin, so the two
humanoid classes need none. The monster class (Vampire 11930) is still off its source line (stand 25 px, walk and
idle 36 px high). `standground.align_to_source` is not the fix there: it lands the stand (-3 px) but pushes walk and
idle 33 px low, because one shared shift cannot fit motions whose donor tracks hold the body at different heights.

## Build hygiene

- D1C builds are serial (a lock in `importers/d1c.py`): two builds at once overwrote each other's state.
- Compare reasons are not acceptance: measure the built bank against the source body.
- `tools/drpg_batch_check.py` is valid only before the first batch of a set is installed; after that the batch's
  own rows read as "not free". From the second batch on, use `check_used_ids.py`.

## Runtime: input guard (`[debug] input_guard`, `d5lib/native/d5auto.c`)

The game reads pads in the background (XInput and DirectInput) and a hidden window still receives keys, so a
player's controller or typing reached the game during automated runs. With `remote=1` the runtime core drops real
keyboard, mouse and pad input; pipe input is unaffected. `state` reports `input_guard`, `guard_kb` and
`guard_pad` (counts of dropped events). Check `input_guard 1` after boot before sending any input.

## Disgaea RPG own skills (`own_skills`, DRPGSKILL1)

`d5lib/importers/drpg_skills.py` applies `drpg-skill-overlay.json` (built by `tools/build_drpg_skill_overlay.py`
from the JP client's `command` / `charactercommand` / `charactermagiccommand` masters; restage without art with
`tools/stage_drpg_skills.py`). Format facts learned:

* The RPG has no map. A command effect's target is one enemy, all enemies, one ally, all allies or self
  (`effect_targets` 1-5); there is no range, area, cooldown or charge gauge. Cost is SP (`sp_min`, falling to
  `sp_max_50`). `relational_param` 2 = ATK-based, 4 = INT-based. `charactercommand.lv` is a character level
  (1 / 50 / 200); `charactermagiccommand.weapon_mastery_lv` is a weapon mastery level (4, 9, 15, 22, 30, 40).
* D5 reads a damage or heal skill's power as `effectN_value + power_lv[level] - 100`, and a support / debuff
  row's (formula 5 / 6) as `power_lv[level]` alone; other added effects use `effectN_value` as written
  (`FUN_1401D7A20`, `FUN_1401D78E0`). So an own damage row sets `effect1_value = source percent - 100` and keeps
  `power_lv1 = 100`.
* Learned skills live in the unit record by id (`+0xCC0`, 16-byte entries, at most 512; `unit_stats_skills_grant`
  0x140160B00) and are found by a binary search of magic.dat by id (`unit_stats_skills_magic_row`). Row position
  does not matter, unlike learned evilities. A learn list only grants: removing a link never removes a skill a
  saved unit already holds.
* Own rows are ids 17000 + 4 * lease position + n (band 17000-17599 in the ownership manifest). The overlay stores
  no game row: per own skill the stand-in's id, the sha256 of the stand-in's vanilla row, and the fields that differ.

The gate fails when a pack's rows, choreography links or learn list are not the overlay's, when a link resolves to
no magic.dat row, when a value leaves its field width, or (stage tool, with `skillmotions.Survey`) when a caster
motion is missing from any body of the pack. Decisions `M1` (weapon-mastery spells at character level = mastery
level) and `C1` (drop the costume looks' D5 lookalikes) are off.

## D1C skill-scene poses in the humanoid rig bank (`d1c_scene_poses`, D1CPOSES1, 2026-11-28)

A D1C skill scene plays a caster pose by family: `6a f` shows motion 10 f + 1 (front) / 10 f + 7 (back) of the
bound block (D1C-ANM-03 script path), carried as D5 `cmd_6510 a, f`. D1C's shared block 1 holds 109 motions; the
rig bank is D5's resident block 1 (135 motions), and the two numberings agree only for the ids in
`d1crig.D5_TO_D1C` that map to themselves. Measured on the source (start.dat[98] block 1):

- 23 front/back pairs are D1C-only (2071, 2101-2181, 2511-2577, 2611, 2631-2677): the weapon-attack and scene
  poses. Seven held special attacks (Gordon, Jennifer, Jn:Revamp, Vesuvius) used families 207, 215, 216, 218, 251,
  254, 261, 263 from this set.
- 11 pairs exist in both with different motions: D1C 1501 / 1601 / 1091 are D5 2001 / 4001 / 1101 key for key (play
  the twin's family); D1C 1071, 2001-2061 have no D5 twin (copied under families 900.., ids 9001..).
- 5001 / 5007 are stubs showing the body's own 5001 / 5007 (nested key on node 1); left out, the rig bank holds D5
  resident motions under those ids.

`d1crig.scene_plan` decides this per bank and `add_scene_poses` copies the animations (each one's contiguous node
range in source order; cells matched by value to the D5 resident cells already in the bank, one appended; transform,
pivot, colour and param tables appended whole). The importer does it for every rig bank (option `d1c_scene_poses`,
default on; `--no-d1c-scene-poses` is the old bank). `mod.json source_import.d1c_rig` records `scene_poses` (bank
ids added), `scene_pose_source` (the D1C id behind a remapped id) and `scene_family_map` (D1C family -> D5 family),
which the D1C scene builder passes to `d1cscene.Lowering(family_map=...)`. Bank shape (pages, palettes) is unchanged;
no existing animation or table row moves. `tools/d1c_scene_poses.py` applies the same step to an already built pack.

Gate: `tools/d1c_motion_audit.py` compares every scene pose with the D1C block-1 motion it came from (on the body's
art) and fails the pack when one is not `source`. Not verified natively: D5 playing animation ids 9001.. from an
own-sprite bank (the lookup is by id; no live run yet).

## D1 Complete monsters are D5 monster banks: the monster source rig (D1CMONRIG1, 2026-11-26)

A D1C HD monster (`d1crig.hd_owner` true, `d1crig.humanoid_on_block1` false: class 11930 Vampire and 27 uniques on
21 body blocks) carries its own motion set in its body block. The file format is D5's; the action numbers are not (see
"What a D1C monster motion number means" below). Format facts:

* The body block (SUBDATA.DAT `start.dat[98]`) is a Disgaea 5 ANM block byte for byte: `anm.parse` -> `to_bytes`
  gives 0 differing bytes on all 21 bodies, and the source reader's evaluator plays the re-serialised bank like the
  source for 912 of 912 motions. No track conversion is needed: the body is the bank.
* D1C's monster state table (source reader `motions.json`): state 0 idle 1001, 1 1011, 2 1021, 3 1031, 4 1501,
  5 hurt 1061, 6 attack 1071, 7 1081, 8 1091, 9 1051, 10 1611, 11 1621, 12 2671 (front ids; back = +6).
* Every body lacks 40-42 of the 58 ids all clean D5 monster banks hold (reaction pages 1141..1267, the normal attack
  2071/2077, 1091/1097, 1111-1127, 3071/3077, 4001-4027); Carter 2560 has only stand and walk.
* 26 of 69 clean monster banks make the reaction pages stubs: a control root (loop 0..3), a shake / knockback
  transform node and one 0x100 key nesting the bank's own 1061/1067. 0 of 69 clean banks share a root between two
  animation ids; 98 installed kit banks do (D4 and D1C aliases).
* D1C replaces a cell's palette index with the unit's palette byte (rule D1C-SPR-04); D5 adds the colour variant
  to it. Bodies 2500 (Mid-Boss, 9 cells) and 2580 (Lamington, 64 cells) carry non-zero indices.
* Body 2500 has one 32-bit page (1024x1024, one cell, used by 1601/1607). No clean D5 unit bank has one (only effect
  banks); it ships as D1C has it and is named in the shape declaration.

`--d1c-monster-rig auto|on|off` (default auto; recorded in `importer_options`), `d5lib/d1cmonrig.py`:
the bank is the body block as is (pages, palettes, nodes, keys) + every id D5 asks a monster for (`requested()`: the
58 required ids, the caster and target ids of the D1C monsters' learn-list skills measured with the kit simulator,
the common 15x1 ids, and the ids the flattened donor-template banks carried: 1551..1597, 1601..1637, 8000) that the body lacks or whose own motion draws nothing: reaction pages = clean `anm02180`'s
stubs nesting the body's 1061/1067; others alias the body's own motion for the same job (`ALIASES`: 2071 -> 1501,
1091 -> 1071, 3071 -> 2031, 4001 -> 2001, ...) or hold the stand 1/7. Cell palette indices zeroed, palettes padded to 10 with
copies of palette 0, N+1 = the same bank, N+2 kept. Each id is labelled in `mod.json source_import.motion_origin`
(`source_motions`, `nested`, `alias`, `held`, `replaced`, `empty_source`), the page change in `source_import.shape_changes`.
`auto` keeps the flattened banks when a check fails (idle, cell pages, render root, palette count, required motions,
every requested id drawn, the motion audit). Grounding (D1CFIX3), HURTSLOT1 and BLANKKEYS1 are skipped: the body's
own motions share the source's one feet origin. `tools/d1c_motion_audit.py --gate` now gates every D1C monster pack
(each own motion must equal the source at every key, a labelled `replaced` one the motion named there; `missing` fails;
only labelled empty source motions are exempt). The kit evaluator does not draw D1C child actors (0x100 keys on non-stub motions, D1C-ANM-20) or cell flips
(D1C-ANM-17); both sides of the audit share that limit, the Goal 1 reader does not.

### What a D1C monster motion number means (2026-12-21)

A motion is known by who asks for it, not by its number. Measured on the monsters NIS shipped in both games (same body
art, cells matched by value; `Tools/motion_classes.py --answer-key` in the D5 workspace):

| D5 id | Asked for by | D1C motion |
|---|---|---|
| 2071 | normal attack (pose 207) | 1501 (Thursday, 2200: 2031) |
| 1091 | casting a spell | 1071 |
| 3071 | monster skill pose 307 | 2031 |
| 4001, 4011, 4021 | monster skill poses 400, 401, 402 | 2001, 2011, 2021 |
| 1141..1261 | hit reactions | 1061 |

Stand, walk, idle, dash, jump and hurt keep their number. Until this date the rig sent 2071 to 1071 (the cast) and
4001..4021 to 1601..1621, and left 1091 and 3071 standing: 153 front slots in the 28 banks. A D1C motion can also sit
under an id D5 uses for another job. Decided one by one:

| Character | Id | Decision |
|---|---|---|
| 2611-2615 (body 2610) | 1091 | replaced by 1071 (`REPLACED`): D1C's 1091 is the lift, D5 plays the id for a cast, no learned skill asks for it |
| 2420, 3140 (body 2190) | 1111 | kept: NIS's own D5 bank of this body (`anm02180`) has the same motion there, cells and times |
| 3130 | 3071 | kept: its skills 29143-29145 ask for pose 307 with the D1C meaning |
| 2905 | 3071 | kept: none of its skills asks for pose 307; no NIS twin of body 2110 to measure against |
| 2901 | 1121 | kept: none of its skills asks for pose 112; no NIS twin of body 2010 to measure against |

### Crouch and the last reaction page (D1CMOT1, 2026-12-22)

- **1121 (pose 112, crouch).** Of five D1C monster bodies NIS shipped in D5 with the same art, four show there one still:
  the crouch of D1C's take-off (1021 / 1031, second drawing). None shows the attack, which `ALIASES` guesses (1501).
  `STILLS` uses the crouch for the five Prism characters (body 2610). The other bodies keep 1501 until their drawing is
  looked at; 2420's was accepted by the owner as it is.
- **1261 / 1267 (last hit reaction).** D5 shows the hurt drawing lowered, by a distance set per monster (10 to 128 px; a few
  are not lowered). The
  importer copied one bank's distance (80 / 88 px) to every body. Now: NIS's own number where D5 has the same art
  (`NIS_DROPS`), else the drawing's middle goes 15 px above the anchor, the median of the 38 clean monsters. Mean miss on
  those 38: 13 px front and 15 back, against 27 and 34 with the copied number. An estimate, not a source fact.

### A unique monster needs its own normal-attack script (2026-12-21)

The game starts a monster body's normal attack and counter as script event 12010000 + sprite id, for a character id up to
2000 (and not in the table at 0x140a0d968) as 12010000 + id // 10 * 10 (`start_basic_attack` 0x140544580). Without that
event it falls back to 11000000: pose 200 for 18 ticks, never 2071. The D4 importer and the class installer copy the
donor's three events (12010000 / 12110000 / 12210000); the D1C unique importer did not: 20 uniques played the default and
six (2580, 2590, 2611, 2613, 2615, 3010) an event the clean game has at their sprite number, which no D5 character reaches. `Importer._attack_scripts` now copies the donor's events to the unique's sprite
number and records them in `source_import.normal_attack`. The donor's script brings the donor's timing and effects; only
2420 and 3140 have the exact D5 twin as donor. Not yet seen in the game.

**Disgaea RPG.** The 37 monsters numbered 731-783 always had their events (donor 2010), at a number the game never asked
for. `d5lib/attacklookup.py` makes the game look them up by sprite (docs/MONSTERS.md). The build gate
`monster_attack_scripts` used to ask only whether the events exist; it now also works out which event the finished exe
starts for the character and each monster costume, and fails when it is not the row's own. The receipt records
`normal_attack` (events, donor).

**Disgaea D2.** The two unique monsters, Pringer Z (`DD2_Unique_300`, sprite 676: no event) and Baal Slave
(`DD2_Unique_640`, sprite 683: a clean-game event no D5 character uses), get their lease template's events (2020) from
`Importer._attack_scripts`, recorded in `source_import.normal_attack` and gated as `monster_attack_scripts`.

## Unique default palette (D1CCOLOR1, 2026-11-11)

A D1 Complete unique's art is built from colour-0 source art and `sourceimports.map_source_palettes` matches it against
source palette 0, so the built bank starts with source palette 0 in slot 0. The source character table (start.dat[43],
224-byte rows, palette byte at row+0x49) selects the palette the character really wears (Prism Blue: body 2610, palette 1).
Rule: for a unique with selected palette p > 0, `sourceimports.select_default_palette(bank, p)` swaps slots 0 and p
(and 10 and 10+p when the bank has the graft's offset-10 group), on the battle bank, its companion and the standing icon.
Palette count, textures, cells and every sprite/colour/art key are unchanged; the old default moves to slot p. Classes keep
per-rank bindings and are not touched; a source-0 unique is byte-identical. `build_entry(default_palette=p)` applies it at
build time; the D1C importer applies it to the built pack from the table's palette byte. 13 installed packs were affected
(Prism Blue/Yellow, Astro Carter/One/Two, Sardia, Dratti, Antoire, Shark King, Serra Winguard, Vesuvius, Dark Durian, Jn:Revamp).
Offline proof is the rendered default frame against the source palette; native look is a live check.

## D1 Complete face portraits (D1CFACE1, 2026-11-11)

The source has a face for every class colour and most uniques: start.dat[73] is a table of 365 spans. Layout: u32 count,
then count+1 u32 offsets from byte 4, then count u16 sprite ids. Each span is a 16-byte header (u16 w, u16 h, kind 3)
followed by raw RGBA on an opaque white background; 272 spans are 256x256 faces, 4 are 64x64 icons, 89 are empty.
A character's face is the span whose id equals `legacy_body + palette` of its start.dat[43] record (class colour c is
body + c). The span index is NOT the record index (only 0-4 coincide). `d1c_art.py` uses the source face first and keeps
the earlier cut-in crop as a labelled fallback. Held on the crop: Dark Flonne (her record resolves to Flonne's face) and
Sardia, Serra Winguard, Antoire (the face found has a hair colour unlike the sprite palette; `SOURCE_FACE_HOLD`).
This is a table lookup cross-checked by eye; the game's own lookup was not traced, and the in-game look of a 256 source
face scaled to 204 is a live check. Earlier notes saying D1 gives generic classes no bust were wrong.
Seen live (LIVE9): used as-is the faces show as a small face in a white box, because the span has no real alpha (255
everywhere, white baked in) and the portrait fills only a 160 px block at the top of the 256 cell. `cut_out_face`
(FACEFIX1) makes near-white pixels connected to the border transparent (enclosed white such as eyes and teeth stays),
feathers the edge, drops slivers of neighbouring atlas cells, crops to the subject and centres it in the 204x204 frame
like the Disgaea 4 / Disgaea RPG faces. Pale subjects need an eye check (Living Armor's flame glow is bitten).

## D1 Complete HD faces: anmdat.fad, not start.dat[73] (D1CHDFACE1, 2026-11-18)

start.dat[73] (above) is the older, PC-era face set: same compositions as the Disgaea PC 64x64 pixel faces, redrawn
at 256. Disgaea 1 Complete's own redrawn faces, the ones matching the HD battle bodies, are 268 textures named
`swf####` inside SUBDATA.DAT `anmdat.fad` (Switch; the PS4 `zz_anmdat.fad` has the same 268 names in another pixel
layout). Entry: name `swf####\0` (8), u32 entry size, u32 0, u32 packed size, u32 raw size, u16 width, u16 height,
u16 colours (256), u16 bits (8), then `YKCMP_V1` type 4 (Yukes LZ) at entry + 48; raw = 256 RGBA palette entries +
width*height 8-bit indices, linear rows. All are 256x256 full head-and-shoulders frames on opaque white (alpha 255).
The game's key (D1C decomp `FUN_7100006af8`, Switch v0) is `swf%04d` of the table row's sprite id (+0x60) + palette
(+0x49), except ids 2300 -> 2300, 2301/2302 -> 2301, 2918 -> 2230, 3190 -> 3600. Every installed D1C row and all six
colours of the 13 D1C classes have a face. Where a family was redesigned for D1 Complete (2080 reaper, 2100 rifle
demon, 2150 skull dragon) only this set matches the body, and the hair-colour mismatches that held Sardia, Serra
Winguard and Antoire on cut-in crops disappear (their keyed face is colour-true here). Shared faces by the game's
rule: Dark Flonne shows Flonne's face (sprite 3; `swf5390` is the fallen-angel Flonne), Maderas the Nosferatu face.
`d5lib/importers/d1c_hdfaces.py` reads it; `--d1c-faces hd` (default) writes it resized to 204 on its white;
`hd-cutout` applies the FACEFIX1 flood fill (clean on these full-frame faces in an offline sheet; not seen live).
Class faces are written under `patches/characters` and `patches/classes`.

D1CHDFACE2 (2026-11-18) rebuilt the whole in-scope roster with the HD default: 59 packs (13 classes + 46 uniques;
the three object bodies 2916, 6701 and 2918 stay out of scope). The 46 uniques include 14 D1CHDFACE1's 45-row sheet
did not list (cannons 2300-2302, Mid-Boss 2500, Kurtis 2590, Gatekeeper 2907, the shop and Item World NPCs
2909-2915, Fl:F.Angel 5390, Jn:Revamp 5590); the game's key gives them faces too (2300 -> swf2300, 2302 -> swf2301,
2907 -> swf1130, 5590 -> swf0006). All 124 distinct pictures (202 files with the `patches/classes` copies) are
204x204 and pixel-equal to `d5lib.importers.d1c_art.hd_face_picture`; every pack passed every gate. A rebuild
differs from the installed 11-12 packs in its faces plus the bank/db differences the importer has accumulated
since (46 packs carried changed sprite banks or db patches, all `expected` in `--compare-installed`, none missing);
12 packs are face-only.

## Offline roster contact sheets (SHEET1, 2026-11-11)

`tools/roster_sheets.py` renders every installed imported unit offline: stand, walk, attack, hurt and its skills' caster
motions, front and back, at the row's palette, into one PNG per unit and an index per source game, with a JSON of
PASS/FAIL/NOT CHECKED checks (motion exists, frame drawn, size versus stand, front differs from back, palette in range).
It reads the installed archive and the clean game's skill scripts, so it shows what the files say, not what the game
loads. A FAIL names the unit and motion; NOT CHECKED means the evidence is missing, never a pass. The whole roster
(245 units) takes under a minute. It renders frame 0 (attack: the middle frame) only. Image output is game art: write
it outside the repository (`--out`).

## Disgaea RPG monsters with a detached piece (SHEETFIX1, 2026-11-11)

Some Disgaea RPG monster frames draw a small companion piece apart from the body (Lord Desdeath's floating orb). Cut
as its own region it made the wait sheet read orb, body, orb, body, so idle loops showed the orb alone and the front
and back region counts differed (35 vs 29), which mispaired back poses with front ones. `drpg.merge_satellites` joins
such pieces to their body; `monstermap.regions` applies it only where it makes the front and back counts equal (an
unguarded merge regressed another look). Affected: Lord Desdeath (20108), Yubana (20092), and Creator Asagi's HGC Asagi
look 20055 (ASAGI4P, 2026-11-18 — held back by REPROFIX1 until Sean accepted the extra atlas page; see "An approved
bank shape change" below). 22 of 42 monster looks still
have unequal front/back counts and are unverified. Separately: a monster's normal attack is script event
12010000 + sprite, which plays motion 207 (ids 2071/2077; Death's is motion 151 = 1511/1517 on a monster body). These
ids live in the MAIN bank `anm<sprite>`, not the companion `anm<sprite+1>` (clean game: 78 ids in a main bank, 54 in
its companion). An earlier reading of this section said 48 imported monsters lacked the motion: that was the sheet tool
reading the companion bank, corrected in MONATK1; all 48 hold it. That the game plays it from the main bank is inferred
from the clean layout, not yet seen live.

## Monster attack frames that do not draw (MONATK1, 2026-11-11)

Measured offline as "key times that draw": D1 Complete Dragon Zombie and Golem drew their attack on 1 of 10 key times
(the donor attack puts the body on a layer the import hides); Spirit, Serpent and Death are partial. `ownanim.attack_tracks`
puts the source attack frames (D1C `attack_fist`, source 1071/1077) on the donor's clock via the source-track mechanism,
and fixes a first-key "no cell" fault. Dragon Zombie is rebuilt with 6 of the source's 12 frames (8 needed a fourth
texture page, which the texture-count gate refuses): an approximation in frame count and timing. Disgaea RPG monsters
have atlases without animation, so their attacks are template timing with the unit's own poses: approximated.

## A rebuild equals the install (REPROFIX1, 2026-11-16; REPROFIX2, 2026-11-17)

The installed packs were built at different times by lanes that patched them outside the importer (hand-tuned faces,
list-icon re-leases, held poses). Where the importer cannot reproduce such a patch from the source, the build now
takes the installed pack's own result, and every build records the flags it used:

- **D1C faces** (since D1CHDFACE1 the default is `--d1c-faces hd`, the game's own HD faces, see above; before it the
  default was `installed`). `--d1c-faces installed` reuses the installed pictures. The install carries the
  D1CFACE2 faces (RGBA, hand-tuned crops and busts); the importer's own source face (`opaque`, D1CFACE1B) or the
  FACEFIX1 flood-fill cut-out (`cutout`) differ in ~98% of pixels. Installed `face_*.png` under `patches/characters`
  and `patches/classes` replace or join the rebuilt ones; a face only the rebuild has stays (see the Serpent note
  under REPROFIX2 below).
- **List-icon rows are pinned** (DRPG, `--no-icon-pin` to keep the isolated allocation): `outfits._new_icons`
  allocates texturedatabase rows from the machine's database at build time, and `modshare` moves a pack's pair when
  it is imported after others, so the installed row ids follow import order, not the art. `importcore.pin_installed_icons`
  copies the installed pair for the class ids both packs declare.
- **The build's flags are recorded** in `mod.json` `source_import.importer_options` (voices, specials, reviewed
  abilities, faces, hold, icon pin), so a later rebuild need not guess them (`--no-d1c-hold-blank`,
  `--d1c-faces`, `--no-icon-pin` were added for this).
- **D1C blank key times are held** (REPROFIX2, default; `--no-d1c-hold-blank` turns it off). A whole-body import keeps
  one body track per animation; where the donor's body keyed a track the import hides, the pose is blank at some key
  times. BLANKKEYS1 measured this and patched the installed packs with `ownanim.hold_blank_keys` (the nearest earlier
  drawn key of the same private layer is repeated; shared layers and animations that draw nothing are left alone).
  The installed Serpent bank draws on all 30 key times of 1501; the build used to leave three of them blank, which is
  why `anm02720` differed. Labelled approximation: the pose is held, not animated (BLANKKEYS1 sec. 3 item 3: the real
  source attack for Serpent/Death is still open).
- **Known rebuild-vs-install leftovers** (2026-11-17, both labelled, not defects of the build): Serpent
  `face_11840_5.png` exists only in the rebuild — the source body 2090 has six palettes and face sprite 2095 exists,
  the D1CFACE2 script's Serpent line covers five colours (`Builds/D1CFACE2-20261112/scripts/build2.py`), so in the
  installed pack colour 5 has no picture of its own and the kit's reader (`newclasses.face_path`) gives it the colour-0
  one. Not seen in game: whether the game itself falls back the same way is unverified. Carter 6601 `anm10796` is the D1CFACE2 cut-in made from the story
  bust (PC `NEW_BU####.TX2`, decoded through `Migration/CharacterForge` + hand-tuned crops); it lives in that script, not
  in the importer.

## An approved bank shape change (ASAGI4P, 2026-11-18)

The wheel-freeze rule (`importcore.wheel_gate`) compares a rebuilt bank's image-header counts with the installed
copy for equality, because the wheel's resident set grows one-for-one with them (WHEELMEM1). Sometimes the owner
accepts a change: the SHEETFIX1 satellite merge gives Creator Asagi's HGC Asagi look 20055 (class 30820, sprite
16650) four atlas pages where the installed bank has three, and Sean took the 4-page atlas (ASK-AD0982, 2026-11-18).
A pack like that is listed in `importcore.APPROVED_SHAPE_CHANGES` by (mod folder, member path) with the approved
`textures`, `palettes` and page sizes. The gate then compares against the declared shape instead of the installed
one — still for equality, page sizes included — and returns a `declared shape change ...` note that lands in the
build report. The declaration is not a blanket waiver: an undeclared member keeps the installed reference, and a
declared bank that drifts from its approved shape fails. Once the rebuilt pack is installed the declaration agrees
with the installed bank. Adding an entry is an owner decision, not a lane decision: the cost is one more image
header in the wheel's resident set.

## DD2 battle fields come from the source row (`dd2_field_audit`, DD2FIELDS1, 2026-11-23)

The DD2 builder was handed only id, base stats, aptitudes, title, palette and help text; every other `char.dat` field of
the built row came from the D5 donor (`_dd2_baseline._worker`). The 676-byte source row holds the battle block, and
nothing noticed that 225 of 607 compared values differed across all 12 installed packs. Format facts, all measured
(evidence per field: `Research/import-checklist/source-values/dd2-FIELD-MAP.md`):

| Source offset | D5 field | Note |
|---|---|---|
| +0x1A2 u16, +0x1A6 u16 | `MOV`, `attack_range` | same units |
| +0x1A4 u16 (0/1) | `move_type` 0/1 | 1 = flying |
| +0x28D, +0x290, +0x291, +0x292 u8 | `JMP`, `throw`, `counter`, `crit` | `crit` is the percent shown on the status screen, D5 uses the same scale |
| +0x285, +0x286, +0x287 i8 | `res_fire`, `res_wind`, `res_ice` | element id 1/2/3 of `magic.dat` +0x111 indexes unit+0x116B.. (damage code `0xF5524`); positive resists |
| +0x27C..+0x282 u8 | `mastery_fist..staff` | S 25, A 20, B 15-18, C 10-14, D 5-9, E 2-4; D5's unit |
| +0x289 u8 | `kind_gender` | D5 reads it only to pick the random-name bank (`unit_class_name_bank`: 0..2 keep the row's name) |
| +0x000 i32 | `immunity_flags` | only none -> 0 and all 28 bits -> -1 carry; D2's partial masks use another bit order |

Stay on the donor, with the reason in the pack's `mod.json` `battle_fields.donor_reasons`: `hl_value`, `exp_value`,
`mana_value` (located by pattern only; D5 rebalanced them), `is_unique` (no reader found in the D5 export, risk
unsettled), `res_star` (no byte), weapon resistances, partial immunity masks.

`d5lib/importers/_dd2_baseline.py` reads them through `dd2source.battle_fields` and `nativeimports._gameplay_row(...,
battle=...)`; `mod.json` `source_import.battle_fields` lists per rank and field the value, offset, class
(source-exact or rule-converted) and evidence. The old behaviour is `tools/import_game.py dd2 --no-dd2-source-fields`
(option `dd2_source_fields`, recorded in `mod.json`).

Palette: a unique's art is extracted in the palette the row selects (+0x28B, Virunga 5), but `map_source_palettes`
looked those colours up in bank 0, found no match and shipped bank-0 colours in every slot. `base_bank` now names the
bank the art comes from and `default_palette` puts it in slot 0 (bank shape unchanged: same textures, 10 palettes).

The gate: `python tools/dd2_field_audit.py --mods DIR --gate` compares every carried field of every `DD2_*` pack in DIR
with the source `char.dat` (independent offset table) and, for a unique, checks that every opaque slot-0 colour is in the
source default palette; exit 1 on any difference. On the 12 installed packs it fails (225 differences, Virunga 20 of 31
colours); on the DD2FIELDS1 rebuild it passes. Limits: classes' per-rank palettes are not checked; the audit proves the
file holds the source value, not that the game uses it (native acceptance is separate).

## DD2 cut-ins keep their proportions (`dd2_cutin_audit`, DD2CUTIN1, 2026-11-25)

The DD2 importer handed `nativeimports._portrait` / `newclasses.set_portraits` the whole 128x544 source cut-in page and
both resized it over the 336x1080 D5 cut-in texture: x 2.62, y 1.99, the strip's aspect 0.230 became 0.311 (12 of 12
packs, 32 cut-ins), and a class gave every rank rank 0's strip. Format facts, measured (Research/source-format/DD2-*.md,
DD2-SPR-07): the cut-in is `ANM_HI` member `anm<10000 + id (+ rank for a class)>`, one 128x544 texture whose drawn cell
(motion 8000) is **125x544 at x=1**; classes have a strip per rank (12020..12025). D5's own cut-ins fill the whole
336x1080 texture (opaque bounding box 0..335 x 0..1079 on every one checked), so the slot is a full-bleed strip.

What D4, D1C and Disgaea RPG do, for the choice: D4's cell is 390x1248 (aspect 0.3125, 0.45% from the D5 strip), D1C's
authored cut-ins are 336x1080, Disgaea RPG's are 260x836 (0.311): all three are already the D5 proportions, so a plain
resize is a uniform scale for them. DD2 is the only game whose strip is narrower (35%).

`imgtools.cutin_placement` / `fit_cutin` (mode `contain`): the drawn cell is scaled with ONE scale to the texture's
height (125x544 -> 248x1080), centred across, transparent on both sides (44 px). It loses no source pixel (scaling to
cover would crop 26% of the picture's height) and invents none (no edge fill). Pictures within 2% of the texture's
aspect still fill it, so D4/D1C/DRPG output is unchanged and mode `stretch` is byte-identical to the old resize
(tested). The DD2 importer passes `contain` and the drawn cell plus each class rank's own strip (a rank without one keeps
rank 0's) when option `dd2_cutin_fit` is on (default; recorded in `mod.json`; `tools/import_game.py dd2
--no-dd2-cutin-fit` = the old path, byte-identical to the installed banks). Bank shape unchanged: same files, same
336x1080 + 32x32 textures.

The gate: `python tools/dd2_cutin_audit.py --mods DIR --gate` (logic `d5lib/dd2cutinaudit.py`; importer gate `cutin_fit`)
measures every cut-in bank of every `DD2_*` pack: one scale on both axes, nothing cropped, the picture equals the source
resized by that scale, every pixel outside it transparent, and rank k of a class holds rank k's strip. The position is
searched, not assumed. Against the 12 installed packs and the old-path build it fails on all 48 banks; on the new build
it passes (worst mean difference 0.00 of 255). Limits: the audit's source cell comes from the importer's own cell
reader (the independent check is `Tools/source_readers/dd2/compare.py`); nothing shows how the game draws a strip
narrower than its texture, which only a native look can settle.

## D1C move, jump, throw, counter and move type come from the source row (`d1c_fields_audit`, D1CFIELDS1, 2026-11-26)

The D1C importer used to leave these five on the D5 donor row (its table reader knew only id, base stats and aptitudes).
Option `d1c_source_fields` (default on, recorded in `mod.json`; `tools/import_game.py d1c --no-d1c-source-fields` = the old
path, byte-identical `char.dat.json`) writes them from the 224-byte row of start.dat member 43 through
`nativeimports._gameplay_row(battle=)`, the DD2FIELDS1 route:

| D5 field | row offset | carried when | evidence |
|---|---|---|---|
| MOV | +0x7C (u8) | source >= 1 (the three Cannons hold 0) | game code run offline, flood fill and reach test |
| JMP | +0x4B (u8) | source >= 1 | game code run offline, step rule |
| throw | +0x66 (u16) | source >= 1 (0 = cannot lift in D1, D5 lets every unit lift) | offset run, meaning traced |
| counter | +0x8E (u8) | always (0 is a real value) | offset run, counter test traced |
| move_type | +0x7E (u8) | source 0 or 1 (2 = Lamington warp stays donor) | offset run, type 2 traced |

Not carried (listed in `mod.json battle_fields.donor_reasons`): bare-hand reach (+0x80), weapon mastery growth, kind and gender,
immunity, HL/EXP factors, resistances. The scale of the carried numbers in D5 is not proven natively; the source number
is written unchanged.

Gate: `python tools/d1c_fields_audit.py --mods DIR [--source-root ROMFS] --gate` (logic `d5lib/d1cfieldaudit.py`, offsets written
out independently of the importer) compares every carried field of every `D1C_*` pack in DIR with the source row.
Limit: it is a build-versus-table gate; it is not wired into the importer's own gate list (that list lives in
`importers/d1c.py`, which the bank/motion lane also edits). `tools/apply_d1c_fields.py` stages the same edit on copies of
built packs (char.dat.json + mod.json only).

## DD2 unique packs from the source tracks (DD2TRACKS1, 2026-11-26)

- Options `dd2_monster_tracks` / `dd2_humanoid_tracks` (default on; `--no-dd2-monster-tracks`,
  `--no-dd2-humanoid-tracks` = the prepared-pose bank on the Disgaea 5 template's motion set). A unique monster goes
  through `_dd2_baseline.hybrid()` as a class does; a unique humanoid through its shared-block merge
  (`hybrid(humanoid=True)`: `anm00001` block 1 + the body's own 6001/6007 and specials, own ids win). The shared
  stubs 1001/1007 name 6001/6007 by id and are left as the source has them.
- A unique's char row has colour id == sprite id, so the row palette (char.dat +0x28B) is swapped into slot 0 and the
  palette list is padded to 10 (`unique_track_bank`). Layers on the named nodes 21 / 31 take their picture from a
  record other game code binds, never from the body's sheets: each such key gets a zero-size copy of its cell
  (`blank_unbound_parts`; left as copied they cut pieces of the body's page 0, 1,014 keys per humanoid bank).
- The page list is the source body's own, so the bank shape changes; the build declares it in `mod.json`
  `source_import.shape_changes` (`importcore.declared_shapes`) with the record `source_import.dd2_tracks`. The bank
  gates (idle_drawable, cell_pages, render_root, palette_count, required_motions) run in the worker; a pack that fails
  one keeps the prepared-pose bank and says why. The REPROFIX3 hold of blank keys is not applied to a track bank
  (the recorded ids describe the prepared-pose bank).
- Gate and report: `python tools/dd2_motion_audit.py MODS_DIR [--gate]`: per pack, how many source motion ids are in
  the bank with the source's own node tree and key times (`source`), with another tree (`other`: a prepared pose on a
  donor motion, a held pose) or not at all (`missing`); fails under 90 %. It proves the track structure, not pixels.

## D1C class cut-ins fill all ten colour slots (`cutin_slots`, D1CCUTINPAD1, 2026-11-27)

A D5 class has ten colour slots and the build writes ten cut-in banks (`anm<10000 + physical + 0..9>`), each first
holding a picture derived from the standing sprite. `d1c_art.install_authored` then wrote the authored D1C cut-in
(D1C-SPR-11: block = HD body + palette + 1) only for as many colours as the source has, so a class with 6 source
colours kept the sprite-made picture in slots 6-9 (measured on the installed packs: 12 banks, classes 11390, 11400,
11930). The sprite bank pads its palettes 6-9 with copies of palette 0 (measured on the same three packs), so the
art step now writes the colour 0 authored cut-in into every slot past the source's colours
(`d1c_art.PAD_SOURCE_COLOUR`). The receipt lists each bank's source block under `art.cutin_slots`.

Gate `cutin_slots` (classes only): all ten banks exist, are named in the receipt, and each texture equals its source
block's picture byte for byte. It fails a build whose art step filled fewer than ten slots, which is the state that
shipped. Faces are unchanged: a class still has face files for the source's colours only. Bank shape is unchanged
(same ten banks, same 336x1080 texture). Not seen in game: whether colours 6-9 can be selected for a class unit.

## D1C descriptions (D1CTEXT1)
A Disgaea 1 Complete character's description is a u16 id in its row of `start.dat` member 43 (+0x68 of the 224-byte EN row;
0 = none) naming a record of member 47 (u16 id + 114 bytes of text: EN Shift-JIS with full-width Latin, FR in
`SUBDATA_FR.DAT` UTF-16LE; no JP/CHN/KOR text exists). 14 of the 38 in-scope characters have one (a class or monster
description such as "Humanoid: Can control Geo Panels. Good with guns" is shared by every rank); 24 have none (Thursday's
record 2200 exists and is blank). `_d1c_source.description()` reads it (NFKC; the dash folds through `ascii_latin`),
`_d1c_text.slots()` fits it per language slot by drawn width (`_drpg_textwidth` limits; EN text in JP/CHN/KOR, FR in FR) and the
packet carries `help_by_slot` (written verbatim by `fill_class` / the unique charhelp row) plus `help_source`. Without a
description the importer's provenance lines stay. SUBDATA_FR.DAT is read from beside SUBDATA.DAT when its SHA-256 is known;
`tools/prep_source.py` does not copy it yet, so a rebuild from a prepared folder without it writes the English text in FR
(receipt `french_present: false`). `tools/apply_d1c_text.py` stages the same text on copies of built packs.
Tests: `tests/test_d1ctext1.py`.

## DD2 weapon mounts (MOUNTAUDIT1, 2026-12-19)

- Option `dd2_source_mounts` (default on; `--no-dd2-source-mounts` = the old clear). `dd2source.drop_unresolved_attachments`
  cleared every cell-less 0x100 key whose param is not a bank motion; on a weapon mount node (ids 10-17, 110-117) that key
  is the weapon's show flag and its param a weapon-model motion, so DD2 humanoid packs lost the sword, bow and axe in 83
  shared motions (the weapon skills 10001-14087). With the option on, mount-node keys are kept.
- Gate `source_mounts` (humanoid DD2 packs, only with the option on): `tools/mount_audit.py` measure 1 against the DD2
  source, every mount of every shared motion equal (0.5 px, 1 degree, mirror, shown, param). Docs: docs/MOUNT_AUDIT.md.
