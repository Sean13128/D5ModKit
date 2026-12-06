"""QUESTNAMES1: a unique must carry kind_gender 1/2, or its recruit draws a random name (unit_construct 0x14021b510)."""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'tools'))
from d5lib.nativeimports import unique_kind_gender   # noqa: E402
import questnames_stage                              # noqa: E402

MODS = Path(os.environ.get('D5_INSTALLED_MODS', '/Volumes/Data/SteamLibrary/steamapps/common/Disgaea 5 Complete/D5ModKit/mods'))
needs_mods = pytest.mark.skipif(not (MODS / 'D1C_Unique_2200').exists(), reason='installed mods not available')


@pytest.mark.parametrize('value,want', [(21, 1), (22, 2), (11, 1), (12, 2), (1, 1), (2, 2)])
def test_generic_kind_reduces_to_gender_digit(value, want):
    assert unique_kind_gender(value) == want


def test_kind_without_a_gender_digit_is_refused():
    with pytest.raises(ValueError):
        unique_kind_gender(13)


@needs_mods
def test_real_row_thursday_and_stage_changes_only_that_field(tmp_path):
    src = json.loads((MODS / 'D1C_Unique_2200/patches/db/char.dat.json').read_text())['added'][0]
    assert src['kind_gender'] == 21 or src['kind_gender'] == 1     # installed pre-fix (21) or already fixed
    done = questnames_stage.stage(MODS, tmp_path)
    if src['kind_gender'] == 21:
        assert 'D1C_Unique_2200' in done
        new = json.loads((tmp_path / 'D1C_Unique_2200/patches/db/char.dat.json').read_text())['added'][0]
        assert new['kind_gender'] == 1
        assert {k: v for k, v in new.items() if k != 'kind_gender'} == {k: v for k, v in src.items() if k != 'kind_gender'}


@needs_mods
def test_negative_control_classes_and_working_uniques_are_not_staged(tmp_path):
    done = set(questnames_stage.stage(MODS, tmp_path))
    assert not any(n.startswith(('D1C_Class', 'D4_Class', 'DD2_Class')) for n in done)   # generic classes keep random names
    assert not any(n.startswith(('DRPG_', 'D4_Unique', 'DD2_Unique', 'Overlord')) for n in done)  # already 1/2
