#!/usr/bin/env python3
"""DRPGTEXT1: Disgaea RPG packs' text slots against the source and the language rule.

Reads built packs (char.dat.json, charhelp.dat.json, mod.json), never the game.  For every DRPG_Core_* / DRPG_Sample_* pack it
derives, from the prepared source folder, what each name / title / description slot must hold
(``d5lib/importers/_drpg_langtext.py``) and reports the differences.  Report mode lists them; ``--gate`` exits 1 when a
threshold is passed:

  * a JP slot has no Japanese characters while the source has Japanese text (name, title, profile);
  * a slot is over its byte size (name 51, title 67, description line 91 usable bytes);
  * a description is the old filler ("A visitor from Disgaea RPG." ...);
  * a language disagrees with the rule: JP = source, EN = community or provisional, FR / CHN / KOR = the EN text;
    the playtest tag " (TAG)" (--name-tag) is part of the rule and is compared as such, never as a mismatch with the source name;
  * (DRPGTEXTFIT1, always) a description line is wider than the vanilla maximum drawn width of its language slot (tools/drpg_text_width.py;
    with --fit the rule itself is the width-fitted text);
  * (with --charset) a JP slot holds a character no D5 Japanese text column uses, so the D5 fonts may not draw it.

Also counts, per slot, how many packs are source / community / provisional / fallback / group / gap.
Exit 0 = pass, 1 = over a threshold, 2 = a check could not run (no prepared folder, no charset in gate mode).

  python tools/drpg_text_audit.py --mods <mods> --prepared <prepared folder> [--charset FILE] [--name-tag DRPG] [--fit] [--json out] [--gate]
  python tools/drpg_text_audit.py --make-charset OUT --game-path <Disgaea 5> --state <kit state>   # the D5 Japanese character set
"""
import argparse
import collections
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from d5lib.importers import _drpg_langtext as L  # noqa: E402
from d5lib.importers import _drpg_wikien as W  # noqa: E402
from d5lib.importers import drpg_titles  # noqa: E402


def make_charset(out, game_path, state):
    from d5lib import database
    from d5lib.importers import _drpg_build
    fs = _drpg_build.source_fs(dict(game_path=game_path, state_root=state))
    chars, tables = set(), 0
    for m in fs.list_members("Database/Database_0.dat"):
        try:
            t = database.load_table(m, fs.read("Database/Database_0.dat/" + m))
        except Exception:                        # noqa: BLE001 (members that are not tables)
            continue
        hit = False
        for row in t.rows:
            for k in row.keys():
                v = row.get(k) if k.endswith("_JP") else None
                if isinstance(v, str):
                    hit = True
                    chars |= set(v)
        tables += hit
    Path(out).write_text("".join(sorted(chars)), encoding="utf-8")
    return len(chars), tables


def audit(mods, prepared, charset=None, tag=L.DEFAULT_TAG, only=None, fit=False, wiki_en=False, desc_source=L.DESC_INTRO, source_gate=False):
    master, intro, titles = L.load_inputs(prepared)
    options = {L.TAG_OPTION: tag}
    if fit:
        options[L.FIT_OPTION] = L.FIT_WIDTH
    if wiki_en:
        options[W.OPTION] = W.ON
    options[L.DESC_OPTION] = desc_source
    wiki = W.of(options)
    packs, kinds, problems = {}, collections.defaultdict(collections.Counter), 0
    for pack in sorted(Path(mods).iterdir()):
        if not (pack / "mod.json").is_file() or not pack.name.startswith("DRPG_"):
            continue
        if only and not any(o in pack.name for o in only):
            continue
        base = L.base_id_of(pack)
        bad = L.check(pack, base, master, intro, options, titles, charset=charset, widths=True)
        row = master[base]
        if source_gate or desc_source != L.DESC_INTRO:     # DRPGDESC1: against the SOURCE, whatever option built the pack
            bad += L.description_problems(pack, base, row, intro)
        pick, alts, why = L.pick_text(base, row, intro, options)
        chars = json.loads((pack / "patches/db/char.dat.json").read_text(encoding="utf-8"))["added"]
        plan = L.plan(base, row, pick, drpg_titles.title_of(base, titles), L.strip_tag(chars[0]["name_EN"], tag), tag,
                      fit=fit, wiki=wiki)
        for (t, lang), k in L.slot_kinds(plan).items():
            kinds[f"{t}_{lang}"][k] += 1
        packs[pack.name] = dict(base_id=base, problems=bad, desc=plan["desc_kind"], title=plan["title_kind"], gap_reason=why,
                                source_row=pick["id"] if pick else None, source_table=pick["table"] if pick else None, cut=plan["cut"])
        problems += len(bad)
    return dict(packs=packs, slot_kinds={k: dict(v) for k, v in sorted(kinds.items())}, problems=problems,
                packs_with_problems=sum(1 for p in packs.values() if p["problems"]), pack_count=len(packs),
                glyph_check=charset is not None, name_tag=tag, fit=fit)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mods", type=Path)
    ap.add_argument("--prepared", type=Path)
    ap.add_argument("--charset", type=Path, help="file of the characters D5's Japanese text columns use (--make-charset)")
    ap.add_argument("--make-charset", type=Path, metavar="OUT")
    ap.add_argument("--game-path", type=Path)
    ap.add_argument("--state", type=Path)
    ap.add_argument("--name-tag", default=L.DEFAULT_TAG, help="the playtest tag of the name slots; '' = none")
    ap.add_argument("--fit", action="store_true", help="the rule is the DRPGTEXTFIT1 one (description lines fitted by drawn width)")
    ap.add_argument("--wiki-en", type=Path, metavar="TEXTS", help="the rule is the DRPGWIKIEN1 one (community English from the Disgaea RPG Wiki); TEXTS = the local description file; needs --fit")
    ap.add_argument("--desc-source", choices=L.DESC_MODES, default=L.DESC_INTRO, help="DRPGDESC1: the rule is the one of importer option drpg_desc_source (implies --source-gate)")
    ap.add_argument("--source-gate", action="store_true", help="DRPGDESC1: also fail a pack that ships the gap line while the source holds a description of the character, or ships text that is not the start of one of the character's own source texts")
    ap.add_argument("--only")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--max-problems", type=int, default=0)
    args = ap.parse_args(argv)
    if args.make_charset:
        n, t = make_charset(args.make_charset, args.game_path, args.state)
        print(f"{n} characters from {t} tables -> {args.make_charset}")
        return 0
    if not (args.mods and args.prepared):
        ap.error("--mods and --prepared are required")
    if args.gate and not args.charset:
        print("gate cannot run the glyph check without --charset", file=sys.stderr)
        return 2
    charset = set(args.charset.read_text(encoding="utf-8")) if args.charset else None
    if args.wiki_en:
        if not args.fit:
            ap.error("--wiki-en needs --fit")
        W.use_texts(args.wiki_en)
    try:
        rep = audit(args.mods, args.prepared, charset, args.name_tag, args.only.split(",") if args.only else None, args.fit,
                    bool(args.wiki_en), args.desc_source, args.source_gate)
    except Exception as exc:                     # noqa: BLE001 (a gate that cannot look must not pass)
        print(f"cannot run: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    if args.json:
        args.json.write_text(json.dumps(rep, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{rep['pack_count']} packs, {rep['packs_with_problems']} with problems, {rep['problems']} problems "
          f"(glyph check {'on' if rep['glyph_check'] else 'OFF'}, name tag {rep['name_tag']!r})")
    for k, v in rep["slot_kinds"].items():
        print(f"  {k:10s} " + ", ".join(f"{a} {b}" for a, b in sorted(v.items())))
    for name, p in rep["packs"].items():
        for b in p["problems"][:3]:
            print(f"  FAIL {name}: {b}")
    if args.gate:
        ok = rep["problems"] <= args.max_problems
        print("GATE " + ("PASS" if ok else "FAIL"))
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
