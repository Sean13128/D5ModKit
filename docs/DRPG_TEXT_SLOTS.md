# Disgaea RPG packs: one text per language slot (DRPGTEXT1)

Disgaea 5's `char.dat` row has `name_*` (52-byte slots) and `title_*` (68) for JP, EN, FR, CHN, KOR; `charhelp.dat` has `line1..3_*`
(92-byte slots, usable bytes are size minus one for the NUL). Importer option `--drpg-source-text` (`drpg_text: source` in
`mod.json` `importer_options`) fills each slot by rule and labels it in `mod.json` `source_import.text_labels`.

| slot | name | title | description (3 lines) |
|---|---|---|---|
| JP | source: `masters/character` name | source: `masters/characterclassname` | source: `masters/characterintroduction`, fitted |
| EN | provisional: the roster English name | community (9 wiki-cited) or provisional, `drpg-titles.json` | provisional translation, `drpg-descriptions.json` |
| FR / CHN / KOR | fallback: the EN text | fallback: the EN text | fallback: the EN text |

Format facts learned
* `masters/characterintroduction` (decoded like the other masters; optional manifest row, known-table row added) holds the profile
  text. `img_id` equals the character id; there is one row per card (1-4 per character), `id` is the card. The lowest-id row whose
  name is related to the character's (NFKC, `XENO` dropped, containment) is used. Rows with placeholder text (one repeated
  character) and rows that name another character are not used. `characterintformation` (20 rows) is a different table (a short
  story-mode hint) and is not used.
* The profile is 1-15 source lines (up to 216 characters) written for a narrow window; D5 has 3 x 91 bytes (30 Japanese characters a
  line). `fit_jp` joins the lines, packs whole clauses (after the Japanese full stop, comma, `!`, `?`), and cuts after the last sentence
  end, or at a clause with an ellipsis when the sentence end would leave the text under half a line shorter.
* Five characters used in profiles do not occur in any D5 `*_JP` column (54 tables, 6,778 characters): the double angle brackets, the
  black star, the black heart, the square centimetre sign. They are replaced (`SUBST`) and the pack says so.
* A character with no usable profile (24 of 146) gets one honest line (JP: title and a short "from Disgaea RPG" phrase; EN: title and "From
  Disgaea RPG.") labelled a gap, never the old donor filler.
* Playtest tag: every name slot reads `<name> (DRPG)`; one option `--drpg-name-tag TAG` (`''` drops it for production); a name that
  already ends in the tag is not tagged twice. The gates (`_drpg_fields.gate`, the build's readback, `tools/drpg_source_audit.py`)
  compare with the tag stripped.

Tools: `tools/drpg_text_audit.py` (report and `--gate`; `--make-charset` writes the D5 Japanese character set it needs),
`tools/drpg_text_stage.py` (re-stages finished packs with the same function the importer calls, no art rebuild).
Not verified natively: that the D5 fonts draw the Japanese name / title / profile, that the three description lines fit the
description window, and how the tagged names look in the recruit and status screens.

## Community English (DRPGWIKIEN1, option `drpg_wiki_en`)

Sean, 2026-11-27: only the Japanese Disgaea RPG game is a source; English titles and descriptions come from the community wiki and are
labelled `community` with the page cited. The Disgaea RPG Wiki (https://disgaea-rpg.fandom.com) has one page `JP/Character/<id>` per
Japanese character: the class title of each star rarity and an introduction paragraph, both transcluded from two community translation
tables (`Template:Enum/JP/Titles`, key `id * 10 + rarity`; `Template:Enum/JP/Bios`, key `id`). Coverage of our 146 packs: 117 descriptions,
114 titles used (3 more withheld because they do not translate the Japanese title); the rest keep the provisional text and say
`not found yet`. The Global-release pages of the same wiki (`Character/<id>`) hold the official English for 26 of them; recorded by hash, not used.

| slot | with `--drpg-wiki-en` |
|---|---|
| EN title | community (wiki table) or provisional |
| EN description | community (wiki table), cut to 3 lines by drawn width (EN limit), or provisional |
| FR / CHN / KOR | the EN text (fallback), each fitted to its own slot's width limit |
| JP | unchanged (source) |

Storage: `d5lib/importers/drpg-wiki-en.json` (tracked) holds per character the page, revision, section, match class and the SHA-256 of the
description text, the short class titles (`@authored`, the `drpg-titles.json` precedent) and, per character the wiki does not cover, where it was
looked. The description texts are game text translated by the community: they are NOT in git; they live in one local file
(`Local/DRPG wiki English/descriptions.json` of the D5 workspace) found through `D5_DRPG_WIKI_TEXT` (or `drpg_text_stage.py --wiki-en FILE`) and
are verified against their hashes; a build that asks for the option without the file is refused. Needs `--drpg-text-fit`.

    python tools/drpg_text_stage.py --src <staged mods> --out <new mods> --prepared <prepared> --fit --wiki-en <descriptions.json>
    python tools/drpg_text_audit.py --mods <mods> --prepared <prepared> --charset <set> --fit --wiki-en <descriptions.json> --gate
