"""tools/evility_list.py builds its list from a kit's own mods (synthetic data, no game text)."""
import json, os, subprocess, sys

TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "evility_list.py")


def test_list_from_synthetic_kit(tmp_path):
    p = tmp_path / "mods" / "M" / "patches"
    (p / "db").mkdir(parents=True)
    (p / "evilities").mkdir()
    (p / "evilities" / "evilities.json").write_text(json.dumps({"evilities": {"9001": {}}}))
    (p / "db" / "Skill.dat.json").write_text(json.dumps({"rows": [{"id": 9001, "name_EN": "Test Evility", "desc_EN": "a|b"}]}))
    (p / "db" / "char.dat.json").write_text(json.dumps({"rows": [{"id": 1, "name_EN": "Tester", "evility1": 9001}]}))
    (tmp_path / "profiles" / "MAIN").mkdir(parents=True)
    (tmp_path / "profiles" / "MAIN" / "load_order.json").write_text(json.dumps(["M"]))
    out = tmp_path / "o.md"
    subprocess.run([sys.executable, TOOL, "--kit", str(tmp_path), "--out", str(out), "--csv", str(tmp_path / "o.csv")], check=True)
    txt = out.read_text(encoding="utf-8")
    assert "**Test Evility** `9001`" in txt and "Tester (innate)" in txt and "a/b" in txt
