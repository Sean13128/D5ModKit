#!/usr/bin/env python3
"""DRPGTEXT1: re-stage staged Disgaea RPG packs with one text per language slot, without rebuilding the art.

Copies a staged ``mods`` folder (APFS clone where possible) and runs, on every pack, the very function the importer calls with
``--drpg-source-text`` (``d5lib.importers._drpg_langtext.apply``): char.dat names and titles, the charhelp description lines and the
labels in mod.json.  Only those three files of a pack can change; the importer's rebuilt output for those files is compared in
``tests/test_drpgtext1.py`` and in the lane report.  (Precedent: DRPGTITLE2 re-titled 146 staged packs the same way.)

  python tools/drpg_text_stage.py --src <staged mods> --out <new mods> --prepared <prepared folder> [--name-tag DRPG]
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from d5lib.importers import _drpg_langtext as L  # noqa: E402
from d5lib.importers import _drpg_wikien as W  # noqa: E402

ORDER = ("source_voices", "source_specials", "no_icon_pin", "drpg_stats", "drpg_fields", "drpg_text", "drpg_text_fit", "drpg_wiki_en", "drpg_desc_source", "drpg_name_tag",
         "drpg_idle", "drpg_idle_shape", "drpg_monster_roles", "drpg_humanoid_timeline")


def record_options(mod_dir, tag, fit=False, wiki=False, desc_source=L.DESC_INTRO):
    """importer_options as importcore.record_importer_options writes them for a build with the text option on"""
    path = Path(mod_dir) / "mod.json"
    text = path.read_text(encoding="utf-8")
    doc = json.loads(text)
    si = doc["source_import"]
    old = si.get("importer_options", {})
    old.update(drpg_text=L.SOURCE, drpg_name_tag=tag)
    if fit:
        old[L.FIT_OPTION] = L.FIT_WIDTH
    if wiki:
        old[W.OPTION] = W.ON
    if desc_source != L.DESC_INTRO:
        old[L.DESC_OPTION] = desc_source
    si.pop("importer_options", None)       # the importer records it after everything else, so it is the last key of source_import
    si["importer_options"] = {**{k: old[k] for k in ORDER if k in old}, "entry": old["entry"]}
    indent = 1
    if fit:      # DRPGTEXTFIT1: keep the file's own layout (the old path always wrote indent 1)
        indent = next((i for i in (1, 2) if json.dumps(json.loads(text), indent=i, ensure_ascii=False).rstrip("\n") == text.rstrip("\n")), 1)
    path.write_text(json.dumps(doc, indent=indent, ensure_ascii=False) + ("\n" if text.endswith("\n") else ""), encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--prepared", type=Path, required=True)
    ap.add_argument("--name-tag", default=L.DEFAULT_TAG)
    ap.add_argument("--fit", action="store_true", help="DRPGTEXTFIT1: fit the description lines by drawn width (option drpg_text_fit=width)")
    ap.add_argument("--wiki-en", type=Path, metavar="TEXTS", help="DRPGWIKIEN1: community English titles and descriptions from the Disgaea RPG Wiki; TEXTS = the local description file (needs --fit)")
    ap.add_argument("--desc-source", choices=L.DESC_MODES, default=L.DESC_INTRO, help="DRPGDESC1: the source text of the description slot (importer option drpg_desc_source)")
    args = ap.parse_args(argv)
    if args.wiki_en:
        if not args.fit:
            ap.error("--wiki-en needs --fit")
        W.use_texts(args.wiki_en)
    if args.out.exists():
        sys.exit(f"{args.out} exists; refusing to overwrite")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if subprocess.run(["cp", "-cR", str(args.src), str(args.out)], capture_output=True).returncode:
        shutil.copytree(args.src, args.out)
    master, intro, titles = L.load_inputs(args.prepared)
    options = {L.TAG_OPTION: args.name_tag}
    if args.fit:
        options[L.FIT_OPTION] = L.FIT_WIDTH
    if args.wiki_en:
        options[W.OPTION] = W.ON
    options[L.DESC_OPTION] = args.desc_source
    kinds = {}
    for pack in sorted(args.out.iterdir()):
        if not (pack / "mod.json").is_file():
            continue
        base = L.base_id_of(pack)
        # a cloned file shares its blocks with the source; writing replaces it, never edits the source in place
        for rel in ("mod.json", "patches/db/char.dat.json", "patches/db/charhelp.dat.json"):
            f = pack / rel
            data = f.read_bytes()
            f.unlink()
            f.write_bytes(data)
        plan = L.apply(pack, base, master, intro, options, titles)
        record_options(pack, args.name_tag, args.fit, bool(args.wiki_en), args.desc_source)
        bad = L.check(pack, base, master, intro, options, titles, widths=args.fit)
        if bad:
            sys.exit(f"{pack.name}: {bad[:3]}")
        kinds[pack.name] = {f"{t}_{l}": k for (t, l), k in L.slot_kinds(plan).items()}
    print(json.dumps({"packs": len(kinds)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
