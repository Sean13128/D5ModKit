# `d5view` — offline viewer and inspector for skills, sprites and effects

`tools/d5view.py` plays a Disgaea 5 skill (or a raw script event, a normal-attack event, a sprite animation or an
`Effect.dat` model) **offline** with the kit's own simulation and GPU renderer, into the game's 1280 × 720 / 60 Hz
picture, with no game process and no window.  It is a **kit render**, not a game capture: everything the kit models
is drawn the way the preview draws it, and `d5view audit` lists what the preview still ignores.

The same pipeline is what the Skills & Animations page's **Timeline editor** uses (`d5lib/choreo` → `d5lib/stage`
→ `d5gui/skilledit/glrender`); `d5gui/skilledit/headless.py` is the windowless front end for tools.

## Quick start

Run with the kit's Python (from the kit folder):

```sh
python tools/d5view.py inspect 10533                      # what Flonnezilla does (no rendering)
python tools/d5view.py skill 10533 out/flonnezilla --gif  # 1280x720 MP4 + sheet + gif + manifest
python tools/d5view.py skill 15016500 out/flonnezilla --event   # a raw script event id
python tools/d5view.py attack sword out/normal-sword      # event 12000100 (normal attack, weapon type 1)
python tools/d5view.py sprite Killia out/killia --motion 201 --weapon sword --view both --gif
python tools/d5view.py effect 1418 out/fx1418 --gif       # an Effect.dat model on a neutral stage
python tools/d5view.py audit                              # rank preview gaps over all vanilla skills
```

`--game DIR` selects the game folder (default: the configured game / Steam install).  `--mod DIR` overlays a mod
folder **even when it is not installed** (a staged pack: `--mod Builds/.../mods/D1C_Unique_2200`), `--no-mods`
ignores the kit's enabled mods (use with a clean source copy), and `--kit DIR --profile NAME` chooses whose enabled
mods/backups are read.  A skill's `SKILL` is its `magic.dat` id; `--event` treats it as a script event id.

### Output files

* `preview.mp4` — H.264, native size (default 1280×720) at 60 fps (or 60/`--every`), no audio.
* `preview.gif` — with `--gif`; converted from the MP4 (default 30 fps, 640 px wide, `--gif-fps`, `--gif-width`).
* `sheet.png` — evenly spaced frames with tick / second captions (`--sheet-n`, `--sheet-cols`, `--sheet-scale`).
* `manifest.json` — inputs, mods, rendered tick range, outputs and the full `inspect` report (motions and animations,
  effect slots and clips, camera/screen commands, hits, sound cues, preview-ignored commands).
* `--frames-dir DIR` saves every rendered frame as PNG.

Rendering needs a real OpenGL 4.1 driver.  On macOS the default cocoa platform gives a windowless offscreen GL
context (`QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM=1` is set by `headless.py`); **do not** set
`QT_QPA_PLATFORM=offscreen` (Qt's offscreen platform has no OpenGL).  `--every N` renders every Nth tick (MP4 fps =
60/N); `--start` / `--end` cut a tick range.  The editor's hit-panel overlay is **off** by default (the game does not
draw it during a skill); `--area` shows it.  The flat stage (`--flat`) has no floor grid.

## What it shows

* **Skill** — the wrapper's choreography: camera (aim, zoom, turn, lens, shake), caster and target motions (with the
  shared humanoid motion set bound to the class's own bank, chains and weapon grips), scene-created actors and copies,
  effect slots (models, textures, blending, flipbooks, billboards, node animation, depth/queue), particles, screen
  fades and backdrop, the battle map (map 101 by default; `--map`, `--panel`), and target placement from the skill's
  area (`--dist`, `--enemies`).  By default one enemy stands on the first hit panel; `--enemies all` puts one on
  every hit panel.
* **Normal attack** — events `12000100`…`12000800` (weapon types 1 sword, 2 fist, 3 spear, 4 bow, 5 gun, 6 axe,
  7 staff, 8 other); the weapon model is put in the hand (except fist/other).
* **Sprite** — a battle sprite bank's animations: listing shows each animation id, the animation it really shows after
  a flag-5 stub chain (`shown`), length, loop, layers and chain target.  `--motion N` renders the motion the preview
  picks for motion N (front/back; side by side with `--view both`), with `--weapon` and `--palette`; `--anim ID`
  renders that animation id as authored; `--all` renders every animation.  Sprites are composed with point sampling
  like the game (see below); a red line marks the sprite's y = 0 foot line.
* **Effect** — an `Effect.dat` model's own animation on a neutral dark stage, framed to its bounds; listing prints its
  parts, meshes, textures (format, size, layers) and animation length/loop/nodes.
* **Audit** — simulates every vanilla skill and ranks commands in the skill's own events that the preview does not
  model, with op counts and affected skill counts.  It is the live, regenerable list of preview gaps.

## Accuracy changes in the shared preview

These are in `d5lib/stage.py` and `d5gui/skilledit/glrender.py`, so the GUI's timeline editor and `d5view` both get
them.  Evidence addresses are Disgaea 5 (PC) functions from the decomp / Sorrow research.

| Change | What the game does | Where |
|---|---|---|
| **Sprite sampling** | Indexed ANM textures (`fmt` byte 0 = 9) are sampled **POINT**; 32-bit ANM pictures and OBF effect textures keep **LINEAR** (`anm_flush_draw_packets 0x1402f3650`: `tex[36] == 9` clears the filter bit, else anm_force_linear_filter sets it). The preview used LINEAR for every sprite, softening/moving edges when scaled. | `glrender.texture_nearest`, per-record filter in `Batch` / `_draw` / `_state`; `_actor` and `_screen_actor` split records by filter |
| **Whose animations an actor plays** `cmd_6405 a, N` / `6402 a, class` | `unit_bind_anm_owner 0x14014dfd0`: the shared humanoid motions only when the class's char.dat row says so (+0x386 = 0). `6405` (picture file N) and `6402` with a number no class has always play the file's **own** animations, its first one for an unknown id (`anm_actor_select_motion 0x1402f4ba0`). For a class with a row the viewer still guesses its set from the number of animations in the file. Every Disgaea RPG attack is one such actor playing animation 21, an id the shared set also has. | `stage._h_anm`, `Actor.own`, `glrender.sprite_look` / `own_anim` (VIEWOWN1) |
| **Glows and mesh cells** | A cell's blend mode (high byte of `unk2`: 2 / 3 added, 4 multiplied) and a mesh node's centre point, texture offsets and corner colours (`docs/ANM.md` section 9). | `glrender.cell_blend`, `item_triangles`, `grips.evaluate` keeps `DrawItem.ext` (VIEWOWN1) |
| **Which colour set an effect shows** `cmd_3c30 slot, -, n` | The handler (`0x14017a970`) stores `n` on the effect object (+0x188); `obf_object_draw 0x140300950` hands it to the submesh draw, which takes picture `min(n, count - 1)` of the texture. The loader `0x14030fff0` counts the pictures by size, in any format. Converted Disgaea 4 models keep their palettes that way in ARGB; until 2026-12-28 the viewer only did this for two-channel pictures and drew set 0 (blue claws for red ones in Death Scratcher). | `glrender.tex_layers`, `ModelGPU.rgba` |
| **The game's own effect pictures in colour** | Texture format 0x0c is ARGB4444, not brightness + alpha: its two bytes are A R and G B, four bits each, and its "layers" are the colour sets. Checked on colours seen in the game: Burn Down's fire (101) turns from white to orange, 107 and 119 are orange, 1501's heart is pink-red. Drawings made before 2026-12-28 show these effects grey or white. | `obf.Texture.to_image` |
| **Fade colour** `cmd_2800` | `fade_set_color 0x140177a50` stores RGB; `fade_draw 0x1403f8fe0` uses that colour for a **negative** fade level and black for a positive one. **128 = full**, as for the level: Burn Down (29006) sets 127, 127, 127 and its recorded flash measures (253, 253, 253). Until 2026-12-28 the preview divided by 255 and drew every white flash grey. | `stage._h_fade_color`, `Screen.fade_color`, `glrender.build` |
| **Map visibility** `cmd_5030` | `map_visible_set 0x1401839c0` layer 0 toggles the terrain map. | `stage._h_map_visible`, `glrender._draw_map` |
| **Unit destroy** `cmd_6420` | `unit_destroy_actor 0x14014f0e0` clears the alive flag; the unit stops drawing. | `stage._h_destroy`, actors `exists` / `destroyed` |
| **Secondary scale** `cmd_65b2` | `unit_scale2_set 0x14016ed30` tweens the post-rotation local scale pair (owner +60/+62; e.g. giant squash). | `Actor.scale2`, `stage._h_scale2`, `glrender._actor` (applied after the sprite's own turn) |
| **Shadow size** `cmd_6478/647c` | `unit_shadow_size_set 0x14016b3c0` / `_fade 0x14016b57c` tween the shadow quad's W/H (`operand/1000 × 5.0`; 1000 = default).  The preview used a fixed shadow. | `Actor.shadow_k`, `stage._h_shadow_size`, `stage._h_shadow_size_fade`, `glrender._shadow` |
| **Facing commands** `cmd_6730/6738/6740/6750` | `unit_face_tile`, `unit_face_point`, `unit_face_copy`, `unit_face_reset` turn the unit (or copy/reset its facing); this selects the front/back view and mirroring. | `stage._set_dir`, handlers; `Actor.dir0` |
| **Effect aim** `cmd_3c6c/3c77` | `effect_rotate_toward_impl 0x140178f10`: turns the world delta back by the cast direction (case index `-(facing/90) % 4`; facing 90: `(x, z) -> (-z, x)`), then `pitch = atan2(-dy, hypot(dx,dz))`, `yaw = atan2(dx, dz)`, adds `rx, ry, rz` (mirror switch 2 negates `ry/rz`), tweens rotation A (`3c6c`) or B (`3c77`); zero frames snap. | `stage._fx_aim_angles`, `_h_fx_rot_toward` |
| **Effect facing turn** `effect_position_and_setup 0x1401794b0`, `obf_object_update 0x1402ff650` | see "Which way an effect is turned" below | `glrender.effect_rotation` |
| **Scene-graph node transforms** `cmd_6c10/6c14/6c18/6c1c/6c20/6c40/6c44/6c48/6c4c/6c60` | `node_local_matrix 0x1402e66f0` / `node_push_transform 0x1402e6e00`: per-object euler (`6c10…6c1c`) and scale (`6c40…6c4c`) tweens with geometric curve + steps, euler order (`6c20`, mirrored `{3,2,1,0,5,4}` on odd quadrants — **not** a sprite direction), inherit-parent flag (`6c60` — **not** visibility), and `S(q)` / X-Z swaps from the scene facing; attached actors/effect slots inherit parent rotation/scale into their offsets and world matrices. `6c04` keeps world position via the inverse parent matrix. | `Stage.node_*`, `Tween3`, `node_matrix`, `_h_node_rotate`, `_h_node_scale`, `_h_node_order`, `_h_node_inherit`, attach handlers |
| **Effect transform links** `cmd_3cbc/3cbd/3cbe` | `3cbc` all four flags, `3cbd` rotation propagate/inherit (`slot[849]/[851]`), `3cbe` scale propagate/inherit (`slot[848]/[850]`) — **not visibility**. Propagate exposes the slot's own size/rotation B through `node_local_matrix`; inherit multiplies the instance scale / adds the parent's accumulated euler to rotation B. | `stage._h_fx_links`, `Stage.fx_scale`, `Stage.fx_rot2`, `glrender._effect` |
| **Object movers** `cmd_41a0/668a/6684/4180` | `41a0` (`world_obj_move_to 0x1402e4160`) moves an effect slot to an absolute script position; `668a` is **move between two anchors** (`blend*A + (1-blend)*B`, `blend = op3/1000`); `6684` / `4180` start a quadratic Bézier path (`world_obj_move_path 0x1402e4530`, control point `base + radius*(u cos θ + w sin θ)`, frame schedule, f32 coast at `t>1`; units read the sweep one frame late, slots do not). | `Stage._start_path_move`, `PathMove`, `_h_object_move_between`, `_h_object_move_path`, `_h_actor_move_curve`, `_h_actor_move_abs` |

`3c98` stores a slot field nothing reads (`0x14017c640`), so it is treated as non-visual. `5020` scene tint is not
applied to avoid double-tinting with the already-modelled map colour `2820`. Uncertain/cosmetic commands are **not**
guessed: 3D map-object units (kind 2), `screen_noise` (`2814`), message windows (`6e2a…`), `unit_part_visible_set`
(`64a2`), `unit_appearance_clone` (`6515`), `unit_equip_anim_play` (`6404`), particles' remaining emitters/tweens,
and the remaining items `audit` prints stay in `audit` rather than changing a picture on a guess.

## Which way an effect is turned (ATTACKVIEW3, 2026-12-26)

The rule: an effect model is turned by its own rotations first (A: `3c64` / `3c66` / `3c68` / `3c6a` / `3c6c`, then B:
`3c70`…`3c77`) and then, as a yaw, by the cast direction: `scale * A * B * Ry(facing * 90) * translate`.  A script
turn is therefore relative to the caster's forward; it is the same picture relative to the cast direction at every
facing.  Camera-facing (billboard) models take no yaw in the game; the preview still turns their node places by the
facing (see "Which models face the camera").

| Statement | Evidence |
|---|---|
| `inst+524` is set to the scene facing for every effect played, whatever actor it is anchored to | decomp: `0x1401794b0` |
| the yaw is applied after rotation A and B, with `+z -> +x` at facing 90 | decomp: `0x1402ff650`, matrix at `0x14030056b`..`0x1403005cf` (disassembly) |
| `3c64` stores its degrees unchanged but for the mirror flag (negates ry, rz) | decomp: `0x14017b4c0` |
| effect aim turns the world delta back by the facing | decomp + disassembly: `0x140179191`..`0x1401791ed` |
| facings 0 and 1, effects anchored on actor 11256 (skill 29108) | game recordings, both cast directions |
| facing 0, effect anchored on the caster 1256 (skill 29146, with and without `3c64 ry=-90`) | game recordings |
| facing 1 for effects on the caster; facings 2 and 3 for any effect | **no recording**; decomp only |

Recording direction to `--facing`: a cast toward +y (caster panel to target panel) is facing 0, toward +x facing 1
(`carry_throw_facing_angle 0x1402d8d60`: `atan2(dx, dz)`).

ATTACKVIEW2 had read the sign of the aim's case index the wrong way round and then turned every effect the opposite
way so that aimed effects came out right.  Aimed effects looked the same; every other effect was drawn 180 degrees off
at facings 1 and 3.

## How long an effect plays (2026-12-28)

`stage.Slot.play` is the game's rule: `effect_pool_update 0x1401a9110` (range and hold), then `obf_object_update
0x1402ff944` (step and plays).  A finished effect is not drawn (`0x140300950` wants +0x1ce).

| Statement | Evidence |
|---|---|
| shown backwards, an effect starts on the range's last frame, or the model's when none is given | decomp: `0x140179b00`, `0x140179ee0`, `0x14017a380`, `0x14018e980` |
| the plays count down in both directions; below frame -1 a backwards effect ends or starts again on the last frame | decomp: `0x1402ff944`; recording of 29201 (its wipe is gone when the sky appears) |
| the 11th and 12th value of `3c18` / `3c22` are a hold: stop at this frame for so many frames | decomp: `0x1401a9110`; recording of 29201: `17, 19, 18, 3000` keeps clouds, arrows, rings and the light column on screen |
| first = last (not 0) holds that frame for good | decomp: `0x1401a9110` |
| `3c90` sets the speed as value / 1000 | decomp: `0x14017d2d0` (the preview had / 990) |

Pictures drawn before this date lack every held effect after a few ticks: 26 installed packs use the hold.

## Which models face the camera (ATTACKVIEW5, 2026-12-26)

The rule: the billboard mode of an effect model is the **signed byte at ObjectDef+0x10** (not the 32-bit word the
preview used to read).  1 faces the camera, 2 stands upright (world up stays up) and turns with the camera, every other
value leaves the model in the world.  `cmd_3cd8` overrides it when the value is not -1.  A single part also faces the
camera when its section-6 byte +0x0C is **exactly 1**, and only in a model whose file byte is 0.

| Statement | Evidence |
|---|---|
| the mode is one signed byte at ObjectDef+0x10 | decomp: `obf_object_update 0x1402ff650`; game recordings: converted models with a padding byte set and mode 0 are world models (29028 walls and pot, 29008 chest, 29212 block) |
| mode 1 = camera axes | decomp; recordings are consistent with it, none isolates it (the preview already did this) |
| mode 2 = horizontal camera right, world up, horizontal forward | decomp; game recordings (29186, 29170; 29205 and 29209 closer overall with worse windows, below) |
| the roll of a mode 1 / 2 model is about the view direction, right toward up | decomp; game recordings (29170) |
| other file values (3 and up, negative) leave the model in the world | decomp only; no shipped or installed model has one |
| override -1 = the file's mode; 0 turns the model's and its parts' billboards off; 1 / 2 replace the file's mode; above 2 = none | decomp only; no recording separates an override from the file value |
| part byte exactly 1 (2 and above do nothing), tested only when the FILE byte is 0, wins over an override | decomp: `0x1402fd4a0`; game recordings of skills that use effects 614 and 1301 (29028, 28151..28153, 29013) show no contradiction, but do not isolate the byte |
| `cmd_3ca5` (screen-space path) switches billboards off | decomp only |

Bytes +0x11..+0x13: +0x11 is the uv scroll interval, +0x12 and +0x13 are padding the game does not read for this.
No stock model has them set; D4 conversions carry 0x42 in +0x12 and DD2 conversions 0x12 / 0x70 / 0x71 / 0x7d, which
is why the word reading made their world planes face the camera.

Since 2026-12-28 the whole mode 1 / 2 model, node places included, lies on the camera's axes with model z away from the
viewer, as `0x1402ff650` has it.  A flame lifted inside its model therefore does not come nearer as it grows: in the
recording of 29006 the caster stands solid in front of his flame, and before this he faded out inside it.  This had been
held back since ATTACKVIEW5 because a plane covered the screen in 29201 and 29209.  That was effect 10063, a wipe shown
backwards, which the preview never ended (next section).

Where the preview still differs from the decomp:

* A part that billboards by itself rolls in the game by minus the summed z rotation of its nodes and drops their other
  rotations; the preview keeps the node rotations and uses the slot's roll.
* `Anim.frame_of` (software preview only) still loops when the word equals 1.  The game loops by a script flag, not by
  this field.

Some frames are further from the recording with the correct mode than with the wrong one.  The effect cull
(0x1401a8f50, evaluated at the slot's origin) would not drop any of the objects concerned.  None of the four is settled:

* 29007: the converted water plane 9072 is in the recording, but its far edge is about 100..165 pixels (of 540) lower
  there than in the preview, and the floor that covers it in the game is not drawn (below).
* 29205 ticks ~685..721: the upright model 10083 covers the floor.  At tick 397 it fits the recording; later the
  recording shows no veil over the floor.
* 29209 ticks 1069..1105: model 10122 is a world ring by its file byte; the recording shows none.
* 28153 tick 517: the preview's burst (9666) is in the recording only from about tick 559, so this frame is probably
  compared with a moment before the game drew it.

### Known gap: map objects a skill places are not drawn

`cmd_5048` (`map_object_place`) builds a block of floor at an actor, `cmd_5050` removes it; `cmd_5030` layer 1 shows
or hides those blocks.  The preview draws none of them.  In 29007 the battle map is hidden from tick 27 and the
recording has no floor at ticks 96..156, then a floor from 216 (the command is at 207) to 871: that floor hides what
is below it in the game and not in the preview.  28153 places blocks too (ticks 173 and 248).

## How the camera is built and turned (ATTACKVIEW4, 2026-12-26)

The camera has three angles: pitch, yaw, roll.  The game builds `Rx(-pitch) * Rz(-roll) * Ry(-yaw)` (row vectors,
map frame, y down) and takes the three rows as right, down on screen, and eye-to-target.  The roll sits **between**
pitch and yaw, so it is not a turn about the view axis: a camera at pitch p with roll 180 looks along pitch -p with
the picture upside down.  `3268 frames, a, b, c` turns TO pitch `30 - a`, yaw `view yaw - b`, roll `-c`; the mirror
switch 0 negates b and c.  A turn TO (`3268`, `3290`) goes the short way round in each angle; a turn BY (`3260`,
`3280`) goes the whole stated amount.

| Statement | Evidence |
|---|---|
| matrix order and the signs of all three angles | decomp + disassembly: `camera_build_view_matrix 0x140309c70`, `mat4_multiply 0x1402ebc60`; game recordings' camera block: the matrix at +0xd0 equals this formula from the angles at +0x180 on every frame read, at roll 180 (29028), roll 1..24 (29212), -1..-50 (20402), -1..-25 (20271), -2 (29000) |
| `3268` operands, mirror switch 0 | decomp: `script_cmd_camera_rotate_script_relative 0x140167e80`; recorded angles of 28182 (cast facings 0 and 1) |
| short way for turns TO | decomp: `camera_rotate_to_absolute_rad 0x14043cfe0` |
| no wrap for turns BY | decomp: `0x14043de90` (3260), `0x140168140` (3280) |

The basis change does not alter a picture with roll 0; the mirrored `3268` and the short way round can.

### Known gap: the game culls effect instances, the viewer does not

`scene_effects_draws_culled` (0x1401a8f50) skips an effect instance when `inst+0x21c != 0`, `inst+0x18b != 1`, and
either the cosine between the camera's forward and the direction to the instance's position is below 0.4 or the
distance is below 20. `inst+0x21c` is set to 1 when an instance is allocated (author's note, Sorrow research); whether
anything clears it was not checked. `inst+0x18b` is the flag `cmd_3ca5` sets. No recording with the cull off exists, so
the viewer is left as it is: an effect whose origin is behind or far to the side of the camera stays in the viewer's
picture and can be absent in the game (29028 from about tick 1132, the lava in effect slots 51 to 53).

## How it is built

* `d5lib/choreo.py` runs the skill's script events (`call_event`, waits, branches, loops, variables) and records every
  command with its frame.
* `d5lib/stage.py` (`StageSim`) replays the commands into a stage one frame at a time: camera, actors (motion clocks,
  face/turn/pixel offset/scale/scale2/shadow, copies, attachment), effect slots (show/size/rotate/colour/blend/queue/
  frame), screen state and particles (`d5lib/particles.py`).
* `d5gui/skilledit/glrender.py` (`Assets` + `GLRenderer`) draws the stage with OpenGL 4.1 in the game's order: screen
  backdrop, map, sorted draw queues, effect model pieces with the game's blend modes, particles, units and their
  sprites, cut-in portrait rules (bars/dim/2-3 size) and the fade.
* `d5gui/skilledit/headless.py` makes the offscreen context/FBO, wraps a skill or event in a `SkillView`, reads back
  RGB frames, and composes sprite cell images (`compose_items`, point-sampled by default).
* A motion the sprite's file lacks is drawn as in the game: the file's first animation, which in nearly every file is empty,
  so the figure is gone for those ticks.  `inspect` marks such a motion (`d5lib/skillmotions.pick_anim`, EVENTCLASH1).
* `tools/d5view.py` is the CLI: skill/event/attack, inspect, sprite, effect, audit, and the ffmpeg/PNG/sheet writers.

## What the kit still cannot show offline

`d5view audit` is the measured list.  At the time of writing the largest classes are: 3D map-object units (char kind
2) and `map_object_place` (0x5048), message windows (0x6e2a…), screen noise/overlays (0x2814, 0x2860, 0x2870),
scene tint (0x5020), appearance clones (0x6515), unit part visibility (0x64a2), `unit_equip_anim_play` (0x6404),
`unit_dir_copy_facing` (0x6514), some particle variants (`44b0`, `44dc`, `44de`, `4419`, `44a0`), `object_orbit`
(0x6650), and remaining screen/camera follow helpers (`0x3200`, `0x2860`).  Sound is listed in the manifest/inspect report but the
MP4 has no audio track (the GUI timeline editor plays sounds and voices live with the kit's mixer).

The renderer uses the kit's bilinear atlas shader for effect textures and point sampling only for indexed ANM
sprites, matching the game's sampler rule; nearest-pixel UI/HUD widgets are not drawn (the preview has no HUD).
