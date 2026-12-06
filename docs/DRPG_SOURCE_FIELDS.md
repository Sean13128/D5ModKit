# Disgaea RPG Core / Sample packs: the character's own values (DRPGFIELDS1)

Every `DRPG_Core_*` / `DRPG_Sample_*` pack used to carry the donor's values (vanilla Seraphina, char 40: `outfits.create_drpg_character`
copies her row), the donor's idle clock, and for monster-route looks the motion pairing `monstermap.auto_roles` guesses by silhouette.
SRCFID2-DRPG measured it on all 146 installed packs. Three importer options and one audit change that; the default path is unchanged.

| option (`tools/import_game.py drpg`) | what it does | where |
|---|---|---|
| `--drpg-source-fields` (`drpg_fields=source`) | the fields below, labelled in `mod.json` `source_import.field_labels` / `adaptations`; implies `drpg_stats=source` | `importers/_drpg_fields.py` |
| `--drpg-idle-sources DIR` (`drpg_idle_sources`) | each humanoid look gets its source wait clock (`rpgidle`, `docs/RPG_IDLE_TIMING.md`); a look the idle tool refuses keeps the donor clock and the refusal is in the receipt | `tools/drpg_idle_export.py` writes DIR |
| `--drpg-monster-roles` (`drpg_monster_roles`) | a monster look with a file in `d5lib/data/monster_roles_src/<look>.json` uses it instead of `auto_roles` | `tools/drpg_monster_roles.py` writes the file |

## Fields (label = how the value was obtained)

| D5 field | value | label |
|---|---|---|
| base HP ATK DEF INT RES SPD | STATORACLE1 A2 (`statfidelity.drpg_map`, Sean kept A2 2026-11-18; DRPGOWN1 did the same for outfits) | rule |
| base SP HIT, aptitudes | the donor's (no RPG equivalent) | donor |
| res_fire / res_ice / res_wind / res_star | `attr_fire / attr_water / attr_wind / attr_star`, same percent scale (`statfidelity.drpg_res_map`, DRPGOWN1) | source-exact |
| kind_gender | `gender` (1 male, 2 female) | source-exact |
| mastery_sword .. mastery_monster_mag | `weapon_mastery_rank_1..9` through `RANK_TO_D5` | rule |
| mastery_armor, immunity_flags | the donor's | donor |
| name_JP (every char row) | `character.name`, the Japanese name; own `magic.dat` rows get the Japanese skill name too | source-exact |
| idle 6001 / 6007 | the source `front_wait` / `back_wait` clip (loop ticks, pose order) | source-exact |

Facts learned:

* `kind_gender` of a unique is 1 / 2 (gender); classes are 11 / 12 and monsters 21 / 22 (char.dat of the game).
* D5 mastery values are 0, 5, 10, 15, 20, 25. `RANK_TO_D5` = rank 0 0, 1-2 5, 3-4 10, 5-6 15, 7-9 20, 10 25: the value D5 gives most
  often to the RPG twin of the same character (26 characters in both games x 7 weapon types = 182 pairs; 129 exact = 70.9 %, against
  67.0 % for `5*ceil(rank/2)`). `tools/drpg_source_audit.py --mastery-evidence` prints the cross-tab. Of the 759 RPG uniques, 205 have rank 0 on all
  seven weapon types (monster-type characters that only have the two monster ranks), 2 more have some zero and 552 none, so the
  rule gives a humanoid-type character a 0 only where the source has one.
* All 146 Japanese names fit `name_JP` (52 bytes; longest 39) and every character of them occurs in D5's own Japanese text columns
  (6,778 distinct characters over ~50 tables), so the game's Japanese font draws them. Class titles and evility names from the same
  source were already installed in Japanese.
* The prepared folder's `masters/character.json` is enough: no UnityPy at build time. UnityPy is needed only for the idle export
  and the audit's clip checks (`PYTHONPATH=Local/runtime-pydeps/character-export`).
* Monster atlas sprites are named by the source (`wait01`, `walk03`, `damage`, `attack04`, `magic02`, `squat`, `sp01`, `jump01`).
  A sprite's Unity rectangle (y from the bottom) tells which atlas piece it is: `rpgclipmap.load_unit` returns the rectangles and
  `tools/drpg_monster_roles.py` ties pieces to sprites by place (exact), by picture only as a fallback.
* D5 motion roles in a monster bank: stand 1/7, idle 1001/1007, walk 11/17, hurt 1061/1067, cast 1091/1097 (the caster's motion 109,
  `monstermap` calls it "jump"), attack 2071/2077.

## Gate

`tools/drpg_source_audit.py` compares built packs with the source: values, idle clock (6001 / 6007 against the wait clip) and, for
monster-route banks, which clip's drawings stand / idle / walk / hurt / attack / cast show. `--gate` exits 1 over the thresholds and 2
when a check cannot run; tests in `tests/test_drpgfields1.py` include a negative control. The back view is informational (silhouettes
tie too often to judge); the front view carries the verdict.

## Idle clocks and bank shape

`--drpg-idle-sources` applies the source wait clock through `rpgidle.repair_sprite` to every humanoid look. The tool appends the
source's wait drawings when the bank does not have them, which adds texture pages (Virunga 3 -> 5, Melodia's look 270 3 -> 8,
Liezerota's look 261 3 -> 13). A bank-shape change is the hire-wheel freeze class and the `replacement_wheel` gate refuses it, so the
importer drops such a repair, keeps the donor clock, and records the would-be shape in the receipt (`idle_clock`) and the pack's
`field_labels.idle_clock`; `--drpg-idle-allow-shape-change` lifts the guard (not used for the staged build). Staged result, 188
humanoid looks: 175 got the source clock with unchanged bank shape, 13 looks in 12 packs would change shape (listed by
`tools/drpg_source_audit.py`'s declared idle banks and in `Subprojects/Engine-Extensions/DRPGFIELDS1-REPORT.md`).
Monster banks have no 6001 / 6007; their idle (1001 / 1007) already shows the unit's own wait drawings (measured: every distinct
wait drawing, 3-12 poses) on the template's 47-tick clock, in all 47 monster-route banks; the source wait clips differ in length, so
the monster idle clock stays donor (the idle tool needs 6001).

## Monster role files from the source clips

`monstermap.auto_roles` pairs a monster's atlas pieces with the template twin's by silhouette. `tools/drpg_monster_roles.py` instead
reads the unit's clips and ties each source sprite to its atlas piece by place (`rpgclipmap.load_unit` returns each sprite's
rectangle). Used only with `--drpg-monster-roles` and only where a file exists in `d5lib/data/monster_roles_src/` (Amagi 20104,
Creator Asagi 20024 and 20055). The generator finds a complete role table for the monster looks of 33 of the 37 monster-route packs
(Ceefore has no monster look; Colossal Prinny Blue lacks a squat drawing; Dark Lord Valvolga and Hundred Knight lack attack
drawings in the front atlas); no other file is shipped because only the two packs were rebuilt and checked.

`tools/drpg_source_audit.py --inputs` judges the pairing from what the build consumed (exact); without it the built bank's drawings
are matched by outline and colour (cross-check, weaker: some atlases tie too often).

### DRPGPIC2 (2026-11-29): looks with no drawing of their own, and the hire-wheel page count

- A look whose attack clip shows only drawings that other clips also show (Apricot / Henna: stand, squat, jump01; Hundred Knight:
  squat; Dark Lord Valvolga: a wait drawing) used to get no `attack` role, so every attack step fell back to shape. The generator
  now takes the attack clip's own distinct drawings in time order when no drawing is exclusive; a look whose jump clip plays only
  wait drawings (Colossal Prinny Blue / Red, Valvolga) gets `crouch` = the first drawing the jump clip shows (wait table). Role
  files for 20048, 20106, 20120, 60019, 60021 and 60025 were added (47 files).
- Hire-wheel rule: a rebuilt bank keeps the texture-page and palette count of the bank it replaces
  (`importcore.wheel_gate`, shapes in `importers/drpg-bank-shapes.json`). Source drawings are larger than the donor art, and the
  shelf packer (`ownanim._pack`) wastes about a quarter of each page, so Desco XENO, Pudding Desco, Raspberyl XENO, Saint Etna
  and Colossal Prinny Blue / Dark Lord Valvolga came out one page over or under. With `--drpg-monster-roles` the importer now
  fills `ownanim.PAGE_BUDGET` ({bank number: pages}) from the recorded shapes; `assemble` keeps the shelf layout when it already has
  that many pages (unchanged bytes) and otherwise packs exactly that many pages (`_pack_spread(exact=True)`: the balanced shelf
  partition, then MaxRects). Measured: Desco XENO's 51 drawings fill 77% of two pages, shelf needs three, MaxRects fits two.
  The gate is unchanged and still decides; a bank that cannot fit still fails it.

### DRPGHUM1 (2026-11-29): humanoid timelines from the source clips

- The humanoid route (`drpgmap.build`) played D5's own step timing: every cell of the template's walk, cast and weapon attacks was
  replaced by the unit's drawing of the same pose. The source plays its own sequence (front_sword_atk: stand, squat, dash, squat,
  stand, attack_sword 02/03/04, squat, walk, squat, stand over 106 ticks; D5's sword attack is 7 steps over 46) and uses drawings the
  template has no step for (the dash). All 188 humanoid looks share identical clip timings (`tools/drpg_humanoid_timeline.py`).
- `import_game.py drpg --drpg-humanoid-timeline` (default off, recorded in mod.json only when on): for motions 11/17 (walk),
  1091/1097 (cast = magic_start + magic_end back to back) and 2001..2057 (six weapon attacks) `drpgmap.apply_timeline` writes the
  source's drawings at the source's ticks onto the body node (one key per drawing; the slot's template cell with the xform the cell has
  in place), and re-times everything else of the motion (weapon attachment, effects) through a piecewise-linear map anchored on the
  control keys. Rules D5 needs: the control keys stay (a flag-4 key is a hold the skill script releases, so its time is free, but
  its order and its pose are kept: it moves to the first tick the source shows the drawing the template showed at the event); the
  end key (flag 5) or loop end (flag 2) sits at the clip's stop time; the walk keeps its loop (0 to 31 ticks). The jump (1051) keeps D5's
  hop arc and is only stretched to 41 ticks (its drawing order is the source's already). Hurt, stand and idle are untouched.
- Hand and grip overlay pieces of the template draw over the same body cell wherever the source shows it (the stand cell is 94% of the
  drawing), else off. Placement: the template xforms of the dash and attack poses include D5's lunge offsets while the source carries
  the body with position tracks, so `d5lib/data/humanoid_timeline_offsets.json` (tools/drpg_humanoid_offsets.py, measured with the
  comparator's source renderer against a built bank, relative to the stand, noise of 4 px dropped) shifts those keys.
- Not covered: outfit packs (`DRPG_Outfits_*`, built by tools/drpg_outfits.py, not the importer), hurt/idle, the back jump
  (decision A), weapon position on the new poses (the attachment keys follow the re-timed template hand track; not played natively).
