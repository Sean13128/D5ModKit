#!/usr/bin/env python3
"""DRPGTEXTFIT1: the drawn width of Disgaea RPG description lines against the vanilla Disgaea 5 limit.

Width = the game's own per-character advances (``d5lib/importers/_drpg_textwidth.py``, from the decompile of 0x1402C8110 /
0x1402C8310).  The limit of a language slot is the widest line of the vanilla ``charhelp`` table in that slot.

  python tools/drpg_text_width.py --survey <Database_0.dat of a clean Disgaea 5 copy> --write   # (re)write drpg-text-width-limits.json
  python tools/drpg_text_width.py --mods <mods> [--json out] [--gate]                          # width of every description line of the packs

``--survey`` stores numbers only (limits, counts), never game text.  ``--gate`` exits 1 when any line of any language slot is wider
than its limit, 0 when none is, 2 when it could not run.
"""
import argparse
import collections
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from d5lib.importers import _drpg_textwidth as W  # noqa: E402

LANGS = ("JP", "EN", "FR", "CHN", "KOR")


def survey(database_dat):
    from d5lib import database
    db = database.load_database(str(database_dat))
    table = db.table("charhelp.dat")
    out = {}
    for lang in LANGS:
        ws = sorted((W.width(r[f"line{i}_{lang}"]) for r in table.rows for i in (1, 2, 3) if r[f"line{i}_{lang}"]), reverse=True)
        out[lang] = dict(max=ws[0], p99=ws[int(len(ws) * 0.01)], median=ws[len(ws) // 2], lines=len(ws),
                         widest_chars=None)
    return out, len(table.rows)


def write_limits(database_dat, path=W.LIMITS):
    stats, rows = survey(database_dat)
    doc = {
        "about": "DRPGTEXTFIT1: the limit of a description line per language slot = the widest line of the vanilla Disgaea 5 charhelp "
                 "table in that slot, measured with the game's own advances (_drpg_textwidth.py). Numbers only, no game text.",
        "unit": "layout units of the game's text advance (a CJK character is 26, a space 8, ASCII round(entry*0.67)); kerning not applied",
        "evidence_class": "game font data: per-character advance from the decompiled game code (0x1402C8110, 0x1402C8310), applied to the "
                          "vanilla charhelp table of a clean Disgaea 5 Complete copy (Disgaea Source/, depot 803601, build 3528766)",
        "vanilla_rows": rows,
        "limits": {k: v["max"] for k, v in stats.items()},
        "survey": {k: {a: b for a, b in v.items() if a != "widest_chars"} for k, v in stats.items()},
        "calibration": {
            "capture": "Research/import-checklist/evidence/DRPG_Core_Majolene_95/live1127valtext_unit_info_description.png (1152 px wide)",
            "px_per_unit_EN": 0.677,
            "how": "EN line 2 of the capture is 496 px wide (x 338..834) and measures 733 units; line 1 measures 1207 units = about 817 px "
                   "from x 337, i.e. it ends at about x 1154, past the 1152 px screen edge: only 'Abys' + part of 's.' is not drawn. "
                   "The text is not clipped by the panel; it runs over the panel border to the screen edge.",
            "panel_right_edge_px": 1085,
            "panel_width_units_EN": 1105,
            "vanilla_EN_max_px": round(0.677 * stats["EN"]["max"]),
            "note": "the vanilla maximum is a design limit well inside the panel (about 415 px of 748); the panel itself would take "
                    "about 1100 EN units. JP, CHN and KOR panel widths are not measured (NOT VERIFIED).",
        },
    }
    Path(path).write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return doc


def pack_widths(mods, limits):
    """{pack: [(lang, line no, width, limit)]} for every description line of every DRPG pack of ``mods``"""
    out = {}
    for pack in sorted(Path(mods).iterdir()):
        p = pack / "patches/db/charhelp.dat.json"
        if not p.is_file() or not pack.name.startswith("DRPG_"):
            continue
        rows = json.loads(p.read_text(encoding="utf-8"))["added"]
        out[pack.name] = [(lang, i, W.width(r[f"line{i}_{lang}"]), limits[lang], r[f"line{i}_{lang}"])
                          for r in rows for lang in LANGS for i in (1, 2, 3)]
    return out


def report(mods, limits):
    per, over, worst = collections.Counter(), collections.Counter(), []
    packs_over = set()
    total = collections.Counter()
    for pack, lines in pack_widths(mods, limits).items():
        for lang, i, w, lim, text in lines:
            total[lang] += 1
            if w > lim:
                over[lang] += 1
                packs_over.add(pack)
                worst.append((w - lim, w, lim, lang, i, pack))
    worst.sort(reverse=True)
    return dict(lines=dict(total), over=dict(over), packs_over=len(packs_over),
                worst10=[dict(over_by=a, width=b, limit=c, lang=d, line=e, pack=f) for a, b, c, d, e, f in worst[:10]])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--survey", type=Path, metavar="DATABASE_DAT")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--mods", type=Path)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--gate", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.survey:
            if args.write:
                doc = write_limits(args.survey)
                print("wrote", W.LIMITS, doc["limits"])
            else:
                print(json.dumps(survey(args.survey)[0], indent=1))
            return 0
        if not args.mods:
            ap.error("--survey or --mods")
        limits = W.load_limits()["limits"]
        rep = report(args.mods, limits)
    except Exception as exc:                     # noqa: BLE001 (a gate that cannot look must not pass)
        print(f"cannot run: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    if args.json:
        args.json.write_text(json.dumps(rep, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"limits {limits}")
    print(f"{rep['packs_over']} packs with a line over its limit; lines over per language: {rep['over'] or 'none'} (of {rep['lines']})")
    for w in rep["worst10"]:
        print(f"  worst: {w['pack']} {w['lang']} line{w['line']} width {w['width']} limit {w['limit']} (+{w['over_by']})")
    if args.gate:
        ok = not rep["over"]
        print("WIDTH GATE " + ("PASS" if ok else "FAIL"))
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
