#!/usr/bin/env python3
"""DRPGFIELDS1: export the Disgaea RPG source idle clocks of many looks, tolerating the ones that cannot be exported.

`tools/rpg_idle_sources.py` stops at the first unit it cannot export; this one writes the units that work and a
`skipped.json` that says why each of the others did not (the clips live in `prefabs/characters/<look>`, the pictures in
`atlas/chara/battle/wait_front|back`).  The folder it writes is what `tools/import_game.py drpg --drpg-idle-sources`
reads: one picture folder per unit plus `rpg-idle-timings.json` (docs/RPG_IDLE_TIMING.md).  Game data: scratch only,
never the repo.

  PYTHONPATH=<UnityPy folder> python tools/drpg_idle_export.py --rpg-root <.../files/assetbundle> \\
      --from-mods <mods folder of built DRPG packs> --output <new folder>

--from-mods reads every pack's `source_import.leased_ids.looks`; humanoid looks only (a monster-route body has no 6001 /
6007 idle animations for the idle tool to repair).  Or pass --uids 232,225.
"""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from d5lib import rpgclips  # noqa: E402


def looks_of(mods, kinds=("humanoid",)):
    out = {}
    for d in sorted(Path(mods).iterdir()):
        mj = d / "mod.json"
        if not (d.name.startswith("DRPG_") and mj.is_file()):
            continue
        si = json.loads(mj.read_text(encoding="utf-8")).get("source_import") or {}
        for lk in (si.get("leased_ids") or {}).get("looks", []):
            if lk.get("type") in kinds:
                out[int(lk["id"])] = d.name
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rpg-root", action="append", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path, help="a new folder")
    ap.add_argument("--from-mods", type=Path)
    ap.add_argument("--uids")
    ap.add_argument("--layers", action="store_true",
                    help="TECDRPG6: draw every sprite layer of the wait clip (long hair, a cape) with the body, not the body only")
    args = ap.parse_args(argv)
    if args.output.exists():
        ap.error("output exists; use a new folder")
    if args.uids:
        units = {int(u): None for u in args.uids.split(",")}
    elif args.from_mods:
        units = looks_of(args.from_mods)
    else:
        ap.error("give --from-mods or --uids")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    skipped, body, evidence = {}, {}, {}
    with tempfile.TemporaryDirectory(prefix=".drpg-idle-", dir=args.output.parent) as tmp:
        staging = Path(tmp) / "sources"
        staging.mkdir()
        for uid in sorted(units):
            try:
                unit, audit = rpgclips.export_unit(uid, args.rpg_root, staging, layers=args.layers)
                body[str(uid)], evidence[str(uid)] = unit, audit
            except Exception as exc:                      # noqa: BLE001
                skipped[str(uid)] = f"{type(exc).__name__}: {exc}"
                if (staging / str(uid)).exists():
                    import shutil
                    shutil.rmtree(staging / str(uid))
        (staging / "rpg-idle-timings.json").write_text(json.dumps({"units": body}, indent=2), encoding="utf-8")
        (staging / "evidence.json").write_text(json.dumps({"units": evidence}, indent=2), encoding="utf-8")
        (staging / "skipped.json").write_text(json.dumps(skipped, indent=2), encoding="utf-8")
        os.rename(staging, args.output)
    print(f"exported {len(body)} units, skipped {len(skipped)}; {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
