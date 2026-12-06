"""D1C source-versus-built field audit (D1CFIELDS1): report and gate.

For every built D1C pack (a folder with mod.json and patches/db/char.dat.json) it reads the pack's source ranks, looks
the same rows up in the Disgaea 1 Complete character table (start.dat member 43, 224-byte rows) and compares the fields
the importer carries with the built D5 row:

    MOV (+0x7C), JMP (+0x4B), throw (+0x66), counter (+0x8E), move_type (+0x7E)

A value the importer deliberately leaves on the donor is listed as `donor` and never fails the gate: a move or jump or
throw of 0, and move type 2.  The earlier importer wrote the donor's numbers for all five (ACCURACY1 values research,
2026-11-26: MOV 48, JMP 52, counter 48, throw 59, move_type 9 field values differed).

The offsets are written out here on purpose and independently of `_d1c_batch.BATTLE_LAYOUT`; the evidence for each one
is in Subprojects/Engine-Extensions/D1CFIELDS1-REPORT.md.

    python tools/d1c_fields_audit.py --mods DIR [--source-root DIR] [--json OUT] [--gate]

Exit 0 unless --gate is given and a carried field differs from the source.
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

STRIDE, HEADER = 224, 8
CARRIED = {"MOV": (0x7C, "<B", 1), "JMP": (0x4B, "<B", 1), "throw": (0x66, "<H", 1), "counter": (0x8E, "<B", 0)}
MOVE_TYPE = (0x7E, "<B")
IDENTITY = ("<H", 0x5E)


def load_rows(table):
    """{character id: 224-byte row} from the member-43 bytes (first row wins on a repeated id)."""
    raw = bytes(table)
    count = struct.unpack_from("<I", raw)[0]
    if len(raw) < HEADER + count * STRIDE:
        raise ValueError("character table is shorter than its row count")
    rows = {}
    for i in range(count):
        row = raw[HEADER + i * STRIDE: HEADER + (i + 1) * STRIDE]
        rows.setdefault(struct.unpack_from(IDENTITY[0], row, IDENTITY[1])[0], row)
    return rows


def expected(row):
    """Independent reading of one source row -> ({D5 field: value} carried, {field: reason} left on the donor)."""
    want, donor = {}, {}
    for name, (offset, fmt, minimum) in CARRIED.items():
        value = struct.unpack_from(fmt, row, offset)[0]
        if value >= minimum:
            want[name] = value
        else:
            donor[name] = value
    value = struct.unpack_from(MOVE_TYPE[1], row, MOVE_TYPE[0])[0]
    if value in (0, 1):
        want["move_type"] = value
    else:
        donor["move_type"] = value
    return want, donor


def built_rows(pack):
    rows = json.loads((Path(pack) / "patches/db/char.dat.json").read_text()).get("added")
    if not rows:
        raise ValueError(f"{pack}: patches/db/char.dat.json has no added rows")
    return rows


def audit_pack(pack, rows):
    pack = Path(pack)
    meta = json.loads((pack / "mod.json").read_text())
    si = meta["source_import"]
    built = built_rows(pack)
    out = dict(pack=pack.name, ranks=[], mismatches=[], donor=[],
               carried_by_importer=bool(si.get("battle_fields")))
    if len(built) != len(si["source_ranks"]):
        raise ValueError(f"{pack.name}: {len(built)} built rows for {len(si['source_ranks'])} source ranks")
    for k, (rank, b) in enumerate(zip(si["source_ranks"], built)):
        want, donor = expected(rows[rank["id"]])
        differing = []
        for field, value in want.items():
            if b.get(field) != value:
                differing.append(field)
                out["mismatches"].append(dict(rank=k, source_id=rank["id"], field=field, source=value, built=b.get(field)))
        for field, value in donor.items():
            out["donor"].append(dict(rank=k, field=field, source=value, built=b.get(field)))
        out["ranks"].append(dict(rank=k, source_id=rank["id"], compared=len(want), differing=sorted(differing)))
    return out


def run(mods, table, packs=None):
    rows = load_rows(table)
    mods = Path(mods)
    names = packs or sorted(p.name for p in mods.iterdir() if p.name.startswith("D1C_") and (p / "mod.json").is_file())
    results = [audit_pack(mods / n, rows) for n in names]
    failed = [r["pack"] for r in results if r["mismatches"]]
    return dict(schema="d1c-fields-audit/1", mods=str(mods),
                compared=sum(sum(x["compared"] for x in r["ranks"]) for r in results),
                mismatches=sum(len(r["mismatches"]) for r in results), failed_packs=failed, packs=results)


def render(report):
    lines = [f"D1C field audit: {len(report['packs'])} packs, {report['compared']} carried-field comparisons, "
             f"{report['mismatches']} differ from the source row, {len(report['failed_packs'])} packs fail"]
    for r in report["packs"]:
        by = {}
        for m in r["mismatches"]:
            by.setdefault(m["field"], []).append(m)
        status = "FAIL" if r["mismatches"] else "PASS"
        lines.append(f"  {status} {r['pack']:<20} differing {len(r['mismatches']):>3}  "
                     + ", ".join(f"{f} x{len(v)}" for f, v in sorted(by.items())))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mods", type=Path, required=True, help="folder of built D1C_* packs (a staged mods folder or the install)")
    ap.add_argument("--source-root", help="a romfs folder holding data/SUBDATA.DAT (default: the prepared D1C source)")
    ap.add_argument("--packs", help="comma-separated pack folders (default: every D1C_* pack in --mods)")
    ap.add_argument("--json", type=Path, help="write the full report here")
    ap.add_argument("--gate", action="store_true", help="exit 1 when a carried field differs from the source")
    args = ap.parse_args(argv)
    from d5lib.importers import _d1c_source as src
    src.use(src.data(args.source_root))
    report = run(args.mods, src.member(src.TABLE_MEMBER), [p for p in (args.packs or "").split(",") if p] or None)
    print(render(report))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=1) + "\n")
    return 1 if args.gate and report["failed_packs"] else 0
