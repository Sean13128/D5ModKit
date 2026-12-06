"""COPYBANK1: report (and gate) caster copies that bind a bank lacking the motions the script plays on them.

    python tools/check_copy_banks.py MODS_DIR [MODS_DIR ...] [--json OUT] [-v]

Only char rows whose copy binds another bank than the caster's own are looked at (art id below 3000 ending in 1 / 2).
Exit 1 when a pack has a broken copy (d5lib/copybank.py, importcore.copy_bank_gate)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from d5lib import copybank, importcore  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mods", nargs="+", type=Path)
    ap.add_argument("--json", type=Path)
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    folders = sorted(p for root in a.mods for p in (root.iterdir() if (root / "mod.json").exists() is False else [root])
                     if (p / "mod.json").is_file())
    sv = copybank.CopyBankSurvey(skill_roots=folders)
    recs, failed = [], []
    for mod in folders:
        rs = sv.check_mod(mod)
        recs += rs
        ok, why = importcore.copy_bank_gate(mod, sv)
        if rs or a.v:
            print(f"{mod.name}: {len(rs)} copies, {'PASS' if ok else 'FAIL ' + why}")
        if not ok:
            failed.append(mod.name)
    print(f"{len(folders)} packs, {len(failed)} fail: {failed}")
    if a.json:
        a.json.write_text(json.dumps(recs, indent=1) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
