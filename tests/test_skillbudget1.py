"""SKILLBUDGET1: tools/check_skill_budget.py refuses exactly what the installer refuses (learned._guard_mastery):
a kind-1 class-mastery row without its JobRank row is repaired at install (warn), a kind-0 one is refused (fail)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GAME = Path("/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)")


def _mod(root, kind):
    d = root / f"T_Kind{kind}"
    (d / "patches/db").mkdir(parents=True)
    (d / "mod.json").write_text(json.dumps({"name": d.name}))
    row = {"id": 26990, "kind": kind, "source": 3, "owner": 217, "class_order": 0, "mana_cost": 10000,
           "version_group": 100}
    (d / "patches/db/Skill.dat.json").write_text(json.dumps({"added": [row]}))
    return root


@unittest.skipUnless(GAME.is_dir(), "needs the clean Disgaea 5 source")
class CheckMatchesInstaller(unittest.TestCase):
    def run_tool(self, kind):
        with tempfile.TemporaryDirectory() as t:
            mods = _mod(Path(t), kind)
            return subprocess.run([sys.executable, str(ROOT / "tools/check_skill_budget.py"), str(mods),
                                   "--game", str(GAME)], capture_output=True, text=True)

    def test_kind1_warns_and_passes(self):
        p = self.run_tool(1)
        self.assertIn("WARN evility 26990", p.stdout, p.stdout + p.stderr)
        self.assertNotIn("FAIL evility 26990", p.stdout)

    def test_kind0_still_fails(self):
        p = self.run_tool(0)
        self.assertIn("FAIL evility 26990", p.stdout, p.stdout + p.stderr)
        self.assertEqual(p.returncode, 1)
