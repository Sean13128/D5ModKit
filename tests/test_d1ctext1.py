"""D1CTEXT1: a D1C pack's charhelp carries the source description, fitted per language slot, not placeholder text.

The source-reading tests need the private D1C romfs copy and are skipped elsewhere."""
import json
import sys
from pathlib import Path

import pytest

from d5lib.importers import _d1c_batch, _d1c_source as src, _d1c_text as T
from d5lib.importers._drpg_textwidth import load_limits, width

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))

ROMFS = Path("/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 1 Complete Switch (01004B100AF18000)/extracted/romfs")
needs_source = pytest.mark.skipif(not (ROMFS / "data/SUBDATA_FR.DAT").is_file(), reason="private D1C source not present")
PLACEHOLDER = ('(Disgaea 1 Complete)', 'D1 has no Evilities', 'Disgaea 1 has no Evilities', 'D1 skills ->')
# every character row with a description in the 38 in-scope + the staged extras, by row id (rank 0)
DESCRIBED = {1140: 1140, 1150: 1150, 2180: 2180, 2400: 2130, 3010: 3010, 3050: 2130, 3060: 3060, 3130: 3130,
             3140: 3140, 3150: 3150, 3160: 3160, 3170: 2210, 4: 4, 5: 5}
UNDESCRIBED = (2200, 2216, 2300, 2301, 2302, 2410, 2420, 2540, 2550, 2570, 2580, 2600, 2611, 2612, 2613, 2614, 2615,
               2901, 2902, 2903, 2904, 2905, 5590, 6601)


@pytest.fixture(scope='module')
def source():
    src.use(src.data(str(ROMFS)))
    return src


def test_fit_keeps_every_line_inside_the_slot_limit():
    limit = load_limits()['limits']['EN']
    text = 'Humanoid: Can control Geo Panels. Good with guns'
    lines, cut = T.fit(text, limit)
    assert cut == 0 and len(lines) == 3 and ' '.join(l for l in lines if l) == text
    assert all(width(l) <= limit for l in lines)


def test_fit_cuts_a_text_that_needs_four_lines_and_says_so():
    limit = load_limits()['limits']['EN']
    lines, cut = T.fit(' '.join(['Wanderers of the netherworld seek the lost throne.'] * 6), limit)
    assert cut > 0 and sum(1 for l in lines if l) <= 3 and all(width(l) <= limit for l in lines)


def test_fit_japanese_text_is_cut_by_clause_not_by_word():
    lines, cut = T.fit('\u3010\u5f71\u3011\u9b54\u7269\u578b:\u8fba\u5883\u9b54\u754c\u3092\u7d71\u3079\u308b\u6b8b\u8650\u306a\u738b', 598)
    assert cut == 0 and lines[0].startswith('\u3010\u5f71\u3011')


@needs_source
@pytest.mark.parametrize('row,desc_id', sorted(DESCRIBED.items()))
def test_described_rows_resolve_to_their_description_record(source, row, desc_id):
    assert source.description_ids()[row] == desc_id
    assert source.description(row)['EN']


@needs_source
@pytest.mark.parametrize('row', UNDESCRIBED)
def test_rows_without_a_description_stay_undescribed(source, row):
    assert source.description(row) is None and T.slots(row) is None


@needs_source
def test_strider_description_is_the_source_text_in_every_slot(source):
    got = T.slots(1140)
    en = ' '.join(l for l in got['lines']['EN'] if l)
    assert en == 'Humanoid: Can control Geo Panels. Good with guns'
    assert ' '.join(l for l in got['lines']['FR'] if l).startswith('Humain : peut contr\u00f4ler les G\u00e9ocases')
    assert got['source'] == dict(JP='EN', EN='EN', FR='FR', CHN='EN', KOR='EN') and got['french']
    limits = load_limits()['limits']
    assert all(width(l) <= limits[s] for s, ls in got['lines'].items() for l in ls)


@needs_source
def test_the_dash_folds_like_the_rest_of_the_importers_latin_text(source):
    # Shift-JIS 0x817C decodes to U+2212; the importer's Latin slots are ASCII (PRODUCT_TEXT)
    assert '\u2212' not in ' '.join(T.slots(3010)['lines']['EN']) and ' - ' in ' '.join(T.slots(3010)['lines']['EN'])


@needs_source
@pytest.mark.parametrize('row', sorted(DESCRIBED))
def test_packet_never_carries_the_placeholder_when_the_source_has_text(source, row):
    """the fault: the pack's description was invented ("Strider (Disgaea 1 Complete) - Strider ..")"""
    fallback = ['Strider (Disgaea 1 Complete) - Strider .. Lord', 'Disgaea 1 has no Evilities; this class...', 'x']
    got = _d1c_batch._description(row, fallback)
    assert got['help_source']['kind'] == 'source-description' and got['help_lines'] != fallback
    for lines in got['help_by_slot'].values():
        assert not any(p in line for line in lines for p in PLACEHOLDER)


@needs_source
@pytest.mark.parametrize('row', UNDESCRIBED[:3])
def test_packet_without_source_text_keeps_the_provenance_lines_and_says_so(source, row):
    fallback = ['a', 'b', 'c']
    got = _d1c_batch._description(row, fallback)
    assert got['help_lines'] == fallback and 'help_by_slot' not in got and got['help_source']['kind'] == 'importer-provenance'


@needs_source
def test_staging_tool_rewrites_only_the_charhelp_lines_and_the_receipt(source, tmp_path):
    import apply_d1c_text
    pack = tmp_path / 'D1C_Class_11390'
    (pack / 'patches/db').mkdir(parents=True)
    row = {'id': 11390, 'char_id': 11390}
    for n in (1, 2, 3):
        for s in T.LANGS:
            row[f'line{n}_{s}'] = 'Strider (Disgaea 1 Complete) - Strider ..' if n == 1 else 'x'
    (pack / 'patches/db/charhelp.dat.json').write_text(json.dumps({'table': 'charhelp.dat', 'added': [row]}, indent=1))
    (pack / 'mod.json').write_text(json.dumps({'name': 'n', 'source_import': {'source_ranks': [{'id': 1140}]}}, indent=1))
    assert apply_d1c_text.patch_pack(pack) == 1140
    got = json.loads((pack / 'patches/db/charhelp.dat.json').read_text())['added'][0]
    assert got['id'] == 11390 and got['line1_EN'] == 'Humanoid: Can control Geo Panels. Good with' and got['line2_EN'] == 'guns'
    assert got['line1_FR'].startswith('Humain : ') and got['line3_EN'] == ''
    assert not any('Disgaea 1 Complete' in str(v) for v in got.values())
    assert json.loads((pack / 'mod.json').read_text())['source_import']['help_source']['description_id'] == 1140
