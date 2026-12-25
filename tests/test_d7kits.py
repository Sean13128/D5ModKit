"""D7BACK1: the Disgaea 7 kit table and its applier."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from d5lib import evility                      # noqa: E402
from d5lib.importers import d7kits             # noqa: E402

TABLE = d7kits.table()
KITS = TABLE["kits"]
GAME = Path("/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 5 Complete (Steam 803600)")
INSTALLED = Path("/Volumes/Data/Projects/D5/Local/Installed D5ModKit/mods")


def test_rows_encode_per_kit_and_together():
    together = {}
    for name, kit in KITS.items():
        ev = {str(e["id"]): e["rows"] for e in kit["evilities"] if e.get("rows")}
        evility.table(ev)
        together.update(ev)
    rows, _, _ = evility.table(together)
    assert len(rows) < evility.MAX_ROWS


def test_ids_inside_the_band_and_unique():
    lo, hi = TABLE["evility_band"]
    seen = set()
    for name, kit in KITS.items():
        slots = [e["slot"] for e in kit["evilities"]]
        assert sorted(slots) == list(range(len(slots))) and len(slots) <= 4, name
        for e in kit["evilities"]:
            assert lo <= e["id"] <= hi and e["id"] not in seen, (name, e["id"])
            assert e["id"] == 29100 + 4 * kit["index"] + e["slot"], (name, e["id"])
            assert e.get("rows") or e.get("alias"), (name, e["id"])
            seen.add(e["id"])
    man = json.loads((ROOT / "d5lib/data/ownership_manifest.json").read_text())
    bands = man["namespaces"]["evility_id"]["bands"]
    assert any(b["start"] == lo and b["end"] == hi and b["owner"] == "kit" for b in bands)


def test_every_part_is_labelled_and_learn_lists_fit():
    for name, kit in KITS.items():
        for e in kit["evilities"]:
            for p in e["parts"]:
                assert p["label"] in TABLE["labels"] and p["note"], (name, p["d7"])
        for n in kit.get("not_implemented", []):
            assert n["why"], (name, n["d7"])
        assert len(kit["specials"]) + len(kit.get("spells", [])) <= d7kits.LEARN_SLOTS, name
        assert kit["overload"]["label"] in TABLE["labels"] and 300 <= kit["overload"]["id"] <= 29999, name


def test_asagi_is_stopped_not_built():
    assert "DRPG_Core_AsagiAsagiri_173" not in KITS
    assert "DRPG_Core_AsagiAsagiri_173" in TABLE["stopped"]


@pytest.mark.skipif(not (GAME.exists() and INSTALLED.exists()), reason="needs the clean game and installed packs")
@pytest.mark.parametrize("name", ["DRPG_Core_Piyori_117", "D4_Unique_440"])
def test_apply_gate_and_idempotence(tmp_path, name):
    from d5lib import gamefs
    src = INSTALLED / name
    if not src.exists():
        pytest.skip(f"{name} not installed")
    dest = tmp_path / name
    subprocess.run(["cp", "-cR", str(src), str(dest)], check=True)
    fs = gamefs.GameFS(str(GAME))
    d7kits.apply(dest, fs)
    snap = {p.relative_to(dest): p.read_bytes() for p in dest.rglob("*.json")}
    d7kits.apply(dest, fs)
    assert snap == {p.relative_to(dest): p.read_bytes() for p in dest.rglob("*.json")}
    ok, why = d7kits.gate(dest, fs)
    assert ok, why
    kit = KITS[name]
    base = next(r for r in json.loads((dest / "patches/db/char.dat.json").read_text())["added"]
                if r["id"] == kit["class_id"])
    assert base["evility1"] == kit["evilities"][0]["id"] and base["overload_id"] == kit["overload"]["id"]
    of = json.loads((dest / "patches/outfits/outfits.json").read_text())
    old = next(r for r in json.loads((src / "patches/db/char.dat.json").read_text())["added"]
               if r["id"] == kit["class_id"])
    for b, slot in of.get("pairs", []):
        own = of["own_fields"][str(slot)]
        assert own["evilities"]["evility1"] == old["evility1"]
        assert own["overload"]["overload_id"] == old["overload_id"]
    shutil.rmtree(dest)
