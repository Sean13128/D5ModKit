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
  Sprite keys are `(role, name, bundle, path_id)` (RPGTIES1, 2026-12-15): a prefab can list dependency atlases of other looks
  whose sprites share a name with the unit's own (`back20009` lists `back30001`; `front20108` lists `front20093`), and those are
  different sprites with a different rectangle and sheet height. `load_unit['sprite_info']` carries each sprite's `own`,
  `sheet_height` and bundle; `own_keys[(role, name)]` names the unit's own sprite. The tie uses the atlas place rule only with
  the sprite's own-atlas rectangle and sheet height; a sprite drawn from a dependency atlas ties the unit's own namesake when
  it has one, else only the picture fallback. A clip sprite whose role is the other view (`front` in a `back_*` clip) is still
  left null by `drpg_monster_timeline.timeline` (view rule, unchanged).
  Timeline frame orientation (RPGORIENT1, 2026-12-15): `monstermap.apply_monster_timeline` draws each source drawing
  upright (`k` 0, the facing of the replaced cell's twin placement), not turned like that cell's twin art (a lying template pose's
  cell has `k` 1..3, so the old code put BlackPiichan 1091 `one_hand_up` 100x133 on its side as 133x100). The reuse table is keyed
  `(region, mirror, k)`: only an upright frame the build already cut is reused. `tools/drpg_orient_audit.py --gate` renders the built
  motions at the timeline ticks and counts frames whose box is the drawing's box turned a quarter.
  Detached pieces of one source sprite (RPGPIECES1, 2026-12-15): a CharaImage sprite (e.g. Suisen `squat`/`magic*`: body + pod;
  Rainier `magic03/04`: body + two 32x32 sparks; Lord Desdeath's satellites) can be drawn as several disconnected atlas pieces,
  some under `monstermap.MIN_AREA` so absent from `regions()`. `drpg_monster_roles.pieces_in_rect` lists every piece whose centre
  lies in the sprite's own-atlas rectangle (`tie_to_regions` still ties the largest); `drpg_monster_timeline` writes the others as
  a fifth entry element `[tick, sheet, region, sprite, [other piece numbers]]` (numbers from `monstermap.regions_with_specks`,
  same numbering as `regions`). `apply_monster_timeline` joins them in atlas position into one composite region (number
  9000000+) standing on the main piece's own ground point; a motion takes its joined drawings only while the bank's page budget
  holds (cast first), else it keeps the main piece as before. `tools/drpg_pieces_audit.py --gate` measures the built motions:
  joined / main-only / other keys per motion. Ties by picture (score < 1) carry no piece list.
* D5 motion roles in a monster bank: stand 1/7, idle 1001/1007, walk 11/17, hurt 1061/1067, cast 1091/1097 (the caster's motion 109,
  `monstermap` calls it "jump"), attack 2071/2077.
* Own-atlas layers other than the body (RPGBOARD1; today only HadoZesshosai 20078's name sign `f_board` / `b_board`, atlas piece 6052)
  ride in `monster_timeline_src/<look>.json` as `clips[<clip>]["layers"]`: `{path, above, seq: [[tick, sheet, region, dx, dy, rot, (ocx, ocy)]]}`
  (`[tick, null, null]` = hidden). `dx, dy` = the layer's atlas piece top-left from the body's piece top-left (source px, y down, from the
  reader clips' world positions and the sprites' atlas rectangles); `rot` = degrees counter-clockwise about the sprite centre. The sheet is the
  clip sprite's own `render_role`: a `back_*` clip draws `b_board` with the FRONT atlas board and the damage clips draw `f_board` with the BACK
  one. `monstermap.apply_monster_timeline` adds one node per layer as a sibling of the body node (the head of the parent's children is drawn on
  top; the game draws node root+1 and its children only), keys at the layer's ticks and the body's key ticks, standing at the offset from the
  body drawing. A rotated layer is a pre-rotated frame (no transform key). The tool reads the reader clips (`--readers`, default the D5
  folder's `Research/import-checklist/source-readers/drpg`). Not done: a flipped / scaled layer (Tink's `back_sita` tongue), the second body
  layer `chara_img2_1`, and the source body's per-frame bob (chara_img local y, up to 8 px in the cast) that no key carries.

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

### TECDRPG1 (2026-12-17): outfit timeline merged, graft tier, a character from one bundle unit, hand-piece audit

- `outfit_timeline.timeline_bank` (DRPGHUM2, `tools/drpg_outfits.py timeline --installed MODS --out DIR`) now has a third tier
  after `exact` and `near`: `graft`. A plain build of an outfit unit can differ from the installed bank only in animations the timeline
  does not rewrite (measured: the back idle 6007, where the automatic grip detection places the weapon on the rebuilt art and the
  installed bank shows it differently, 12 attachment keys). Such a unit used to be skipped (Pleinair 148, 200, 384). Now the timeline
  build is taken for the motions it rewrites and the differing animations are copied from the installed bank (`graft_animations`:
  node trees, keys, transforms, colours and parameter triples appended, the animation re-rooted on the copy). Bank shape (cells,
  pivot prefix, textures, palettes) stays the installed one. The stage report names the grafted animation ids.
- `outfits.create_drpg_character(..., humanoid_timeline=True)` draws a new character with the unit's source clips (default off, as
  before). `tools/drpg_bundle_character.py` builds one from a unit of the Disgaea RPG client's own asset bundles (`assetbundle/`):
  sheets, face and cut-in are read from the bundles by `drpgscan`, the unit's timeline file is written by `drpg_humanoid_timeline.py`
  when the kit has none (look 216, Dark Eclair, has `humanoid_timeline_src/216.json`).
- The separate `*_hand` atlas drawings (attack_sword_hand01/02, attack_ax_hand01/02, damage_hand, dash_hand, launch_hand01/02,
  rolling_hand, kabutowari_hand) are not referenced by the unit prefab (no node, no CharacterAnimationController field) and by no
  AnimationClip (0 of 42 clips of units 216, 126, 148, 4): the client's own battle scenes do not draw them as far as the prefab and
  clips show; how, if at all, the client draws them is not established. The kit's pose map already places the ones that match a D5
  hand-overlay cell: the sword, axe and hurt pieces are drawn by every humanoid build of unit 216 (with and without the timeline) and
  by a custom-sheet build of the same sheets. `tools/drpg_hand_gate.py` reports, per hand drawing, whether the source clips draw it and
  whether the built bank draws it in the D5 motions it belongs to; `--strict` also fails a piece the bank does not draw. Known gap:
  `dash_hand` is drawn by no build (the timeline's dash frame uses the `dash` body drawing alone, and the hand piece's place on it is
  not given by any source data).


### TECDRPG2 (2026-12-17): per-look placement, hand pieces follow the body, staff attack on the timeline

Measured with a per-key-time judge (workspace `Tools/review_evidence/drpg_keytimes.py`: the source clip drawn as the client draws it
versus the built bank at every source key tick; same drawing = outline within 4 %, colour error <= 20, place within 2 px).
- The shared `humanoid_timeline_offsets.json` (DRPGHUM1) was measured on one look, relative to that look's stand, with small moves
  (<= 4 px) zeroed, and with the back views compared UNMIRRORED (`drpg_humanoid_offsets.py` rendered the source back clip as is; D5
  draws back views flipped). On 25 outfit / bundle looks the timeline keys sat 3-5 px (front) and 8 px median, up to 74 px (back) off
  the source. Now a look can carry its own table: key `offsets` in `humanoid_timeline_src/<look>.json`, written by
  `tools/drpg_humanoid_offsets.py --per-look --uid N --bank <bank built with "offsets": {}> ...` (back views mirrored, measured at
  the key tick, absolute to the source's ground point with `--base none`, or relative to the motion's stand key with `--base stand`).
  `drpgmap.apply_timeline` uses the look's table when present (`look_offsets`), else the shared one; `{}` means no shift.
  A moved key gets a new transform, and `ownanim.assemble` gives a new transform the pivot of the cell it draws, while the
  template's own transform can carry another cell's pivot (Rozalin 149 back stand: pivot (48, 85) became (51, 76)), so one
  measurement is not enough: build with the table, then `--per-look --refine --bank <that bank>` adds the residual (moves over
  1 px) to it; a second refine changed 4 of 5005 keys. The shift is the overlap maximum, then the fewest differing outline pixels
  within 3 px (`refine`), the judge's own measure.
- Result on the 24 outfit looks of the 8 TECDRPG1 packs (judge, per motion with a source clip, both views): installed 42 / 624
  motions equal, TECDRPG1 53, TECDRPG2 419; per source key time 491 / 1266 / 4272 of 4872 draw the source. Majorita 91, Laharl 54
  and Fenrich 343 (not in those packs): 3 / 3 / 2 -> 19 / 19 / 19 of 26.
- A hand / grip piece that the timeline draws over a body drawing now moves with that drawing's placement offset (`_shift_xform`);
  before, a shifted body showed its hand piece where the template had it.
- The staff attack (2061 / 2067, D5 weapon type 6) plays the source's `wand_atk` (106 ticks, the axe poses). Every shipped timeline
  file gained `front_wand_atk` / `back_wand_atk`; each sprite's slot was taken from the file's own mapping of the same sprite name
  (a rerun of `drpg_humanoid_timeline.py` assigns other slot positions on 5 of 28 looks checked: 60, 75, 96, 149, 171; the shipped
  mapping is the one the judge measured as right). The tool now keeps a file's `offsets` key when it rewrites the file. The shared
  table's 2061 / 2067 entries are copies of 2011 / 2017 (same key layout) and only a fallback.
- Not changed, measured: idle 6001 / 6007 (D5's 31-tick loop, built from matched wait drawings, against the source wait clip's
  51 ticks: pictures out of order and 10-14 px high), the jump (1051 / 1057 keep D5's hop, 24-39 px higher than the source at the
  apex), the hurt and stand back views (template placement, 3-14 px), timeline drawings for which the template has no cell (the
  previous drawing is held, e.g. Pleinair back attack_ax04).

### TECDRPG3 (2026-12-18): option `source_true` (jump on the source arc, stills and idle placed, resampled cells)

Approved for Dark Eclair (bundle unit 216) only: "keep her true to source" (the jump follows the source, new cells allowed).
`drpgmap.build(..., timeline=..., source_true=True)` / `outfits.create_drpg_character(..., source_true=True)` /
`tools/drpg_bundle_character.py --source-true`; off by default (the plain build is byte-identical to TECDRPG2).
- The source rig draws a body sprite into its node's rect size (`m_SizeDelta`, a clip curve), not at the sprite's pixel size. Most
  keys match; Dark Eclair's front cast `one_arm_up` (97 x 159 px) is drawn 97 x 152 (y 0.96), and the back jump's landing ticks
  35-39 draw `two_arm_up_jump03` at x 1.0769, y 0.9215 (same on Pleinair 148, Artina 92, Rozalin 56). The per-look offsets tool
  stores this as a third element `[dx, dy, [fx, fy]]`; the build adds a cell with that drawing resampled (nearest, as the client):
  `_scaled_cell`, placement key `draw_scale`. This, not a template arm piece, was the cast's 7-10 % outline difference.
- The jump (1051 / 1057, `ARC_CLIPS`): body = the source's drawings at the source's ticks (stand 0, squat 5, jump 15, stand 40,
  stop 41) plus a key every tick the look's measured placement changes (the source's own arc: about 40 px up at t25). D5's 1051 has
  no control key but its end (no landing or movement event), so only the end moves (31 -> 41). The template's hop is in the body
  keys and in the weapon / off-hand group nodes (cell-0 keys, the same 26 px); it is taken out of those groups and the body's arc
  put in, so the weapon keeps its place on the body (checked: group - body constant over the flight). Other nodes are re-timed by
  anchors on the drawing changes (`_segment_anchors`: squat 2 -> 5, jump 6 -> 15, landing 27 -> 40). Vanilla never keys the
  container node root+1 (0 of 135 humanoid animations), so the arc is not put there.
- Skill scripts use the jump as a pose library: 290 script.dat events set motion 109 (= 1051 / 1057) and 6530-seek it to a frame
  (frames 0-127; 2 is the most common), 117 times frozen there (6560 0). With the source timing a given frame shows the source's
  drawing at that tick (frame 2: stand; vanilla: stand-to-squat). How those skills look is a game / skill-preview question.
- Stand 1 / 7 and hurt 1061 / 1067 (`STILL_SOURCES`): one shift per motion, measured at the source picture, applied to every
  topmost keyed node of the motion (body, hand pieces, weapon and off-hand attachments) once (`_shift_motion`). The source damage
  clip also shakes the drawing 3-5 px every 2-5 ticks; the D5 hurt is a held still (length 0) and the shake is not added.
- Idle (`IDLE_SOURCES`): the source clock comes from the existing `rpgidle` repair (docs/RPG_IDLE_TIMING.md); the bundle tool now
  exports the unit's clock into `<out>/drpg-root/rpg-idle-sources/` with `--source-true`. `rpgidle.repair_sprite(shift=...)` moves
  the planted foot by the look's measured `{"0": [dx, dy]}` (the donor idle stood 9 px high front, 5 px back on Dark Eclair).
  rpgidle plants each frame by its own lowest-rows centre (`rpgidle.foot`); on looks whose wait frames change shape at the feet
  (Pleinair 148 back, Rozalin 56 front) single keys stay 5-17 px off: one shift per facing is not enough there.
- `tools/drpg_humanoid_offsets.py --per-look --source-true`: without `--refine` measures only motions the file has no offsets for
  (the others are kept); arc motions every tick, zeros kept. Dark Eclair: build, measure, build, refine, build, refine (scale
  appears), build, refine (converged: no change).
- Result, Dark Eclair 216 (26 judged motions): 19 -> 26 equal; per tick (not only key ticks) jump, idle and cast front/back all
  'same'. Bank: cells 178 -> 180, textures 3 (same sizes), palettes 5, transforms 1131 -> 1412, pivots 338 -> 383, keys 7090 ->
  7559, nodes and animations unchanged. Outfit looks built the same way in scratch (own art, no installed-art graft): Pleinair 148
  17 -> 23, Artina 92 19 -> 26, Rozalin 56 19 -> 25; cells +2..+4, Pleinair 148 textures 3 -> 5 (rpgidle synthesises two wait
  frames for it). The outfit stage route (`outfit_timeline.timeline_bank`) refuses a cell-count change, so the option is not wired
  there yet.

### TECDRPG4 (2026-12-18): the source's body movement between sprite switches (option `source_true`)

Sean on Dark Eclair's TECDRPG3 stage: hurt front / back "no movement in stage vs sources", fist front "missing hop in stage",
although the per-key-time judge called them equal. The judge sampled only the source's sprite switches; the source rig also moves
the body (`chara_img` anchored position; the weapon images move with it) while one drawing is held. Measured on look 216:

- The 106-tick weapon attacks (fist, sword, lance, axe, staff; front and back) rise off the ground on the held `walk01` drawing at
  ticks 83-97: up to 25 px (front) / 36 px (back) and 3 / 12 px sideways, no sprite change. Walk, cast, bow, gun, idle and the
  jump (already on its arc) do not move between their switches beyond 1 px.
- The damage clip (54 ticks, one drawing) shakes it 2-5 px about every 2 ticks for the whole clip. D5's hurt 1061 / 1067 is a held
  still (end key at 0).
- No body rotation or scale in any clip (the rig animates size only at sprite switches); weapon images rotate on their own (D5
  draws its own weapon item art; not carried).

What the build does (`d5lib/drpgmap.py`): `tools/drpg_humanoid_offsets.py --per-look --source-true --per-tick` (bank built WITH the
file's offsets) measures every tick of the timeline motions and of the hurt and writes, between the source keys, an entry wherever
the place changes (hold semantics: the place from that tick on; at a source key a missing entry still means no shift). With such
entries a timeline motion gets a body key at each of them (the drawing of the source key in force) and every other topmost keyed
node rides along by the movement since that key (`_ride`: weapon / off-hand groups and attachments, effects; inserted keys clear
the high flag byte so a 0x100 binding is not repeated, as vanilla follows a 0x100 key with 0x0 keys). The hurt (`TICK_STILLS`)
plays its measured place tick by tick on every topmost keyed node (`_still_ticks`) and its end key moves 0 -> 54 (the source
clip's stop, the last entry). A file without between-key entries builds as on tecdrpg3; the plain build (no option) is unchanged.

Double shake (not settled offline): her bank's reaction stubs (1071, 1081, 1141-1251 loop 0..3; 1261 held; back ids +6) show
1061 / 1067 through a 0x100 key whose own node does not move. The shake now plays inside each of them; whether the game runs the
nested hurt on its own clock (the full 54-tick shake) or on the stub's 3-tick loop (ticks 0-2 repeating), and whether its hit
reaction already moves the unit, only the game can show.

Result, Dark Eclair 216: every-tick judge 14/26 equal on the TECDRPG3 stage (12 false "equal" of the key-time judge: the ten
attacks with the hop and both hurts) -> 26/26 on TECDRPG4, converged after one measure / build / measure pass. Bank: cells 180,
textures 3, palettes 5 unchanged; transforms 1412 -> 2158, pivots 383 -> 421, keys 7559 -> 10536; nodes and animations unchanged.

### TECDRPG5 (2026-12-18): option `source_true` for the outfit packs

The 24 outfit looks of the 8 TECDRPG1 packs (Artina, Fuka, Killia, Pleinair, Pram, Rozalin, Salvatore, Seraphina) built with the
option, measured per look (build / `--per-look --source-true` measure / refine until no change / `--per-tick` until no change).
Every-tick judge, 624 motions: 609 equal on the shipped `anm<N>` (612 on the full-colour `source_<N>.anm`); TECDRPG2 stage 189,
installed 24. Offline only.

- **Stage route** (`d5lib/outfit_timeline.py` `source_true_bank`, `tools/drpg_outfits.py timeline --source-true`): the look is built
  on its own Disgaea RPG art; the installed art is not kept (the option adds cells, and the installed pages cannot carry them;
  the installed art's hand colour was TECDRPG3's front-hurt residue). The pack's files are written as `build` writes a look:
  `patches/outfits/source_<N>.anm` = the full-colour bank, `anm<N>` = its colour repartition (`colorvariants.repartition`) and
  `parts_<N>.json`, `anm<N+1>` = that with id N+1, the stand icons `anm<N+2>` / `anm<slot+2>` repainted where the pack has them.
  Bank shape changes per look (cells +2..+7, textures up to +6 small idle pages): installing them is a separate decision.
- **Offsets key**: the option's measured placements live in the timeline file's `offsets_source_true`; `offsets` keeps the
  TECDRPG2 per-look values the plain route uses (`drpgmap.look_offsets(table, source_true)`, the measure tool's `okey`). A file
  without the new key (Dark Eclair 216) reads `offsets` as before. The plain route builds byte-identically to tecdrpg4.
- **Tight-packed wait sprites** (source fact): some looks' wait atlases store a trimmed picture (`m_RD.textureRect` smaller than
  `m_Rect`; Seraphina 301 wait02: 104 x 176 at offset (42.0, 4.1) of a 170 x 180 rect; looks 265, 272, 292, 301, 306, 318, 388,
  405). Unity's UI Image draws such a sprite at its true size inside the rect at its padding (`Image.GetDrawingDimensions`,
  `DataUtility.GetPadding`), never stretched. The workspace source renderer (`Tools/review_evidence/rpgclipmap2.py` `padded`)
  now does so; before, the judge and the placement measurement compared the D5 idle against a picture 1.2-1.9 x too wide.
- **Idle per switch** (`d5lib/rpgidle.py` `repair_sprite(shift={view: {tick: (dx, dy)}})`, `drpgmap._idle_shift`): the source
  places each wait drawing by its rig; rpgidle plants it by its lowest rows, which is up to 4 px off where a drawing changes shape
  at the feet (Seraphina 234 front t20-29). `--per-tick` measures the idle at each source switch and writes an entry where the
  place changes; a file with only entry 0 builds as before.
- **Resampled cells sampled as the client does** (`drpgmap._phase_resample`): the client samples a sprite drawn into a rect of
  another size nearest at canvas pixel centres from the rect's edge; PIL's resize to a rounded size reads other columns (Seraphina
  60 back jump landing: 4.4 % of the outline). The measure tool now stores `[fx, fy, phase x, phase y]` (phases measured 0.0 on
  these looks); a 2-element scale (Dark Eclair) resamples as before.
- **Source drawings the template has no cell for** (`drpgmap._slot_cell`, option only): Pleinair's template has no back
  `attack_ax` position 2, so the axe / staff t55-74 kept position 1. A new cell (the previous drawing's record and in-place
  xform, the whole slot as placement); the per-look offsets place it.
- The three looks left here (Rozalin 149 and 212, Fuka 171) are fixed in TECDRPG6, below.

## TECDRPG6: labels by sprite name, layered idles, a better colour split (option `source_true` only)

- **A battle sheet no slot layout fits is labelled by the atlas's Unity sprite names** (`drpgscan.sheet_sprites`,
  `drpg.named_frames`, `drpgmap.regions(named=True)`, set by `build` only with a timeline and `source_true`). Slot (name, position) =
  the sprite of that name with the position-th lowest number (`attack_ax02` -> position 0); slot coordinates = the sprite's own rect.
  Needs the game's atlas bundle and UnityPy; a PNG rip has no names and keeps the silhouette guess (`matched_frames`), as does the
  plain route. Control: on look 56, whose sheets fit, the names give the same pose as the slots for every body slot (a few crops or origins differ by 2-12 px).
  Rozalin 149's back view: 11 motions wrong before, none after its offsets were measured again.
- **The wait clip can draw more than the body** (`rpgclips.composite_layers`, `export_unit(layers=True)`,
  `tools/drpg_idle_export.py --layers`): `back_parts` (hair) lies behind `chara_img`, `front_hand` over it, each with its own switch
  times; the export writes one picture per combination, in the prefab's order. Off by default. A layer not drawn in the body's own
  rect, or of another size, raises instead of being left out. Export again and remove the look's 6001 / 6007 entries from
  `offsets_source_true` before measuring.
- **`colorvariants.repartition(refine=True)`**: `_block_layout` gives every part one 16-shade row; a part with far more shades (Rozalin
  212's dark blue / white part: 400 shades, 677,000 px) loses colour. The part that loses most takes one unused row of the same
  palette and the kept shades move to the mean of what they draw. In the precise colour editor that part then has two rows. Only for a look
  whose timeline file has `"refine_split": true` (212).
- `tools/drpg_humanoid_offsets.py --per-look --only 17,1057`: measure these motions, keep the file's other entries.
- **Recolour presets and NumPy (TECDRPG7).** `recolor.ramp_transfer` unpacked 1-element arrays with `float()`, which newer NumPy refuses (2.4.4
  and 2.5.4 checked; 2.0.2 still accepts it). Fixed with `v[0]`; the numbers are the same. `derive_parts` used to catch any error and ship hue-matched
  presets. It now raises `colorvariants.PresetError` with the bank and the error, and `tools/drpg_outfits.py` exits with the failed looks. The
  kit's window sets `colorvariants.on_preset_error`: the look is kept with hue-matched presets, a message is shown, and the part info gets
  `"preset_fallback"`. "Color presets" on the Outfits page keeps the presets the outfit has when re-deriving fails.

## TECDRPG8: drawing repairs per look (option `source_true` only)

Adell's four sheets fit a slot layout (101 and 233: A, 126 and 166: B) and their wait clips draw one layer. Their timeline files had no
offsets at all; a measurement starts from `"offsets_source_true": {"_about": ""}`.

The every-tick judge allows 4% of the outline and a mean colour error, so small wrong areas pass it. The optional keys below, in a look's
timeline file, repair them. The steps run after the colour split, so no other texel, cell, page or existing palette entry changes.

- **`"hand_from_body": [motion ids]`** (`outfit_timeline.hand_from_body`; 101, 126, 148, 200, 216, 233, 257, 316, 384). In the stand, the front hurt
  and the sword and axe attacks the D5 template draws a loose hand piece over the body and the weapon's grip. Some sheets cut that piece
  for another pose: a glove over a bare hand, a wider gauntlet, an arm with a fur collar. Each such piece lies over exactly one body
  drawing at one place, and that drawing holds the hand already, so the piece takes the body's own pixels inside its own outline.
- **`"hand_outline": {motion: {tick: [dx, dy]}}`** moves that outline inside the piece's cell when the piece lies beside the hand
  (101, back sword: 12-16 px too low). Without it the piece would draw trousers over the grip. Check it with the piece drawn alone.
- **`"light_details": true`** (`colorvariants.light_details`; 126): near-white details the split drew dark (the teeth of a black figure were
  labelled as a blend of their surroundings, one dark entry for 27 shades) get up to 16 entries in a free palette row, the same in all five
  colours (`"keep"` in the part info).
- **`"drop_faint": level`** (`outfit_timeline.drop_faint`; 233, 257, 316, 384): texels with alpha `level` or less (of 255) in the full-colour bank become
  empty. Compression blocks of alpha 9-48 beside thin strands were merged into a shade of alpha 133 and drew dark squares.
- **`"skin_details": true`** (`colorvariants.skin_details`; 166): a patch of skin filed as a detail (ear, ankles) joins the entry of the same
  colour in her skin's part, so it follows the skin in colours 1-4.

TECDRPG10 (Pleinair 257 Archangel, 316 Formal): 257 uses `"drop_faint": 110`, not 48. Her white halo has a translucent edge (alpha 50-110) that
the split made solid, so it was drawn about a pixel too wide all round.

**Idle layers again (`tools/drpg_idle_export.py --layers`).** Pleinair's front wait sheets are tight-packed: each sprite is cropped, with its place in
`textureRectOffset`. `rpgclips._full_rect` puts each crop on its full rect before layers are joined (before, the export refused them). A clip can also
name sprites for a node it never shows: 257's `back_parts` is a whole second body with `m_IsActive` 0 throughout, while 316 shows the same node (the
hands and bouquet, drawn over the body). `rpgclips._hidden_layers` leaves such a node out and refuses one that is switched on and off.

To find such areas: `Tools/review_evidence/drpg_drawing_faults.py` in the D5 workspace (largest wrong connected area per motion).

## DRPGGRIP1 (2026-12-19): weapon holders, option `drpg_source_grips`

Format facts (read from the JP unit prefabs and clips with `Tools/source_readers/drpg/hierarchy.py`; prefabs 1 and 10002 have the
same holder tree):

- Every humanoid prefab has two holders, `weapon_front` and `weapon_back` (RectTransform 80 x 160, pivot (0.5, 0)); the clips key
  their position, rotation and scale (including a (1, -1) flip). Children are anchored at the holder's rect centre.
- Under each holder: `base` (the clips toggle it: it decides which holder draws) with the type pictures `base/sword`, `spear`,
  `arrow`, `ax`, `wand`; `gun_base` (moved and turned by the gun clips) with `gun front` / `gun_back`; `handle/handle01..03/<type>_handle`
  (hilt pieces, the clips toggle handle01..03); `gun_hundle`; `arrow_handle`.
- The type pictures are inactive in the prefab and NOT keyed by any clip: the game switches on the equipped type's picture
  (`CharacterAnimationController.DispWeapon`, `AnimationWeapon.SetObj`) and loads its sprites by name (`1_0` picture, `1_1..1_3`
  handles) from `atlas/weapon/<type>/<visual id>` (types 1 sword, 3 spear, 4 bow, 5 gun, 6 axe, 7 wand; 2 gloves, 8 claws, 9 medal
  have no atlas and no picture node: D5 fist).
- The holder pivot is the hand: each picture sits at a fixed offset from it (prefab static values, Unity y up): sword (0, +80),
  spear (0, +86.4), bow (+15.4, +57.3), axe (-3, +48), wand (0, +85), gun front (-6, +18) under `gun_base`.

`d5lib/drpggrips.py` maps a source picture frame P (D5 bank coordinates: the comparator's `render_d5` convention, ground =
the shadow's anchored y, back views mirrored) to the D5 weapon node: `E = P . [[1, 0, gx], [0, -1, gy]]`, (gx, gy) = the holder
pivot in the picture's frame, so the model's grip lands on the hand and its blade-up axis (-y) along the picture's +y. The
D5 models are the base ones (3100-3600, grip on the origin); a key's param picks a model animation and the picture shift of
that animation against the canonical one (sword 11, spear 21, bow 41, gun 21 (front and back picture), axe 11, staff 11) is taken out
(`param_offset`: tip-aligned for long weapons, box centre for bow / gun). The sword grip is 5 px further toward the pommel
(silhouette fit of model 3100 on the source sword + hilt, IoU 0.58); the other types' source art is too unlike the D5 models
for a fit, so their grip is the pivot.

`tools/drpg_source_grips.py` writes `d5lib/data/humanoid_grips_src/<look>.json` (per weapon-attack motion 2011..2067: rows
`[tick, a, b, c, d, x, y, shown, lerp, gun picture]`, rows that linear interpolation reproduces within 0.35 px / degree dropped).
With `--drpg-humanoid-timeline --drpg-source-grips`, `drpgmap.build` rewrites the weapon node of those motions (`drpggrips.apply`):
world matrix per tick = the source mount, shown / hidden as the source shows the weapon, template param and colour kept, extra
same-id nodes (D5's parent swap) hidden. Without the timeline the option does nothing (a template tick is not a source tick).
`tools/drpg_grip_audit.py` is the gate (bank vs data file, or with `--rpgclipmap2 --assetbundle` vs the prefab recomputed).
