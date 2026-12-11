#!/usr/bin/env python3
"""OUTFITVOICE1: give the Disgaea RPG outfits of D5's own characters (DRPG_Outfits_* packs) their own voices.

Disgaea RPG has a battle voice bank per look.  For every look of an outfit pack (`patches/outfits/drpg_units.json`):

* own   -- its bank holds recordings the character's base look (the catalog's `twin`) does not: the bank is imported
           as a custom voice (d5lib.drpgvoice.import_voice, the same route and gate as the DRPG core packs) and the
           row is declared in outfits.json `own_voice`, so outfits._follow_base keeps it.  Looks whose banks hold
           the same recordings share ONE voice.
* base  -- no readable bank, a silent bank, or only the base look's recordings: the row follows its character
           (as every outfit row did before).

Copies each pack from --installed to --out (the installed folder is only read) and writes patches/voices/,
patches/db/char.dat.json (voice_id of the own rows) and patches/outfits/outfits.json (`own_voice`).

  python tools/drpg_outfit_voice.py --installed "<kit>/mods" --out <stage>/mods --source <DRPG source> \
      [--only Killia,Etna] [--mode own|base] [--allocate] [--plan-only] [--report <dir>]

--source: a prepared source folder (tools/prep_source.py) or a plain copy of the Disgaea RPG `extracted/` tree with
its MANIFEST.json (every bank is checked against it).  --mode base puts the packs back on the old path (every
outfit follows its character).  --allocate records voice ids for new groups in
d5lib/importers/drpg-outfit-voice-leases.json (otherwise a group without a lease is reported and follows).
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT))
sys.dont_write_bytecode = True
from d5lib import drpgvoice as dv  # noqa: E402

CATALOG = KIT / "d5lib/data/drpg_outfit_catalog.json"


def catalog():
    return {c["mod"]: c for c in json.loads(CATALOG.read_text(encoding="utf-8"))["characters"]}


def open_source(path):
    """-> (source, manifest) for read_bank"""
    from d5lib import sourcefolder
    p = Path(path)
    if (p / sourcefolder.MANIFEST_FILE).is_file():
        from d5lib.importers import _drpg_source
        return _drpg_source.data(p), None
    return p, dv.source_manifest(p)


def names_of(pack, entry):
    doc = json.loads((pack / "patches/outfits/outfits.json").read_text(encoding="utf-8"))
    who = entry.get("name") or pack.name.replace("DRPG_Outfits_", "")
    return {int(k): f"{who} ({v})" for k, v in (doc.get("names") or {}).items()}


def packs(installed, only=None):
    out = sorted(p for p in Path(installed).glob("DRPG_Outfits_*") if (p / "patches/outfits/drpg_units.json").is_file())
    if only:
        want = {w if w.startswith("DRPG_Outfits_") else f"DRPG_Outfits_{w}" for w in only}
        out = [p for p in out if p.name in want]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--installed", required=True, type=Path, help="mods folder holding the packs (read only)")
    ap.add_argument("--out", type=Path, help="staging mods folder (packs are copied here and changed)")
    ap.add_argument("--source", required=True, type=Path)
    ap.add_argument("--only", help="comma-separated pack names (Killia or DRPG_Outfits_Killia)")
    ap.add_argument("--mode", choices=dv.OUTFIT_MODES, default="own")
    ap.add_argument("--allocate", action="store_true", help="record voice ids for groups that have none")
    ap.add_argument("--plan-only", action="store_true", help="print the per-look decisions; write nothing")
    ap.add_argument("--report", type=Path)
    a = ap.parse_args(argv)
    cat = catalog()
    source, manifest = open_source(a.source)
    todo = packs(a.installed, a.only.split(",") if a.only else None)
    plans = {p.name: dv.plan_outfit_voices(p, source, cat.get(p.name, {}).get("twin"), manifest) for p in todo}
    if a.plan_only:
        for name, pl in plans.items():
            print(name, json.dumps({k: v for k, v in pl.items() if k != "looks"}))
            for e in pl["looks"]:
                print(f"  look {e['look']:4d} row {e['row']:4d}: {e['decision']:4s} group {e['group']}  {e['reason']}")
        return 0
    if not a.out:
        ap.error("--out is required unless --plan-only")
    if a.out.resolve() == a.installed.resolve():
        ap.error("--out must not be the installed mods folder")
    lease = dv.outfit_leases()
    if a.mode == "own" and a.allocate:
        wanted = {(first, name) for name, pl in plans.items() for first in pl["groups"]}
        lease = {k: v for k, v in dv.allocate_outfit_leases(wanted).items()}
    a.out.mkdir(parents=True, exist_ok=True)
    results, failed = {}, 0
    for p in todo:
        dst = a.out / p.name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(p, dst)
        r = dv.apply_outfit_voices(dst, source, cat.get(p.name, {}).get("twin"), a.mode, lease=lease,
                                   manifest=manifest, names=names_of(dst, cat.get(p.name, {})))
        ok, problems, stats = dv.voice_gate(dst)
        failed += not ok
        own = [e for e in r["looks"] if e["voice_id"]]
        results[p.name] = dict(mode=a.mode, looks=len(r["looks"]) or len(dv.outfit_units(dst)), own=len(own),
                               voices=[v["voice_id"] for v in r["voices"]],
                               shared=[v["looks"] for v in r["voices"] if len(v["looks"]) > 1],
                               base=[dict(look=e["look"], reason=e["reason"]) for e in r["looks"]
                                     if e["decision"] == "base"],
                               gate_ok=ok, problems=problems, files=stats["files"], seconds=stats["seconds"])
        print(f"{p.name}: {len(own)} look(s) own voice in {len(r['voices'])} voice(s), "
              f"{len(results[p.name]['base'])} follow; gate {'PASS' if ok else 'FAIL'}"
              + (f" {problems[:3]}" if problems else ""), flush=True)
    if a.report:
        a.report.mkdir(parents=True, exist_ok=True)
        (a.report / "outfit-voices.json").write_text(json.dumps(results, indent=1) + "\n")
    tot = [sum(r[k] for r in results.values()) for k in ("looks", "own")]
    print(f"{len(results)} pack(s): {tot[1]} of {tot[0]} looks own voice, "
          f"{sum(len(r['voices']) for r in results.values())} voice(s); gate failures {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
