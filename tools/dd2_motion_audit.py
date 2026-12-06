#!/usr/bin/env python3
"""DD2TRACKS1: how much of a DD2 pack's body bank is the SOURCE game's own tracks.

    python tools/dd2_motion_audit.py MODS_DIR [--gate] [--json OUT] [--source-root DUMP] [--min 0.9]

For every DD2_* pack under MODS_DIR that has a lease: each motion id the source game holds for the character
(the body's own animations, plus the shared humanoid block anm00001 block 1 for a humanoid) is looked up in
the pack's main bank and classed

    source   the pack animation has the source animation's node tree: same nodes in walk order, same key
             times and the same drawn/empty pattern per key (what a key-for-key conversion keeps; transforms,
             cells and control flags are not part of the test, the importer normalises those)
    other    the id is in the bank with another tree (a prepared pose on a Disgaea 5 donor motion, a held pose)
    missing  the id is not in the bank

Report: counts per pack.  Gate (--gate): exit 1 when a pack's `source` share is under --min (default 0.90).
The source side is read with the kit's D2 reader only (d5lib.d2anm through _dd2_baseline.decode_dd2); the
independent check of the pictures is Tools/source_readers/dd2/compare.py in the project.  Limits: the test
proves the track structure, not the pixels and not that the game plays it.  Read-only.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MIN_SHARE = 0.90
BANK_DIR = "files/Anime/ANM_HI_JP.dat"


def signature(block, animation):
    """The node tree of one animation as a comparable value: per node in walk order (depth, key times, drawn?)."""
    out = []
    for ni, depth, _parent in block.walk(animation.root):
        keys = block.node_keys(block.nodes[ni])
        out.append((depth, tuple((k.time, bool(k.cell)) for k in keys)))
    return tuple(out)


def source_signatures(body, common=None):
    """{motion id: signature} of a decoded source body (and the shared block for a humanoid; own ids win)."""
    sigs = {}
    if common is not None:
        b = common.blocks[0]
        sigs.update({a.id: signature(b, a) for a in b.animations})
    b = body.blocks[0]
    sigs.update({a.id: signature(b, a) for a in b.animations})
    sigs.pop(0, None)
    return sigs


def audit_bank(bank, sigs):
    """-> dict(total, source, other, missing, share, other_ids, missing_ids) for a pack bank against source signatures."""
    block = bank.blocks[0]
    have = {a.id: a for a in block.animations}
    source, other, missing = [], [], []
    for aid, sig in sorted(sigs.items()):
        if aid not in have:
            missing.append(aid)
        elif signature(block, have[aid]) == sig:
            source.append(aid)
        else:
            other.append(aid)
    total = len(sigs)
    return dict(total=total, source=len(source), other=len(other), missing=len(missing),
                share=(len(source) / total if total else 0.0), other_ids=other, missing_ids=missing,
                pack_only=len(set(have) - set(sigs) - {0}))


def gate(row, minimum=MIN_SHARE):
    ok = row["share"] >= minimum
    return ok, (f"{row['source']} of {row['total']} source motions are source tracks ({row['share']:.0%}), "
                f"{row['other']} other, {row['missing']} missing" + ("" if ok else f"; needs {minimum:.0%}"))


def audit(mods_dir, source_root=None, minimum=MIN_SHARE):
    from d5lib import anm, dd2source
    from d5lib.importers import _dd2_baseline as base, _dd2_prepare as prep, _dd2_source as sources
    sys.path.insert(0, str(sources.forge_root()))
    from forge import nisfiles
    data = sources.data_dir(source_root)
    tables = dd2source.Tables(dd2source.Nispack(data.path("START_4.dat").read_bytes()))
    leases = base.leases()
    common = None
    rows = {}
    for pack in sorted(p for p in Path(mods_dir).iterdir() if p.is_dir() and p.name in leases):
        lease = leases[pack.name]
        if lease.get("parked"):
            continue
        path = pack / BANK_DIR / f"anm{lease['physical']:05d}.lzs"
        if not path.is_file():
            continue
        body_id = tables.chars[lease["source_id"]]["body"]
        body = base.decode_dd2(nisfiles.expand(prep.archive_member(data, "ANM_HI", f"anm{body_id:05d}.lzs")[0]))
        shared = None
        if lease["body_kind"] == "humanoid":
            if common is None:
                common = base.decode_dd2(nisfiles.expand(prep.archive_member(data, "ANM_HI", "anm00001.lzs")[0]))
            shared = common
        row = audit_bank(anm.load(path), source_signatures(body, shared))
        row.update(kind=lease["kind"], body_kind=lease["body_kind"], body=body_id)
        row["ok"], row["why"] = gate(row, minimum)
        rows[pack.name] = row
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mods", type=Path)
    ap.add_argument("--gate", action="store_true", help="exit 1 when a pack is under the threshold")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--source-root", type=Path, help="a DD2 dump (default: the prepared source folder)")
    ap.add_argument("--min", type=float, default=MIN_SHARE)
    args = ap.parse_args(argv)
    rows = audit(args.mods, args.source_root, args.min)
    print(f"{'pack':<18} {'kind':<7} {'body':<9} {'source ids':>10} {'source':>7} {'other':>6} {'missing':>8} {'share':>6}  result")
    for name, r in rows.items():
        print(f"{name:<18} {r['kind']:<7} {r['body_kind']:<9} {r['total']:>10} {r['source']:>7} {r['other']:>6} "
              f"{r['missing']:>8} {r['share']:>6.0%}  {'PASS' if r['ok'] else 'FAIL'}")
    failed = [n for n, r in rows.items() if not r["ok"]]
    print(f"{len(rows)} pack(s), {len(failed)} under {args.min:.0%}" + (": " + ", ".join(failed) if failed else ""))
    if args.json:
        args.json.write_text(json.dumps(rows, indent=1) + "\n")
    return 1 if (args.gate and failed) else 0


if __name__ == "__main__":
    raise SystemExit(main())
