"""Disgaea RPG outfits for the game's unique characters (catalog: d5lib/data/drpg_outfit_catalog.json).

    python tools/drpg_outfits.py list                     the catalog and what is built
    python tools/drpg_outfits.py check                    every catalog unit has sprites in a known atlas layout
    python tools/drpg_outfits.py learn [CLASS ...]        own-pose maps from the twins (d5lib/data/drpg_ownmap_<cls>.json)
    python tools/drpg_outfits.py build [CLASS ...] [--only UNIT,UNIT] [--rebuild] [--voice own|base --drpg-source DIR]
                                                          make the outfits (one mod per character, Outfit_System needed);
                                                          --voice own (default, needs --drpg-source): each look speaks
                                                          with its own Disgaea RPG voice (tools/drpg_outfit_voice.py)
    python tools/drpg_outfits.py timeline --installed MODS --out DIR [CLASS ...] [--only UNIT,UNIT]
                                                          DRPGHUM2: the installed outfit packs with the source-clip humanoid
                                                          timeline (same art, new animation tables) staged in DIR/mods
    python tools/drpg_outfits.py events [CLASS ...]       the skills' event poses in each outfit's look (Killia,
                                                          Seraphina: d5lib.eventpose)

An outfit is a copy of the character (same stats, skills, name) with its own sprite: the character's complete
animation set (shared motions + its own idle and skill poses) drawn with the DRPG unit's drawings (d5lib.drpgmap,
specials=True), colour presets per part derived from the character's own presets, face (mirrored DRPG icon), list
icon, cut-in portrait and the small standing picture.  See docs/OUTFITS.md "DRPG outfits for every character".
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor

KIT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, KIT)
from d5lib import paths  # noqa: E402
from d5lib import drpg, drpgmap, modsys, outfits      # noqa: E402
from d5lib.gamefs import GameFS                       # noqa: E402

CATALOG = os.path.join(KIT, "d5lib", "data", "drpg_outfit_catalog.json")
LEARN_REPORT = os.path.join(KIT, "d5lib", "data", "drpg_outfit_twins.json")   # learned characters
GOOD_TWIN = 0.6          # share of the shared motion cells the twin must have exactly


def catalog():
    with open(CATALOG, encoding="utf-8") as f:
        return json.load(f)["characters"]


def game_fs():
    g = paths.require_game_dir()
    return GameFS(g, backup_resolver=modsys.Installer(g, KIT, log=lambda *a: None).backup_resolver)


def _learn(args):
    cls, twin = args
    t = time.time()
    lines = []
    _, rep = drpgmap.learn_unique(game_fs(), cls, twin, log=lines.append)
    rep["seconds"] = round(time.time() - t)
    rep["lines"] = lines
    return cls, twin, rep


def cmd_learn(chars, workers):
    todo = [(c["class"], c["twin"]) for c in chars if "twin" in c and c.get("kind") not in ("monster", "new_character")]
    reps = json.load(open(LEARN_REPORT)) if os.path.exists(LEARN_REPORT) else {}
    with ProcessPoolExecutor(workers) as ex:
        for cls, twin, rep in ex.map(_learn, todo):
            ok = rep["shared_exact"] >= GOOD_TWIN * rep["shared"]
            rep["twin_ok"] = ok
            reps[str(cls)] = dict(rep, twin=twin)
            print(f"{cls} <- DRPG {twin}: shared {rep['shared_exact']}/{rep['shared']} exact, agreement "
                  f"{rep['agreement']}, own {rep['own_exact']}/{rep['own']} exact + {rep['poses']} whole poses, "
                  f"{rep.get('effects', 0)} effect drawings kept "
                  f"({rep['seconds']}s){'' if ok else '  <-- NOT A TWIN'}", flush=True)
            with open(LEARN_REPORT, "w") as f:
                json.dump(reps, f, indent=1)


def base_units(c):
    """The catalog row's own DRPG units: a character's twin, or a new character's own `unit`.

    `twin` only exists for rows that attach outfits to a D5 character; a `new_character` row (Future
    Usalia, Liezerota) has no D5 twin and carries its own RPG unit number in `unit` instead, so reading
    `c['twin']` unconditionally raised KeyError and `check` could not iterate its own catalog
    (QUICKFIX1, 2026-11-03)."""
    ids = []
    if c.get("twin") is not None:
        ids.append(c["twin"])
    if c.get("unit") is not None:
        ids.append(c["unit"])
    return ids


def catalog_units(c):
    """every DRPG unit a catalog row draws from: its base unit(s) plus its outfits."""
    return base_units(c) + [u for u, n in c.get("outfits") or []]


def cmd_check(chars):
    bad = 0
    units = missing = 0
    print(f"art roots: {', '.join(drpg.ROOTS)}")
    for c in chars:
        own = catalog_units(c)
        if not own:
            print(f"{c['name']}: no twin/unit and no outfits in the catalog row")
            bad += 1
            continue
        for uid in own:
            units += 1
            try:
                sheets = drpg.unit_sheets(uid)
            except FileNotFoundError:
                print(f"{c['name']}: DRPG {uid} has no sprites")
                bad += 1
                missing += 1
                continue
            except Exception as exc:                    # noqa: BLE001 - one bad unit must not stop the catalog
                print(f"{c['name']}: DRPG {uid} could not be read ({type(exc).__name__}: {exc})")
                bad += 1
                continue
            try:
                lay = []
                for key in ("front", "back", "wait_front", "wait_back"):
                    lay_name, _, _ = drpg.fit_layout(drpg.atlas_pieces(sheets[key]), key)
                    lay.append(lay_name or "?")
                ex = drpg.unit_extras(uid)
                miss = [k for k in ("icon", "cutin") if k not in ex]
            except Exception as exc:                    # noqa: BLE001 - incomplete sheet set, reported
                print(f"{c['name']:12s} {uid:5d} incomplete sheets ({type(exc).__name__}: "
                      f"{os.path.basename(str(exc))})")
                bad += 1
                missing += 1
                continue
            if "?" in lay[:2] or miss:
                bad += 1
            print(f"{c['name']:12s} {uid:5d} layouts {'/'.join(lay)}" + (f"  missing {miss}" if miss else ""))
    print(f"{len(chars)} catalog row(s), {units} unit(s): {missing} with no sprite in the art roots, "
          f"{bad} problem(s) in total")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "check", "learn", "build", "events", "timeline"])
    ap.add_argument("classes", nargs="*", type=int)
    ap.add_argument("--only")
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--voice", choices=["own", "base"], default="own",
                    help="own (OUTFITVOICE1, default): every look with its own Disgaea RPG battle bank speaks with it; "
                         "base: every outfit follows its character's voice (the packs before 2026-12-10)")
    ap.add_argument("--drpg-source", help="Disgaea RPG source folder for --voice own (prepared, or the extracted/ "
                                          "copy with its MANIFEST.json); without it the voices are left as they are")
    ap.add_argument("--drpg-humanoid-timeline", action="store_true",
                    help="build: play the DRPG source clips' own drawings and ticks (drpgmap.apply_timeline, DRPGHUM1)")
    ap.add_argument("--game-dir", help="the Disgaea 5 folder when the kit has no settings.json (a checkout)")
    ap.add_argument("--installed", help="timeline: the installed kit's mods folder (read only)")
    ap.add_argument("--out", help="timeline: the stage folder (DIR/mods/<pack>, DIR/report.json)")
    ap.add_argument("--source-true", action="store_true",
                    help="timeline (TECDRPG5): build each look with drpgmap's option source_true on its own DRPG art (jump arc, "
                         "per-look stand / hurt / idle placement, per-tick movement, resampled cells); the bank's cells and sprite "
                         "pages change (reported per look as shape before / after), the installed art is not kept.  The look's "
                         "idle clock is read from an rpg-idle-sources folder under an --art-root (tools/drpg_idle_export.py)")
    ap.add_argument("--source-grips", action="store_true",
                    help="timeline --source-true (DRPGGRIP1): the weapon attacks' weapon on the source holder "
                         "(d5lib/data/humanoid_grips_src/<look>.json, drpggrips.apply); default off")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--art-root", action="append",
                    help="read the DRPG sprites from this folder instead of the kit's DRPG Assets* folders "
                         "(repeatable; the checkout has none, the derived art lives in Assets/)")
    a = ap.parse_args()
    if a.game_dir:
        paths.require_game_dir = lambda: a.game_dir
    if a.art_root:
        drpg.ROOTS[:] = list(a.art_root)
    chars = [c for c in catalog() if not a.classes or c["class"] in a.classes]
    if a.cmd == "check":
        cmd_check(chars)
    elif a.cmd == "learn":
        cmd_learn(chars, a.workers)
    elif a.cmd == "list":
        for c in chars:
            base = ",".join(str(u) for u in base_units(c)) or "-"
            print(f"{c['class']:4d} {c['name']:12s} twin {base:>4s}  {len(c.get('outfits') or [])} outfits -> {c['mod']}")
        print(sum(len(c.get("outfits") or []) for c in chars), "outfits")
    elif a.cmd == "build":
        failed = []
        done = cmd_build(chars, {int(x) for x in a.only.split(",")} if a.only else None, a.rebuild,
                         timeline=a.drpg_humanoid_timeline, failed=failed)
        if done and a.drpg_source:
            cmd_voices(chars, {m for m, _s, _n in done}, a.voice, a.drpg_source)
        elif done:
            print("voices: no --drpg-source given, the outfits' voices are left as they are")
        if failed:
            raise SystemExit("FAILED, not built:\n  " + "\n  ".join(failed))
    elif a.cmd == "timeline":
        cmd_timeline(chars, {int(x) for x in a.only.split(",")} if a.only else None, a.installed, a.out,
                     source_true=a.source_true, source_grips=a.source_grips)
    elif a.cmd == "events":
        cmd_events(chars)


def cmd_voices(chars, mods, mode, drpg_source):
    """OUTFITVOICE1: the built packs' looks get their own voices (mode own) or follow their character (base)"""
    sys.path.insert(0, os.path.join(KIT, "tools"))
    import drpg_outfit_voice as ov
    from d5lib import drpgvoice
    source, manifest = ov.open_source(drpg_source)
    mm = modsys.ModManager(KIT)
    for c in chars:
        mod = mm.get(c["mod"]) if c["mod"] in mods else None
        if mod is None:
            continue
        twin = c.get("twin")
        lease = None
        if mode == "own":
            plan = drpgvoice.plan_outfit_voices(mod.folder, source, twin, manifest)
            lease = drpgvoice.allocate_outfit_leases({(f, c["mod"]) for f in plan["groups"]})
        r = drpgvoice.apply_outfit_voices(mod.folder, source, twin, mode, lease=lease, manifest=manifest,
                                          names=ov.names_of(Path(mod.folder), c))
        ok, problems, _ = drpgvoice.voice_gate(mod.folder)
        print(f"{c['name']}: {sum(1 for e in r['looks'] if e['voice_id'])} look(s) own voice, "
              f"voice gate {'PASS' if ok else 'FAIL ' + '; '.join(problems[:3])}", flush=True)


def cmd_timeline(chars, only, installed, out, source_true=False, source_grips=False):
    """DRPGHUM2: stage the installed DRPG_Outfits_* packs with the humanoid timeline.  The build without a timeline must
    reproduce each installed bank's animation tables (d5lib.outfit_timeline); the art stays the installed one.  Writes
    anm<N>, anm<N+1> and patches/outfits/source_<N>.anm of every unit that has a timeline file.
    source_true (TECDRPG5): outfit_timeline.source_true_bank instead (own art, new bank shape); also writes parts_<N>.json and
    the stand icons anm<N+2> / anm<slot+2> where the installed pack has them."""
    import shutil
    from d5lib import anm, database, ownanim, outfit_timeline
    if not installed or not out:
        raise SystemExit("timeline needs --installed MODS and --out DIR")
    fs = game_fs()
    van = database.load_table("char.dat", fs.read(outfits_char()))
    rows = {r["id"]: r for r in van.rows}
    report, failed = [], []
    for c in chars:
        if not c["mod"].startswith("DRPG_Outfits_"):
            continue
        src = os.path.join(installed, c["mod"])
        up = os.path.join(src, "patches", "outfits", "drpg_units.json")
        if not os.path.exists(up):
            continue
        units = {int(u): int(s) for u, s in json.load(open(up)).items()}
        with open(os.path.join(src, "patches", "db", "char.dat.json"), encoding="utf-8") as f:
            added = {r["id"]: r for r in json.load(f)["added"]}
        dst = os.path.join(out, "mods", c["mod"])
        ref = int(c.get("template") or rows[c["class"]]["sprite_id"])
        for uid, slot in sorted(units.items()):
            if only is not None and uid not in only:
                continue
            row = {"mod": c["mod"], "unit": uid, "slot": slot}
            N = int(added[slot]["sprite_id"])
            row["sprite"] = N
            from d5lib import drpgmap
            if drpgmap.load_timeline(uid) is None:
                row["result"] = "no-timeline-file"
                report.append(row)
                continue
            vp = f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs"
            cur = anm.parse(open(os.path.join(src, "files", vp), "rb").read())
            t = time.time()
            if source_true:
                try:
                    written, rep = _source_true_files(fs, src, uid, ref, N, slot, cur, source_grips)
                except Exception as e:
                    row["result"] = f"skipped: {type(e).__name__}: {e}"
                    report.append(row)
                    failed.append(f"{c['name']} DRPG {uid} (anm{N}): {type(e).__name__}: {e}")
                    print(f"{c['name']} DRPG {uid}: {row['result']}", flush=True)
                    continue
                if not os.path.isdir(dst):
                    shutil.copytree(src, dst)
                for rel, data in written.items():
                    path = os.path.join(dst, rel if rel.startswith("patches") else os.path.join("files", rel))
                    with open(path, "wb") as f:
                        f.write(data)
                row.update(result="built", tier="source_true", files=sorted(written), shape=rep["shape"],
                           timeline_motions=len(rep.get("source_timeline") or {}), seconds=round(time.time() - t),
                           idle_source=bool(rep.get("source_idle_timing")))
                row.update({k: rep[k] for k in ("skin_details", "light_details", "drop_faint", "hand_from_body") if k in rep})
                report.append(row)
                print(f"{c['name']} DRPG {uid} (slot {slot}, anm{N}): source_true on {row['timeline_motions']} motions, cells "
                      f"{rep['shape']['before']['cells']} -> {rep['shape']['after']['cells']}, textures "
                      f"{len(rep['shape']['before']['textures'])} -> {len(rep['shape']['after']['textures'])} "
                      f"({row['seconds']}s)", flush=True)
                continue
            try:
                bank, rep = outfit_timeline.timeline_bank(fs, uid, ref, N, cur)
            except Exception as e:
                row["result"] = f"skipped: {type(e).__name__}: {e}"
                report.append(row)
                print(f"{c['name']} DRPG {uid}: {row['result']}", flush=True)
                continue
            if not os.path.isdir(dst):
                shutil.copytree(src, dst)
            written = {vp: bank.to_bytes()}
            vp1 = f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs"
            cur1 = anm.parse(open(os.path.join(src, "files", vp1), "rb").read())
            if outfit_timeline.tables_equal(cur1, cur) or outfit_timeline.tables_near(cur1, cur):
                b1 = outfit_timeline.with_installed_art(ownanim.with_id(bank, N + 1), cur1)
                written[vp1] = b1.to_bytes()
            else:
                row["companion"] = "anm N+1 differs from anm N in its tables: left as installed"
            sp = os.path.join(src, "patches", "outfits", f"source_{N}.anm")
            if os.path.exists(sp):
                curs = anm.parse(open(sp, "rb").read())
                if outfit_timeline.tables_equal(curs, cur) or outfit_timeline.tables_near(curs, cur):
                    written["patches/outfits/" + f"source_{N}.anm"] = outfit_timeline.with_installed_art(bank, curs).to_bytes()
                else:
                    row["source"] = "source_N.anm differs from anm N in its tables: left as installed"
            for rel, data in written.items():
                path = os.path.join(dst, rel if rel.startswith("patches") else os.path.join("files", rel))
                with open(path, "wb") as f:
                    f.write(data)
            row["result"] = "built"
            row["tier"] = rep.get("tier")
            if rep.get("grafted_from_installed"):
                row["grafted_animations"] = rep["grafted_from_installed"]     # TECDRPG1: kept as installed
            row["files"] = sorted(written)
            row["timeline_motions"] = len(rep.get("source_timeline") or {})
            row["seconds"] = round(time.time() - t)
            report.append(row)
            print(f"{c['name']} DRPG {uid} (slot {slot}, anm{N}): timeline on {row['timeline_motions']} motions "
                  f"({row['seconds']}s)", flush=True)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "stage-report.json"), "w") as f:
        json.dump(report, f, indent=1)
    n = sum(1 for r in report if r["result"] == "built")
    print(f"{n} unit(s) staged, {sum(1 for r in report if r['result'].startswith('skipped'))} skipped, "
          f"{sum(1 for r in report if r['result'] == 'no-timeline-file')} without a timeline file")
    if failed:                                   # TECDRPG7: a look that failed fails the command
        raise SystemExit("FAILED, not staged:\n  " + "\n  ".join(failed))


def _source_true_files(fs, src, uid, ref, N, slot, cur, source_grips=False):
    """TECDRPG5: {pack-relative path: bytes} of one look built with source_true, as cmd_build writes a look (save_source, colour
    repartition, N+1 copy, stand icons), and the report with the bank shape before (installed anm N) and after"""
    import pickle
    from d5lib import anm, colorvariants, ownanim, outfit_timeline, sprites
    full, rep = outfit_timeline.source_true_bank(fs, uid, ref, N, **({"source_grips": True} if source_grips else {}))
    written = {f"patches/outfits/source_{N}.anm": full.to_bytes()}
    base = anm.parse(fs.read(sprites.sprite_vpath(fs, ref, "EN")))
    split = pickle.loads(pickle.dumps(full))
    # TECDRPG6: a look whose timeline file says "refine_split" keeps more of its shades in the colour split (Rozalin 212)
    from d5lib import drpgmap
    tl = drpgmap.load_timeline(uid) or {}
    opts = {"refine": True} if tl.get("refine_split") else {}
    parts = colorvariants.repartition(split, base, fs=fs, **opts)
    if tl.get("skin_details"):           # TECDRPG8: a patch of skin filed as a detail follows the skin (Summoner Adell's ear)
        rep["skin_details"] = colorvariants.skin_details(split, base, parts, fs=fs)
    if tl.get("light_details"):          # TECDRPG8: near-white details the split drew dark (Calamity Adell's teeth)
        rep["light_details"] = colorvariants.light_details(split, full, parts)
    # TECDRPG8, after the split so that nothing else of the look changes
    if tl.get("drop_faint"):
        rep["drop_faint"] = outfit_timeline.drop_faint(full, split, int(tl["drop_faint"]))
    if tl.get("hand_from_body"):
        rep["hand_from_body"] = outfit_timeline.hand_from_body(split, tl["hand_from_body"], tl.get("hand_outline"))
        outfit_timeline.hand_from_body(full, tl["hand_from_body"], tl.get("hand_outline"))
    written[f"patches/outfits/source_{N}.anm"] = full.to_bytes()
    if os.path.exists(os.path.join(src, "patches", "outfits", f"parts_{N}.json")):
        written[f"patches/outfits/parts_{N}.json"] = json.dumps(parts).encode()
    written[f"Anime/ANM_HI_JP.dat/anm{N:05d}.lzs"] = split.to_bytes()
    if os.path.exists(os.path.join(src, "files", "Anime", "ANM_HI_JP.dat", f"anm{N + 1:05d}.lzs")):
        written[f"Anime/ANM_HI_JP.dat/anm{N + 1:05d}.lzs"] = ownanim.with_id(split, N + 1).to_bytes()
    icon = outfits._resident_icon(fs, ref + 2)
    if icon is not None:
        motion = sprites.motion_block(fs, 1)
        icon = outfits.repaint_stand_icon(pickle.loads(pickle.dumps(icon)), base, motion, split)
        for new_id in (N + 2, int(slot) + 2):
            rel = f"Anime/ANM_HI_JP.dat/anm{new_id:05d}.lzs"
            if os.path.exists(os.path.join(src, "files", rel)):
                f = pickle.loads(pickle.dumps(icon))
                f.blocks[0].id = new_id
                written[rel] = f.to_bytes()
    rep["shape"] = dict(before=outfit_timeline.bank_shape(cur), after=outfit_timeline.bank_shape(split))
    return written, rep


def outfits_char():
    return outfits.CHAR


def cmd_events(chars):
    """every built outfit of a character whose skills spawn an event pose gets that sheet in its look"""
    from d5lib import eventpose
    fs = game_fs()
    mm = modsys.ModManager(KIT)
    for c in chars:
        if c["class"] not in eventpose.EVENT_SHEETS or c.get("kind") == "new_character":
            continue
        mod = mm.get(c["mod"])
        if mod is None:
            continue
        for uid, slot in sorted(built_units(mod).items()):
            t = time.time()
            n = eventpose.create_for_outfit(fs, mod, slot, uid, c["class"], c["twin"], log=print)
            print(f"{c['name']} DRPG {uid} (slot {slot}) -> anm {n} in {time.time() - t:.0f}s", flush=True)


def built_units(mod):
    """{DRPG unit: outfit slot} recorded in the mod (patches/outfits/drpg_units.json)"""
    d = mod.load_patch("outfits", "drpg_units.json") or {}
    return {int(u): int(s) for u, s in d.items()}


def _record(mod, units):
    mod.save_patch("outfits", "drpg_units.json", {str(u): s for u, s in sorted(units.items())} or None)


def description(c):
    looks = ", ".join(n for u, n in c["outfits"])
    if c.get("kind") == "new_character":
        q = (c.get("quest") or {}).get("title")
        return (f"Adds {c['name']} as a new playable character drawn from Disgaea RPG"
                + (f" (recruit quest '{q}')" if q else "") + f", with the outfits {looks}.")
    return f"{c['name']} gets outfits from Disgaea RPG: {looks}."


def get_mod(mm, c):
    mod = mm.get(c["mod"])
    if mod is None:
        mod = mm.create(c["mod"].replace("_", " "), "D5 Mod Kit", description(c))
        mod.meta["requires"] = [outfits.SYSTEM_MOD_ID]
        mod.meta["version"] = "1.0"
        mod.save_meta()
        if mod.id != c["mod"]:
            raise RuntimeError(f"mod folder came out as {mod.id}, expected {c['mod']}")
    return mod


def cmd_build(chars, only, rebuild, timeline=False, failed=None):
    """-> [(mod, slot, sprite)] built; failed: a list that gets one line per look that could not be built"""
    failed = [] if failed is None else failed
    fs = game_fs()
    mm = modsys.ModManager(KIT)
    learned = json.load(open(LEARN_REPORT)) if os.path.exists(LEARN_REPORT) else {}
    done = []
    for c in chars:
        lr = learned.get(str(c["class"]))
        hybrid = None
        base_id, template = c["class"], None
        if c.get("kind") == "new_character":   # a new humanoid character: created once, outfits attach to it
            mod = get_mod(mm, c)
            rec = mod.load_patch("outfits", "drpg_character.json")
            if not rec:
                r = outfits.create_drpg_character(fs, mod, c["class"], c["template"], c["unit"], c["name"],
                                                  c.get("title"), c.get("skills"), c.get("desc", ()), c.get("quest"),
                                                  log=lambda *a: None, stats_from=c.get("stats_from"))
                rec = {"id": r["id"], "unit": c["unit"], "sprite": r["sprite"], "quest": r["quest"]}
                mod.save_patch("outfits", "drpg_character.json", rec)
                print(f"{c['name']}: new character {r['id']} (DRPG {c['unit']}, anm{r['sprite']:05d}), "
                      f"recruit quest {r['quest']}", flush=True)
            base_id, template = rec["id"], c["template"]
        elif c.get("kind") == "monster":          # drawn through a humanoid template (d5lib.hybridanim)
            from d5lib import hybridanim
            hybrid = dict(template=c["human_template"], sources=getattr(hybridanim, c["sources"]),
                          keep=getattr(hybridanim, c["keep"]))
        elif not lr or not os.path.exists(drpgmap.own_map_path(c["class"])):
            print(f"{c['name']}: own poses not learned yet (learn {c['class']}) - skipped")
            continue
        elif not lr.get("twin_ok"):
            print(f"{c['name']}: DRPG {c['twin']} is not an exact twin ({lr['shared_exact']}/{lr['shared']}) - skipped")
            continue
        todo = [(u, n, hybrid) for u, n in c["outfits"] if only is None or u in only]
        for u, n, pf in ([] if c.get("kind") == "new_character" else c.get("monster_outfits", [])):           # monster-type variants: the monster pipeline
            if only is None or u in only:
                from d5lib import monstermap
                todo.append((u, n, dict(pairs=monstermap.load_pairs(
                    os.path.join(KIT, "d5lib", "data", "monster_pairs", pf)))))
        if not todo:
            continue
        mod = get_mod(mm, c)
        units = built_units(mod)
        for uid, name, hybrid in todo:
            if uid in units:
                if not rebuild:
                    print(f"{c['name']} / {name}: already built (slot {units[uid]})")
                    continue
                outfits.remove_outfit(fs, mod, units.pop(uid))
                _record(mod, units)
            t = time.time()
            try:
                r = outfits.create_drpg_outfit(fs, mod, base_id, uid, name, log=lambda *a: None, hybrid=hybrid,
                                               template=template, humanoid_timeline=timeline)
            except Exception as e:
                failed.append(f"{c['name']} / {name} (DRPG {uid}): {type(e).__name__}: {e}")
                print(f"{c['name']} / {name} (DRPG {uid}): FAILED {type(e).__name__}: {e}", flush=True)
                continue
            units[uid] = r["slot"]
            _record(mod, units)
            rep = r["report"]
            print(f"{c['name']} / {name} (DRPG {uid}): slot {r['slot']}, anm{r['sprite']:05d}, "
                  f"{rep.get('cells', '?')} cells, {len(rep.get('missing', ()))} without a drawing ({time.time() - t:.0f}s)"
                  + (" [monster-type: hybrid]" if hybrid else ""), flush=True)
            done.append((c["mod"], r["slot"], r["sprite"]))
    print(f"{len(done)} outfit(s) built")
    return done


if __name__ == "__main__":
    main()
