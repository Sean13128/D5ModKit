#!/usr/bin/env python3
"""Stage the D1CFIELDS1 values on COPIES of already-built D1C packs, without a rebuild (D1CFIELDS1).

    python tools/apply_d1c_fields.py --src INSTALLED_MODS --out STAGED_MODS [--source-root DIR]

For every D1C_* pack in --src that is not excluded (IMPORT_EXCLUSIONS) the pack folder is copied to --out and only two
files change: patches/db/char.dat.json (move, jump, throw, counter, move type per rank row) and mod.json (the
`battle_fields` record, the rank keys, `importer_options.d1c_source_fields`, the first adaptation line) -- the same
edit the importer makes with `d1c_source_fields` on, so a bank is never touched.  Existing --out packs are refused.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from d5lib import d1cfieldaudit  # noqa: E402
from d5lib.importers import _d1c_batch as batch, _d1c_source as src  # noqa: E402

ADAPT = ('D5 receiver timing, attachments and progression are adaptations; movement, jump, throw (where the '
         'source has one), counter and move type 0/1 are source values (mod.json battle_fields); '
         'resistances, mastery and the rest of the battle block stay donor')


def patch_pack(pack, rows):
    """Edit one pack folder in place from the source rows -> number of field values changed."""
    mj = json.loads((pack / "mod.json").read_text())
    si = mj["source_import"]
    cj = json.loads((pack / "patches/db/char.dat.json").read_text())
    changed, ranks = 0, []
    for rank, built in zip(si["source_ranks"], cj["added"]):
        fields, prov = batch.battle_fields(rows[rank["id"]], f"row {rank['id']}")
        for key, value in fields.items():
            if built.get(key) != value:
                changed += 1
            built[key] = value
        rank["battle_fields"], rank["battle_provenance"] = fields, prov
        ranks.append(dict(source_id=rank["id"],
                          fields={k: dict(value=fields[k], **prov[k]) for k in fields},
                          donor=sorted(k for k in batch.BATTLE_DONOR if k not in fields)))
    si["battle_fields"] = dict(
        rule='D1CFIELDS1: battle block read from the source char.dat row; every field below is source-exact '
             'or rule-converted, the donor fields are listed with their reason',
        ranks=ranks, donor_reasons=dict(batch.BATTLE_DONOR))
    si["adaptations"][0] = ADAPT
    si.setdefault("importer_options", {})["d1c_source_fields"] = True
    (pack / "patches/db/char.dat.json").write_text(json.dumps(cj, indent=1))
    (pack / "mod.json").write_text(json.dumps(mj, indent=1, ensure_ascii=False))
    return changed


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--source-root")
    args = ap.parse_args(argv)
    import os
    named = os.environ.get("D5_IMPORT_EXCLUSIONS")
    excluded = set(json.loads(Path(named).read_text())["folders"]) if named else set()
    src.use(src.data(args.source_root))
    rows = d1cfieldaudit.load_rows(src.member(src.TABLE_MEMBER))
    args.out.mkdir(parents=True, exist_ok=True)
    total = 0
    for pack in sorted(args.src.iterdir()):
        if not pack.name.startswith("D1C_") or not (pack / "mod.json").is_file() or pack.name in excluded:
            continue
        dest = args.out / pack.name
        if dest.exists():
            raise SystemExit(f"{dest} exists; refusing to overwrite")
        shutil.copytree(pack, dest)
        n = patch_pack(dest, rows)
        total += n
        print(f"{pack.name}: {n} values changed")
    print(f"total {total}")


if __name__ == "__main__":
    main()
