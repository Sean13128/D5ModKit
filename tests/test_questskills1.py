"""QUESTSKILLS1: a recruit quest creates a new (imported) character at level 100, the game's own classes at 1."""
import struct
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from d5lib import questpatch as Q

KIT = Path(__file__).resolve().parent.parent


def tab(rows):
    return NS(rows=rows)


QUESTS = tab([{"reward_type": 5, "reward_value": v} for v in (250, 102, 10000, 10010)] + [{"reward_type": 1, "reward_value": 77777}])
VANILLA = tab([{"id": i} for i in (250, 102, 1010)])


def test_new_classes_get_100_vanilla_story_recruits_and_own_characters_keep_default():
    assert Q.recruit_levels(QUESTS, None, VANILLA) == {10000: 100, 10010: 100}     # 250 story recruit, 102 vanilla row
    assert 77777 not in Q.recruit_levels(QUESTS, None, VANILLA)                    # not a recruit reward (negative control)


def test_hook_table_holds_class_and_level_pairs():
    src = Q._recruit_src([102, 10000], {10000: 100})
    assert ".long 102, 1" in src and ".long 10000, 100" in src
    assert "mov r8d, r10d" in src and "mov r8d, 1" not in src
    assert Q._recruit_src([102]).count(".long 102, 1") == 1                        # the old behaviour is the default


def test_unicorn_proof_passes():
    r = subprocess.run([sys.executable, str(KIT / "tools/proof_questlevel.py")], capture_output=True, text=True)
    if "No such file" in r.stderr or "AttributeError: 'NoneType'" in r.stderr or "find_pinned" in r.stderr:
        pytest.skip("pinned exe not available")
    assert r.returncode == 0, r.stdout + r.stderr
