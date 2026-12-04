# Voices

Characters & Classes page → **Voice** box (below Sprite):

* **Voice** — whose voice lines the character speaks. Pick any character, class or monster in the list (type to
  search). For a class the choice applies to all six tiers. **▶ Hear** plays one of the voice's battle lines (again
  for the next one); *Personality 1-3* lets you listen to each of a class's personalities.
* **🎤 Custom voice…** — your own lines. A custom voice starts as a copy of an existing voice (pick which), then in
  the editor:
  * **▶ Play** (or double-click) a line; *English / Japanese* chooses which dub the copied lines play in.
  * **🎤 Replace…** a line with a recording. **↺ Original** brings the copied line back.
  * **➕ Add recordings…** adds lines (several files at once) in the situations of the selected line.
  * **Situations…** sets when the game may pick a line; **Volume** how loud the game plays it.
  * **✖ Remove** removes lines (a situation without lines stays silent).
  * Recordings: WAV of any sample rate, mono or stereo. MP3 / OGG / FLAC / M4A need ffmpeg on the PATH. They are
    converted to the game's format (48 kHz MS-ADPCM), silence at both ends is trimmed and the volume evened out.
  * Lines you don't replace keep the original voice's audio — in English for the English dub and in Japanese for
    the Japanese one. Your recordings play in both.

* **🗑 Delete voice…** (in the editor) or **🗑 Delete a custom voice…** (in the Voice box, for one no character
  uses any more) deletes the custom voice and its recordings from its mod. Characters that used it get the voice
  it was made from; press Save, then Install.

Save the character (💾) and Install as usual.

## Personalities

Generic classes have three personalities (chosen when a unit is created at the registrar), each with its own lines.
Story characters have one. When a class is given a story character's voice, the kit offers to make a custom voice
that copies it for all three personalities — otherwise units of personality 2 and 3 would say nothing.

## How the game picks a line (disgaea5.exe)

| | |
|---|---|
| voice set | `kind × 100000 + char.dat voice_id × 10 + personality` (0x1401602c0; personality = the unit's byte +0x2e26) |
| kinds | 0 battle (situations 0-21; the skill script command `voice_play_actor` always uses kind 0); 1-3 situations the game triggers itself (22-28, 29-30, 0-2/20/21/31-33) |
| line | a random row of the line table (`Database/Sound_Voice_EN_0.dat` or `_JP_0.dat`, by the voice language) with group = voice set and the situation's flag set (0x140226c00, linear scan, ≤ 512 lines per set) |
| sound | file `%09d.vag` (line id) in pack `voice_en/%06d.dat` (group; `voice_jp/` for Japanese) of `Data/Sound_Voice/Sound_Voice_0.dat` |

Line table row (48 bytes): u32 line id (= group × 1000 + n), u32 group, u16 volume (%), 34 × u8 situation flags at
+0x0a, 4 bytes kept as they are (+0x2c). The game reads the flag of situation *n* at row + 0x0a + *n* with no limit
(`sound_voice_play_random_for_set` 0x1402277b0), so the first of the 4 kept bytes is situation **34**: it is 1 in
almost every row of the game's table, and the Netherworld pause menu and dismiss screens play situation 34 of kind 0
(0x14046d970, 0x140658cf0, 0x140479f60), i.e. any battle line. A custom voice keeps those bytes from the voice it
copies (`tail`), so it answers there too. The game also looks rows up by id with a binary search (0x1400adf00), so the
kit writes the table sorted by id.

`Sound_Voice_0.dat` ('FAFULLFS', d5lib/fafs.py): header {magic, u32 count, u64 name table offset, u64 name table size,
u64 index offset}, index of 48-byte entries {u64 hash, u64 name offset, 0, u64 size, u64 offset, u64 time} sorted by
hash, then the names. The game's FAFULLFS readers (fs_lookup_name, fs_open_file, fs_seek) use hash, name, +0x10,
size and offset, never the time field; the kit gives added packs the newest vanilla time so an install of the same mods
writes the same bytes. The game finds a file by hash + name (0x1408770b0); hash = 8 bytes, byte i starting as
`len(name) ^ (54 a3 8a 2b 36 70 de ef)[i]`, then `byte[k % 8] ^= name[k]`. Packs are 'DSARC FL' archives of
`.vag` lines (28-byte header + RIFF MS-ADPCM, mono 48 kHz, 128 samples per block).

## Mod data

`patches/voices/voices.json` + the recordings (`<voice>_<n>.vag`) next to it:

```json
{"voices": {"9000": {"name": "Onmyo Monk voice", "template": [40, 0], "tail": "01000400",
                     "lines": [{"kind": 0, "cats": [0, 10], "volume": 55, "src": 400002},
                               {"kind": 0, "cats": [1], "volume": 80, "file": "9000_0001.vag", "orig": 400001}]}}}
```

Custom voice ids are 6000-9999 (handed out from 9000; the game's own end at 5321, and a voice set is `kind × 100000 + id × 10`, so ids stay below 10000). `src` = a line copied from a voice (by line id), `file` = a recording, `orig` = the
copied line a recording replaced. The build writes the rows (EN and JP tables) and the packs (`voice_en/` and
`voice_jp/`, every kind, personalities 0-2) of every custom voice; char.dat `voice_id` says who uses it.

Install: the packs and a new index are appended to `Sound_Voice_0.dat`; the vanilla bytes are not touched (the
backup is the 0x200-byte header; restoring writes it back and truncates the file).

## Explicit locale recordings

Advanced/imported lines may use `"files": {"EN": "english.vag", "JP": "japanese.vag"}`
instead of `file` or `src`. The two files remain separate in builds and VoiceBank
lookups. A locale absent from that map requires `"missing_locale": "silence"` or
`"fallback_language": "EN"` (naming a present key). Fallback is explicit; no donor
is substituted. Single-file recordings keep the existing mirrored behavior.
All referenced locale files survive normal mod save/export. This is a mod-data
API; locale authoring controls in the custom voice editor are not added here.

Explicit locale records are validated before saving changes or pruning recordings. A declared fallback must name a present file even when both locales already have files; `file`/`src` cannot be mixed with `files`.

## Situations

What each situation is for, as far as it is known. **Game code** = a call in disgaea5.exe passes that number
(decompiled; the situation is the second argument of `sound_voice_play_random_for_set` 0x1402277b0, and skill /
event scripts pass `operand / 10000` through `unit_voice_play` 0x14018c650). **Recordings** = D5 stores there the
clips that Disgaea RPG names by cue (docs/SOURCE_VOICES.md). Nothing here was checked by ear in the game, and no
community write-up of these numbers was found (2026-12). The Situations… dialog shows the same notes as tooltips
(`voices.SITUATION_NOTES`).

| Situation | Kind | Evidence |
|---:|---|---|
| 0, 1, 2 | 0 (and 3) | recordings: attack shout, attack / skill shout, heavy attack |
| 3 | 0 | recordings: spell cast; game code: the unit picked on the deploy screen (`deploy_select_s0_update`) |
| 4 | 0 | recordings: spell cast; game code: a unit's turn (`turn_ctl_s3_update`), the caster of an attack spell |
| 5, 7, 17 | 0 | recordings: taking a turn |
| 6 | 0 | recordings: special skill shout |
| 8, 9, 12 | 0 | recordings: healing (skill scripts: 9 heal on an ally, 8 support casts) |
| 10 | 0 | recordings: lift |
| 11 | 0 | game code: the throw (`throw_ctl_s0_update`) |
| 13 | 0 | game code: a unit walking (`turn_unit_auto_walk_step`) |
| 14 | 0 | recordings: joy |
| 15 | 0 | game code: played for each unit right after its stats are recalculated with the level-up effect (`specials_fieldfx_tick` 0x1404a7be0): **level up** |
| 16 | 0 | **not identified**: 647 rows carry it, but no call in the game code passes 16 (maybe a script) |
| 18 | 0 | recordings: joy; game code: a successful steal (`forecast_steal_attempt` 0x14062bdb0). "Victory" is not traced |
| 19, 20 | 0 (20 also 3) | recordings: taking damage; game code passes 20 in base and map routines |
| 21 | 0 (and 3) | recordings: KO |
| 22 | 1 | game code: talking to a unit in the Netherworld (`base_interact_start_talk` 0x1406a74c0, 0x140840b00); most of a voice's spoken lines |
| 23, 25, 27 | 1 | game code: the same talk routine picks them for particular conversations (talk ids 2,004,000 / 2,004,100 → 23; 2,002,000 / 2,070,000 → 25; 2,005,000 → 27) |
| 24, 26, 28 | 1 | **not identified** (hundreds of rows each; no literal call found) |
| 29 | 2 | **not identified** |
| 30 | 2 | game code: the Netherworld talk of a unit whose byte +0x2e32 is 1 (instead of 22) |
| 31 | 3 | recordings: joy; game code plays it in map events (0x14082efe0, 0x140834dc0) |
| 32 | 3 | recordings: pain; game code 0x140835b50 |
| 33 | 3 | game code: a unit at 0 HP on a defeat path (0x14080c420); its recordings matched joy, so unclear |
| 34 | 0 | the first "kept" byte (see above): Netherworld pause / dismiss screens, any line |

Kind 1 calls also pass 2, 4, 5, 15 and 20 (0x140495a50, 0x14049b250, 0x1404933f0), but kind 1 rows almost never
carry those flags, so those calls are mostly silent.

