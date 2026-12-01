# Disgaea 5 Complete (PC): maps, stages and 3D objects

Code: `d5lib/mapfile.py` (.hex/.chr/.gop, map packages, dungeon.dat stage list, preview render),
`d5lib/obf.py` (.obf 3D container, textures, OBJ export), `d5lib/lzs_compress.py` (LZS compressor).
Research scripts and output: `_research/map/` (`render_maps.py`, `mesh_preview.py`, `dump_units.py`).

Confidence tags: **[H]** verified against the exe loader or across all files, **[M]** consistent
statistical or visual evidence, **[L]** a guess.

## 1. Where things live

```
Data/Map/Map_JP.dat (NISPACK, obfuscated)        448 maps: base set
Data/Map/Map_EN.dat / Map_FR.dat                  10 localised replacements (map30001-30009, map40008)
  mapNNNNN.lzs      LZS, header ext 'pac'
    pac:  mapNNNNN.hex  terrain grid                    (~35-70 KB)
          mapNNNNN.chr  unit placement                  (16 + n*592 bytes)
          mapNNNNN.obf  3D terrain mesh + textures      (0.5-20 MB)
          mapNNNNN.gop  geo panel list                  (49168 bytes)
Database/Database_0.dat/dungeon.dat     stage list: stage -> map id, base panel, names
```
Map id groups: `001xx-029xx` story episodes / postgame / DLC stages (xx = stage, x21/x25 = demo maps),
`04001-04002` Baal, `05001`, `21001`, `30001-30009` Pocket Netherworld hub (no units), `400xx/401xx`
item-world and "Carnage" rooms, `41001`, `50001-50002`, `60001-63011` and `70101-71705` item-world /
random-floor building blocks (1x1 to 17x17 pieces, no units), `80001` reward room.
The engine builds file names with `map%05d.%s` **[H]**; `MapPackage.from_archive(id)` reads EN first, then JP.

The pac member order is always hex, chr, obf, gop **[H]**. `d5lib.pac.write_pac` reproduces it
byte for byte. Inside the pac each member is padded to 16 bytes, so the obf's own size field is 0-12
bytes smaller than the member **[H]**.

## 2. `.hex` terrain grid (loader: `0x1402272d0`, called from the map loader `0x14053f0b0`)

All 458 files are version 6. The loader also accepts versions 3, 4, 5 and 7 with different
layouts **[H]**. `map70601.hex` is made of 3 blocks back to back; the others have 1.

| off | type | field | notes |
|---|---|---|---|
| 0x00 | u32 | version | 6 **[H]** |
| 0x04 | u32 | W | grid size along x (≤128) **[H]** |
| 0x08 | u32 | H | grid size along y **[H]** |
| 0x0C | i32[5] | motion_ids | obf motion index played on terrain objects 0-4, -1 = none (used by `0x140239ec0`) **[H]** |
| 0x20 | 0xD0 bytes | env | light/camera block: direction vectors (±0.707), ambient 0.1, diffuse 1.0, 0.7, 5.0, 256, 512 …; env+0xC0/0xC4 = i32 315, 90 (camera yaw/pitch?) **[M]** |
| 0xF0 | f32[(W+1)(H+1)][4] | corners | per panel 4 corner heights, row = x (stride H+1). The last row and column are padding **[H]**. Heights are negative-up: mesh Y ≈ −height (checked against the .obf, mean error 0.2) **[H]**. Corner order is probably (x0,y0),(x1,y1),(x1,y0),(x0,y1) **[L/M]** |
| +0 | u8[128][128] | flag_a | only 22 non-zero cells in the whole game; meaning unknown **[L]** |
| +0x4000 | u8[128][128] | no_panel | `[x][y]==1` means no panel (hole or outside). Movement/placement code rejects these cells (`0x140147e6c`, `0x1406fcdf0`). A new-map init sets the W×H area to 1 **[H]** |

Coordinates: grid x → mesh +X, grid y → mesh +Z, 1 panel = 12 units, one height step = 6 units
(correlation 0.2 vs 13.6 for the swapped axes) **[H]**.

API: `HexFile(bytes).blocks[0]` → `HexBlock` with `.width .height .motion_ids .env .corners
.flag_a .no_panel`, `elevation()`, `has_panel(x,y)`, `set_height(x,y,h)`, `resize(w,h)`, `to_bytes()`.

## 3. `.gop` Geo Panels

| off | type | field |
|---|---|---|
| 0x0000 | u32 | count of live entries **[H]** |
| 0x0004 | u8[16384] | x **[H]** |
| 0x4004 | u8[16384] | y **[H]** |
| 0x8004 | u8[16384] | colour **[H]** |
| 0xC004 | 12 bytes | zero |

385 maps have count 0. Entries past `count` sometimes hold stale editor data; it is kept as-is, and
`set_panels(..., clear_stale=True)` zeroes it. `map00121.gop` is 98320 bytes of zeros, and the extra
data is kept raw.

Colour codes: 1..6. In the geo-panel texture tables of the exe the order is Red, Green, Blue, Yellow,
Purple, Cyan, so we read the codes as **1 red, 2 green, 3 blue, 4 yellow, 5 purple, 6 cyan** **[M]**.
Geo *symbols* use the same codes, with 0 = clear/colourless. In the symbol-colour vs
panel-under-symbol table, codes 1-4 match their own colour most often **[M]**.

API: `GopFile(bytes)`: `.panels()` → [(x,y,c)], `.set_panels(list)`, `.color_grid(W,H)`,
`.set_color_grid(grid)`, `.to_bytes()`.

## 4. `.chr` units (enemies, NPCs, map objects, Geo Symbols)

Header: `u16 version (=1), u16 count, 12 zero bytes`. Records are 592 bytes (0x250). Four demo
maps (map00121/00421/00721/00825) use an older 436-byte record. It shares the first 0x10 bytes; the
rest is kept raw. The engine reads the count with a cap of 255 **[H]**. The field sizes come from the
spawn-struct initialiser at `0x1404da2bf` **[H]**; the meanings are cross-checked against DB tables.

| off | type | field | meaning |
|---|---|---|---|
| 0x000 | u32 | slot | unit number (1..n) [M] |
| 0x004 | u32 | char_id | **char.dat id** (id at char.dat record+0xD0). Classes 10-2xxx, 4810/4811 = Geo Symbol "GS", 5000-5299 objects (boxes, bombs, pillars, treasure, level spheres), 5260/5261 item symbols, 5400+ NPCs **[H]** |
| 0x008 | u16 | level | **[H]** |
| 0x00A | u16 | facing | degrees: 0 = +y, 90 = +x, 180 = −y, 270 = −x (spectator rings face the centre) **[M/H]** |
| 0x00C | i16 | x | panel x, −1 = not on the map at start **[H]** |
| 0x00E | i16 | y | panel y **[H]** |
| 0x010 | u8 | spawn_group | 255 (or 0) = on the field at the start; 1-127 = a reinforcement group, kept off the field (the spawn copies the record into a table per group, 0x140525f20) until an event calls it in **[H]** |
| 0x012 | u16 | repeat | how many times the spawn loop places the unit (0x1404da160 loops `k < repeat`); 1 on 96% of units, **0 = never placed** **[H]** |
| 0x014 | u16 | color_variant | 0xFFFF default, 0-8 on repeated generic units (palette?) **[L]** |
| 0x016 | u8,u8 | unk16, unk17 | |
| 0x018 | u32[5] | equipment | **item.dat ids** (id at item.dat+0x48); [0] weapon, [2] armour slot mostly; 0 = empty **[H]**. The kit keeps a chosen rarity + 1 in the high 16 bits (0 = the game's roll), read by its exe patch (`d5lib/enemyitems.py`) |
| 0x02C | u16[5] + u16 | item levels | each slot's **item level**: the spawn's equipment loop (0x140526e62) writes it into the item it makes (+0x12c and +0x13e) **[H]**; 0 everywhere but the Test Map (map05001, level 1); the 6th u16 unused |
| 0x038 | u32[20] | evilities | **Skill.dat ids** (5001 Theft Prevention, 2092 Poison Chance, …) **[H]** |
| 0x088 | u32[20] | skills | **magic.dat ids** (1001 Fire, 1201 Ice, 1303 Giga Star, …) **[H]** |
| 0x0D8 | u16[20] | skill_levels | parallel to `skills` **[M]** |
| 0x100 | u16[20] | skill_unk1 | parallel to `skills`, 0-9 **[L]** |
| 0x128 | u16[20] | skill_unk2 | parallel to `skills`, 0-9/99 **[L]** |
| 0x150 | u16[10] | weapon_mastery | index = weapon type of the equipped weapon (sword 1, bow 3, gun 4, axe 5, staff 6, monster 7/8); [9] is set on most units **[M]** |
| 0x164 | i16[8] | stat_mods | signed %, −10×8 on early enemies, −20 on the tutorial (HP SP ATK DEF INT RES HIT SPD?) **[M]** |
| 0x174 | u8 | flags | Boss value, copied to the spawned unit's record at +0x2E2E (some modes scale it first). The 11-4 Maid uses 1. The checkbox writes 0 or 1 on a change and preserves existing values on read/save. **[H]** |
| 0x175 | u8 | team | 1 enemy army; 2 neutral (all objects, GS, spectators); 3-5 extra armies **[M]** |
| 0x178 | i32 | ai | Squad ID from Group.dat, −1 for no squad. The engine loads the low byte into roster +0x30A0 and can remap 101–103 to 104–106 in a special mode. `ai` remains the serialized key. **[H]** |
| 0x17C | u8 | **appears** | which visits place the unit (0x140525f20): 0 every visit, 1 only while the stage isn't cleared (its clear count in the save is 0, 0x140525640), 2 only once it is cleared. The game's maps: 3347 units 0, 423 units 1, 208 units 2 **[H]** |
| 0x17D | 5 × 40 bytes | orders | Order mode at the start of each step, 255 for an unused step. Spawn compacts active steps into the runtime program. See layout below. **[H]** |
| 0x244 | u8[4] | unk244 | Byte 0 is the final order step's third transition target. **[H]** |
| 0x248 | u32 | geo_color | Geo Symbol colour (panel codes, 0 = clear) **[M]** |
| 0x24C | u32 | geo_effect | Geo Symbol effect = **GE.dat id** (1 Damage, 2 Recovery, 3 EXP, 12 Enemy Boost, 16 No Entry, 20 Invincible, 21 Move …, 61 Game Over) **[H]** |

**Orders.** The spawn routine at `0x1405247D0` reads five blocks starting at `0x17D`, with a 40-byte stride.
Each starts with a mode byte and four 16-bit operands. The three condition kinds are at offsets 9, 20, and 30
within the block (255 = unused). Each condition has four 16-bit operands and a target step index in the
compacted program. The editor uses the English strings selected by the game at `0x140208080`, such as
Intercept (1), Fixed Cannon (3), and Magichange (28). It changes the opening active mode byte and
preserves existing targets, conditions, and later steps. A unit with no active steps gets a clean first step.
The serialized `ai_rules` key keeps its existing raw range `0x17C–0x243`.

**First visit and revisits.** One map holds both sets, told apart by `appears`: map00101 (Dried Up Wasteland) has 4
Warriors / Martial Artists with `appears` 1 and 4 Prinnies with 2 on the same panels, plus 3 objects with 0. Final
Trial (map02105) has 5 flame dragons (1) and, after it is cleared, Lucky Boards and others (2); its two Geo Symbol
pairs differ in effect. Slot numbers may repeat between the sets. An editor that shows both sets at once puts two
units on one panel (deleting "one" seems to need two clicks); a unit copied from a first-visit enemy keeps
`appears` 1 and never shows up on a cleared stage. The Stages page shows one visit at a time and gives new units
the visit shown (`ChrFile.add_unit(appears=...)`, `Unit.appears`, `ChrFile.placed(visit)`).

API: `ChrFile(bytes)`: `.units` (list of `Unit`), `.add_unit(char_id,x,y,level,template=None,**fields)`,
`.enemies()`, `.geo_symbols()`, `.to_bytes()`. `Unit` exposes every field above as an attribute, plus
`to_dict()`/`Unit.from_dict(d, template)`, `is_geo_symbol`, `is_object`, `ai_rule_list()`, `copy()`.
Deleting a unit = removing it from `.units`. Adding one = `add_unit` (copies a template record so the AI rules stay valid).

## 5. Stage ↔ map ↔ enemies

`dungeon.dat` has 223 records of 336 bytes. The loader is at `0x1400c3a00`. The table sits in a
shared DB arena, and no fixed capacity was found. Fields read by the game, besides the map id and the base panel:
0x08 / 0x0C story event / talk ids played around the stage (0 on the Challenge and Carnage stages; a new stage gets
0), 0x16 the **story flag** that lists the stage (5000 + 10·ep + n), 0x18 the stage level the stage list shows
(scaled on post-game stages), 0x1D which list it is in (0 story, 1 extra: hidden in Carnage mode, 2 Carnage list
only), 0x1E / 0x22 4 more deployment points (−1 = none), 0x38-0x47 two (u8 kind, u32 value) pairs, first visit /
cleared, set only on 4 stages (Dreaming Mushroom 3/90, Beating of the End and Evil God of Tyranny 2/170 and 2/380).

| off | type | field | |
|---|---|---|---|
| 0x00 | u32 | index | 0..222 **[H]** |
| 0x04 | u32 | **map_id** | → `map%05d` (101 → map00101 "Dried Up Wasteland") **[H]** |
| 0x08 | u32 | ? | 3001 on the first stage of an episode, otherwise map-like ids / 0 |
| 0x0C | u32 | ? | 14xxx / 22xxx on episode openers (event/talk id?) |
| 0x10 | u32 | **Netherworld skill** | MakaiSkillDataBase id (0 none): 1003 Snow (Water res -50), 1004 Gale Force Winds (Wind), 1002 Fire Powder (Fire), 1000 Sandstorm, 1005, 2000 Sea of Poison, 2001 Mushroom Paradise, 2002 Bombing Run, 2003 Protection Beam, 2004 Reinforcements, 1025 Baal. The battle start (0x1401824ad: `[state+8]` = the stage's row, +0x10) switches it on with 0x1401c1df0 (record lookup 0x14008d380, 80-byte rows); its effects test the id (0x1401d8973: 1002 adds to fire +0x20, 1003 water +0x28, 1004 wind +0x24) and take the row's value (+0x40). The weather particles (0x1401dbd60) exist for 1000 / 1002 / 1003 / 1004 only **[H]** |
| 0x14 | u16 | episode | 0-6 story, 16 postgame/DLC, 0xFFFF item-world rooms **[M]** |
| 0x16 | u16 | title/flag id | 5000 + 10·ep + stage **[M]** |
| 0x18 | u16 | stage level | the level the stage list shows (not the music: see Music below) **[H]** |
| 0x1A.. | | | 59, 1, 1, flags; 0x1E 8 bytes; 0x26 3×RGBA (fog/light colours?) |
| 0x36 | u8 | **base_x** | base panel **[H]**: in 194 of 214 battle maps it lands on an existing, unoccupied panel. The misses are hubs and demos |
| 0x37 | u8 | **base_y** | |
| 0x49 | 5×0x34 | names | JP, EN, FR, CHN, KOR (UTF-8) **[H]** |

### The game's stage list (Dimension Guide)

* A save holds **400 stage slots** of 0x80 bytes (state 0x4767D8 = 0x145471178): u32 map id, u16 clear count (+4),
  u16 story flag (+0x22, copy of dungeon +0x16), u8 list (+0x24, copy of +0x1D), u16 stage level (+0x26, copy of
  +0x18), u8 in use (+0x28), the name (+0x29, 0x34 bytes, the game's language). A **new game** (0x1401b7970)
  fills slot k from dungeon.dat row k, and **loading a save adds the rows it has no slot for** (seen in game: a
  mod's new stage was listed in a save made before it, without the kit touching the save). A slot whose stage is
  gone (a deleted mod) stays.
* The list (0x140647450) walks the 400 slots and shows a slot in the tab **map id // 100 − 1** (map 101-199:
  episode 1's tab) when its story flag is set (state bit array at 0xE, 0x144FFA9AE), the list mode allows its kind
  and the map isn't of a DLC the player lacks (0x140141710).
* The stage panel (Steam 0x14063ca4b) binary-searches `DemoCheckDataBase.dat` (rows of map id, has a link, linked
  event; sorted by map id) for the stage under the cursor and reads the result without a check: a stage missing
  from it closes the game the moment the cursor reaches it. Install adds a row (map, 0, 0) for every stage of the
  final dungeon.dat that has none (`dbpatch._finalize_stages`).
* So a new stage needs: a map number of the episode (xx30-xx99 are free in every episode; the game uses xx01-xx09
  and xx21-xx25), the story flag of a stage it is listed with, its DemoCheck row, and its stage triggers (below).
  Map 90001 is the game's Unique Dungeon (no file in the archive; 0x1401c2280 looks it up by number): never a new
  map's number.

### Building maps out of pieces (`d5lib/mapbuild.py`)

* Maps 60001-63011 (grey stone: slabs and bars 600xx, steps and shapes 610xx, stairs and towers 620xx, pyramids
  630xx) and 70101-71705 (17 themed sets, 5 pieces each, `mapbuild.THEMES`) are the Item World's building blocks:
  1-3 meshes, 1-2 textures, no units, `.hex` corners -13 for a cube on the ground (a height step is 4 map units, a
  cube 12), `flag_a` 0, `no_panel` padding 1 (6xxxx) or 0 (7xxxx).
* `compose(build, pieces, skeleton, base_pkg)` makes one map package: the `.hex` grid from the pieces' corner
  heights (turned, lifted), one `.obf` with every piece's triangles moved into place (vertex rows copied, 60 bytes
  each; textures shared by hash; one mesh per (texture, mesh flags); a lifted piece's wall triangles -- normals
  nearly horizontal -- repeated down in 12-unit copies), obf sections 0-5 copied from piece 60001 (they are
  identical on every map: one root, one group, the same motion ints) and section 6 rebuilt as
  `u32 n, 0, 0, 256, 0, 0, 0, mesh indices 0..n-1`. The `.gop` / `.chr` of the map being edited are kept.
* A cut-out `(map, x0, y0, x1, y1)` is a block too: the panels of that rectangle and the triangles whose centroid
  lies over it, shifted to the origin. The kit's thumbnails (`d5gui/mapthumbs.py`) draw any block.
* The build (grid size and placements) is saved with the map as `patches/stages/build_<map>.json` in its mod. A
  placement may carry `"tint": [r, g, b]` (vertex colours multiplied) and `"tex": {"<texture index>": "file.png"}`
  (the picture, from `patches/stages/pictures/`, scaled to the texture's size and encoded in its format). All 151
  stone pieces (6xxxx) share one texture pair, 160×128 (the tiled top in its left 128×128, two small squares in the
  right strip) + 128×32 (the walls, tiled); no other map file holds another skin for them.
* Geo Symbols, treasure chests, bombs, barrels, boxes and the tombstone are the objects of
  `Object_JP.dat/mapobj_RESIDENT.obf`, the models the game keeps loaded: its section 1 maps a char.dat sprite number
  to an animation of section 2 (100 white, 101-107 the Geo colours red, green, blue, yellow, purple, cyan, clear;
  108, 110-142; chests 150-152; bomb 160, barrels 170-180, boxes 190-210, tombstone 220), whose nodes (section 3)
  draw parts of section 6 (mesh lists). A Geo Symbol of colour c is object 100 + c. (`chw0000N` are Chara World
  objects, and the loose anm files with those numbers are characters: 100 Zeroken, 150 Void Dark.)
* **Light.** A mesh head's material (rgba at +8, five floats at +12): the story maps white, 1, 0, 0, 4, 1 on 55 000 of
  57 000 meshes; the pieces mostly c8c8c8, 1, 0.5, 0, 4, 0.5 (made for the Item World's own light) -- dark on a stage
  (seen in game). `compose` gives the pieces the story material (build `"light": "item_world"` keeps theirs);
  `relight(pkg)` does it to a composed map in place. Builds of version 1 are relit when they are opened.
* **A build that starts from its own map** ("this terrain as one block": the cut-out `(map, 0, 0, W, H)` of the map
  being built, which keeps all its triangles, the scenery around the panels too) reads that block from
  `patches/stages/terrain_<map>.pac`, the terrain it started from: the map file itself is the composed result and
  would bring the placed blocks back a second time. Older builds have none (`Original terrain…` takes the map they
  were made from).
* A placement's `"under": "platform"` leaves nothing under a lifted block; solid ones repeat their walls down in
  12-unit copies, the lowest cut at the block's foot.
* **Open:** the battle's backdrop (the sky colours behind the map). No per-map field was found: the `.hex` env
  block is the same on every map, dungeon.dat +0x1A is 315 (the camera yaw) and +0x26 holds two colours (purple
  and green on every map), the script's `cmd_2835` (0x1401773d0) is not a plain copy. The 3D view uses a dark blue
  gradient.

### Music

No dungeon.dat field picks the music (+0x08 / +0x0C / +0x18 aren't it). A battle's music comes from its **stage
triggers** in talk.dat **[H, seen in game]**:

* When a battle starts, event 11 enters the map and runs `talk_b 0, -1, 1`: the first record with talk id 0, key2 =
  the map number and key3 = the phase (1 battle start, 3 back from the battle) whose flag conditions hold. The plain
  record (no flags_on) is what every visit after the story uses; story visits have records with flags_on of their
  own.
* Phase 1 runs `script 300000 + map`, the stage's start event: one `call_event 300010, <song × 10>`. Event 300010
  sets the battle up and plays `bgm_play_b $20001, 100` (Dried Up Wasteland's 120 plays track 12; 0 stops the music).
* Phase 3 runs `script 14` (the stage list's music) and may set the next stage's story flag (5000-5999).
* A map with no records gets no battle start at all: the music of the stage list goes on.

So the battle music of a stage = its start event's argument / 10 (`d5lib.stagemusic`), and a new stage gets copies
of its base stage's plain records, moved to its map number and its own start event, without story flags. The music
list choices the save keeps at state 0x878C74 (e.g. 22, 20, 206) are the base's and the menus' music.

Where the data for a stage comes from:
* **Terrain, geo panels, enemies, objects, Geo Symbols and their effects** all come from the map
  files (.hex/.gop/.chr). A story stage has no enemy list in the DB.
* **Base panel**: dungeon.dat 0x36/0x37 (not in the map).
* **Stacks**: units on the same panel (on the same visit) stack in the game. Objects pile up; a character stands on
  top of the objects whatever the order in the .chr (seen in game 2026-10-21: two / three Wooden Boxes, a Prinny
  listed before and after a box, both on top, its height -30 against the ground's -18 = the box's char.dat height
  12). The game's maps have 130 such panels (map01103: 18 panels of two bombs; map00103: a monster on a Lost Army
  Box). Two characters on one panel exist in a few maps (map00806) but weren't tried.
* `Enemy_Create_TableDataBase.dat` (356 × 7 u32: id, kind 1 humanoid / 2 monster, char_id, ?, ?,
  weight, 100) and `Enemy_Parameters_TableDataBase` (203 × {u32 idx, u32 value}: 1→3 … 202→800000,
  a level/scale curve) are pools for **randomly generated** units: Item World floors built from
  the 6xxxx/7xxxx pieces through `RDFloorData.dat`/`RMDUNGEON.dat`, and level spheres. Those maps
  have empty .chr files **[M]**.
* `QuestEnemy.dat` (107 named quest targets) and scripted reinforcements (off-map `(-1,-1)` units)
  are run by quests and event scripts, not by the map **[L]**.
* `MapObjectTableDataBase.dat`: 60 × {u32 id 1000+, name, u32 sprite number}: the 3D models of map objects.
  A char.dat object (body_type 2) whose `sprite_id` is in the table (450-529 mapobj_001xx/002xx, 300-305
  chw0000N) is drawn as that `Object/Object_JP.dat` .obf (Blood Parched Cactus 5102: sprite 450 →
  mapobj_00101); the others (Geo Symbols 100, Treasure 150, Bomb 160, Barrel 170-180, boxes 190-210, Tombstone
  220) are objects of mapobj_RESIDENT.obf (see the Geo Symbols note above) **[H, the kit's 3D view; users' report
  of the game]**. The models are plain obf (same layout as maps, y up, map units).

### Modder recipes
**(a) Change the enemies on an existing stage**
```python
from d5lib.mapfile import MapPackage
mp = MapPackage.from_archive(301)            # Poison Beach
for u in mp.chr.enemies():
    u.level = 500; u.char_id = 1233          # all Asagi, level 500
mp.chr.add_unit(2020, 5, 7, level=99)        # extra Imp at (5,7)
open("map00301.lzs", "wb").write(mp.to_lzs())
```
Then put `map00301.lzs` into `Map/Map_JP.dat` with the mod system (vpath
`Map/Map_JP.dat/map00301.lzs`, or the member path `Map/Map_JP.dat/map00301.lzs/map00301.chr`).
`gamefs.encode_like` now uses `lzs_compress` automatically. Keep units on panels where
`no_panel==0`, and never on the base panel.

**(b) Change geo panels / symbols**
```python
g = mp.gop.blocks[0]; grid = g.color_grid(mp.hex.width, mp.hex.height)
grid[3:6, 3:6] = 1                     # red 3x3
g.set_color_grid(grid)
for gs in mp.chr.geo_symbols():            # units with char_id 4810/4811
    gs.geo_effect = 20; gs.geo_color = 3   # Invincible, blue
mp.chr.add_unit(4810, 2, 2, template=None, team=2, ai=-1, geo_color=1, geo_effect=5)  # new red ATK+ symbol (copy a GS record as template if the map has one)
```
**(c) New stage by cloning**
1. `new = MapPackage.from_archive(301).renamed(2999)`, edit it, then `new.to_lzs()` → add
   `map02999.lzs` as a **new member** of `Map_JP.dat`. NISPACK names must stay sorted
   (`write_nispack` keeps the list order you give it, so sort it).
2. `dt = DungeonTable(dungeon.dat)`; `rec = dt.add_stage(dt.by_map(301)[0], 2999, "My Stage")`;
   set `rec.base_x/base_y`; write it back into `Database_0.dat/dungeon.dat`.
3. Unknown: how the stage-select screen (`dungeonselect.cpp`) groups and unlocks entries (episode
   0x14, flag id 0x16, the fields at 0x08/0x0C). The safest test is to **replace** an existing
   stage's map id (e.g. a Carnage/Challenge record) with the new map.

## 6. `.obf` 3D container (`d5lib/obf.py`)

`u32 total_size, u32 version(=2), u32 section_offset[10]` (first = 0x30, contiguous). Sections 2,
3, 6, 7 and 9 are offset tables: `u32 n, u32 off[n]` (relative to the section, off[0] = 4+4n),
followed by the entries **[H]** (all 1135 obf files).

| sec | content |
|---|---|
| 0 | u32 0 |
| 1 | 8 bytes |
| 2 | table: root objects? |
| 3 | table: groups {u32 id, i16 parent, u8, u8, u32 n, u32 child[n]} [M] |
| 4 | motion/animation ints [L] |
| 5 | float block [L] |
| 6 | table: parts (lists of mesh indices) [M] |
| 7 | table: **meshes** {u32 vertex_count, u32 texture_index, u8 rgba[4], f32 x5 (1,0,0/0.5,4,1), u8 flags[12], i32 −1, u32 index[vertex_count]} [H]. Non-indexed triangle lists: the indices are always a running counter, so mesh k uses vertices [start, start+count) [H] |
| 8 | **vertex buffer**, 60 bytes: pos xyz, normal xyz, tangent xyz, colour rgba (0.5 = neutral), uv [H]. Positions are world space for maps (grid x·12, z·12) [H] |
| 9 | table: **textures** {u32 attr, TXF} [H] |

TXF inside obf (big-endian header as in `txf.py`): fmt byte 0x00 = A8R8G8B8 (bytes A,R,G,B; may have a
3148-byte ICC trailer), **0x02 = DXT1, 0x04 = DXT3, 0x06 = DXT5** (sizes match exactly, no mips)
**[H]**, 0x0b = ARGB1555, 0x0d = RGB565 (16 bpp big-endian; all 21 / 160 vanilla effect textures decode smoothly only so), 0x0c = effect-only variant with a different
size field (kept raw). Maps use only 00/02/04/06.

API: `ObfFile(bytes)`: `.textures` → `Texture` (`to_image()`, `replace_image(img, keep_format=True)`),
`.export_textures(dir)`, `.replace_texture(i, png, keep_format=True)` (re-encodes with a numpy
BC1/2/3 encoder, RMSE ≈ 5/255; `keep_format=False` switches to ARGB), `.meshes`, `.vertices()`,
`.set_vertices()`, `.export_obj(path)` (OBJ + MTL + PNGs), `.to_bytes()`.
Round trip: 1135/1135 files byte-identical (maps JP+EN, Object_*, Effect), including after
parsing the texture and mesh tables.

## 7. LZS compressor (`d5lib/lzs_compress.py`)

`compress(data, tag=b"pac", depth=16, lazy=True)` → complete .lzs. It uses exact 4-byte hash chains
built with a numpy stable argsort, a greedy parse with one-step lazy matching, distances 1-254,
counts 4-255, and the least frequent byte as marker (the same marker the originals use).
Measured over 14 maps (62 MB raw): ratio 0.520 vs the original 0.529, about 1.6-2 MB/s (a 6 MB map
takes ~3 s, the 20 MB map00121 ~11 s). Every output was decompressed and compared. Header csize =
file length − 4, as in the originals.

## 8. Round-trip results
* .hex / .chr / .gop: 1374/1374 files (448 JP + 10 EN maps) byte-identical; `Unit.to_dict →
  from_dict` is identical for every 592-byte record.
* dungeon.dat: identical.
* .obf: 1135/1135 identical.
* Full map: `MapPackage.from_dir → edit → to_lzs → from_lzs` keeps the edits, and untouched members stay identical.

## 9. Unknowns / todo
* `.hex` flag_a meaning, the env-block fields, and the exact corner order.
* `.chr`: color_variant, skill_unk1/2, some AI order operands, the full effects of each nonbinary boss value, team 3-5.
* dungeon.dat 0x10, 0x1A-0x1C, the colour block 0x26; which events 0x08 / 0x0C run.
* obf sections 2-6 (hierarchy, motions); texture attr word; formats 0x0b/0x0c/0x0d.
* Geo colour names are inferred from the exe texture order, not confirmed in game.
