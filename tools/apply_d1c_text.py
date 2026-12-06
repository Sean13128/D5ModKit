#!/usr/bin/env python3
"""Stage the D1CTEXT1 descriptions on COPIES of already-built D1C packs, without a rebuild (D1CTEXT1).

    python tools/apply_d1c_text.py --src INSTALLED_MODS --out STAGED_MODS --source-root ROMFS_DIR [--exclusions JSON]

For every D1C_* pack in --src that is not excluded and whose source character row has a description, the pack folder is
copied to --out and only two files change: patches/db/charhelp.dat.json (the three lines of each of the five language slots,
the same text and fitting the importer now writes: ``_d1c_text.slots``) and mod.json (``source_import.help_source``).  Packs
whose source row has no description are copied unchanged and listed.  A bank is never touched.  Existing --out packs are
refused.  ``--source-root`` is a folder holding ``data/SUBDATA.DAT`` (and, for the French lines, ``data/SUBDATA_FR.DAT``).
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from d5lib.importers import _d1c_source as src, _d1c_text as text  # noqa: E402


def _load(path):
    """(document, writer): the writer puts a changed document back in the file's own layout (indent, final newline)"""
    raw = Path(path).read_text(encoding="utf-8")
    doc = json.loads(raw)
    style = next(((i, nl) for i in (1, 2) for nl in ("", "\n")
                  if json.dumps(doc, indent=i, ensure_ascii=False) + nl == raw), (1, ""))

    def write(new):
        Path(path).write_text(json.dumps(new, indent=style[0], ensure_ascii=False) + style[1], encoding="utf-8")
    return doc, write


def patch_pack(pack):
    """Edit one pack folder in place -> the description id written, or None when its source row has none."""
    mj, write_mod = _load(pack / "mod.json")
    si = mj["source_import"]
    source_id = si["source_ranks"][0]["id"]
    found = text.slots(source_id)
    if found is None:
        return None
    hj, write_help = _load(pack / "patches/db/charhelp.dat.json")
    if len(hj["added"]) != 1:
        raise SystemExit(f"{pack.name}: expected one charhelp row, found {len(hj['added'])}")
    row = hj["added"][0]
    for slot, lines in found["lines"].items():
        for n, line in enumerate(lines, 1):
            row[f"line{n}_{slot}"] = line
    si["help_source"] = dict(kind="source-description", table="start.dat[47]", description_id=found["id"],
                             character_row=source_id, slot_source=found["source"], cut=found["cut"],
                             french_present=found["french"])
    write_help(hj)
    write_mod(mj)
    return found["id"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--source-root", required=True)
    ap.add_argument("--exclusions", type=Path, help="IMPORT-EXCLUSIONS.json: its `folders` are skipped")
    args = ap.parse_args(argv)
    excluded = set(json.loads(args.exclusions.read_text())["folders"]) if args.exclusions else set()
    src.use(src.data(args.source_root))
    if src.french_path() is None:
        raise SystemExit("SUBDATA_FR.DAT (a known build) is not beside SUBDATA.DAT: the French lines cannot be written")
    args.out.mkdir(parents=True, exist_ok=True)
    done = unchanged = 0
    for pack in sorted(args.src.iterdir()):
        if not pack.name.startswith("D1C_") or not (pack / "mod.json").is_file() or pack.name in excluded:
            continue
        if not (json.loads((pack / "mod.json").read_text(encoding="utf-8")).get("source_import") or {}).get("source_ranks"):
            print(f"{pack.name}: not a character pack, skipped")
            continue
        dest = args.out / pack.name
        if dest.exists():
            raise SystemExit(f"{dest} exists; refusing to overwrite")
        shutil.copytree(pack, dest)
        did = patch_pack(dest)
        if did is None:
            unchanged += 1
            print(f"{pack.name}: no source description, copied unchanged")
        else:
            done += 1
            print(f"{pack.name}: description {did}")
    print(f"described {done}, unchanged {unchanged}")


if __name__ == "__main__":
    main()
