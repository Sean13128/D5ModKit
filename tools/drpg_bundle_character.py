#!/usr/bin/env python3
"""TECDRPG1: a new recruitable character from ONE unit of the Disgaea RPG client's own asset bundles, with the unit's source clips.

For a kit user who has the Disgaea RPG client files (the `assetbundle` folder, UnityFS bundles, as shipped) and wants a unit that no
roster import covers (Dark Eclair is unit 216).  Nothing is typed in by hand: the four battle sheets, the face and the cut-in are read
from the bundles, the unit's walk / jump / cast / weapon-attack timeline is read from its prefab's AnimationClips, and the character is
made by `outfits.create_drpg_character(..., humanoid_timeline=True)` (the same route as the editor's New character page).

    PYTHONPATH=<folder holding UnityPy> python tools/drpg_bundle_character.py --assetbundle <.../files/assetbundle> --unit 216 \\
        --name "Dark Eclair" --game <clean Disgaea 5 folder> --mods-root <installed mods, read only> --out <empty folder>

Output: <out>/mods/<mod id>/ (a normal kit mod: copy it into the kit's mods folder to use it), <out>/receipt.json, and the timeline
file d5lib/data/humanoid_timeline_src/<unit>.json when the kit had none for this unit.  Needs UnityPy (pip install UnityPy).

Hand pieces: the atlas holds separate `*_hand` drawings (attack_sword_hand01, launch_hand02, ...).  No AnimationClip of the unit refers
to them (receipt "hand_pieces_in_source_clips"), so the source plays its attacks with the body drawing alone; what the kit does with a
hand piece is in receipt "hand_pieces_in_bank" (does the built bank draw those pixels) and is checked by tools/drpg_hand_gate.py.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(KIT / "tools"))

ROLES = ("front", "back", "wait_front", "wait_back")


def stage_root(assetbundle: Path, unit: int, out: Path) -> Path:
    """a small folder in the client's own layout holding links to this unit's bundles only (the kit's scanner reads it)"""
    root = out / "drpg-root"
    n = 0
    for role in ROLES:
        stem = "back" if role.endswith("back") else "front"
        src = assetbundle / "atlas" / "chara" / "battle" / role / f"{stem}{unit}"
        if not src.is_file():
            raise SystemExit(f"unit {unit} has no {role} battle sheet in {assetbundle} ({src} is missing)")
        dst = root / "atlas" / "chara" / "battle" / role / src.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            os.symlink(src, dst)
        n += 1
    for sub in ("face", "ci"):
        src = assetbundle / "images" / "chara" / sub / str(unit)
        if src.is_file():
            dst = root / "images" / "chara" / sub / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.exists():
                os.symlink(src, dst)
    return root


def ensure_timeline(assetbundle: Path, unit: int) -> str:
    from d5lib import drpgmap
    if drpgmap.load_timeline(unit) is not None:
        return "kit file"
    import drpg_humanoid_timeline as ht
    doc = ht.timeline(str(assetbundle), unit)
    path = Path(drpgmap.timeline_path(unit))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1) + "\n")
    return "written from the bundle"


def export_idle(assetbundle: Path, unit: int, root: Path) -> str:
    """TECDRPG3: the unit's source idle clock + wait pictures (rpgclips.export_unit, docs/RPG_IDLE_TIMING.md) into
    <root>/rpg-idle-sources/, where drpgmap.build finds it (rpgidle.source_for)"""
    from d5lib import rpgclips
    dest = root / "rpg-idle-sources"
    if (dest / "rpg-idle-timings.json").is_file():
        return "kept"
    dest.mkdir(parents=True, exist_ok=True)
    u, _audit = rpgclips.export_unit(unit, [assetbundle], dest)
    (dest / "rpg-idle-timings.json").write_text(json.dumps({"units": {str(unit): u}}, indent=1) + "\n")
    return "exported from the bundle"


def hand_pieces(assetbundle: Path, unit: int) -> dict:
    """the unit's detached `*_hand` atlas drawings, and whether any AnimationClip of its prefab draws one"""
    from d5lib import rpgclipmap
    out = {"atlas": {}, "in_source_clips": []}
    for role in ("front", "back"):
        env, files, h, by = rpgclipmap._atlas_objects(str(assetbundle / "atlas" / "chara" / "battle" / role / f"{role}{unit}"))
        out["atlas"][role] = sorted(n for d in by.values() for n, _ in d.values() if "_hand" in n)
    u = rpgclipmap.load_unit(unit, str(assetbundle))
    for name, c in sorted(u["clips"].items()):
        for tl in c["timelines"]:
            for _t, k in tl:
                if k and "_hand" in k[1] and (name, k[1]) not in out["in_source_clips"]:
                    out["in_source_clips"].append((name, k[1]))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--assetbundle", required=True, type=Path, help="the Disgaea RPG client's assetbundle folder")
    ap.add_argument("--unit", required=True, type=int, help="the unit (look) number, e.g. 216")
    ap.add_argument("--name", required=True)
    ap.add_argument("--title", default=None)
    ap.add_argument("--template", type=int, default=40, help="the D5 character whose animation set she moves like (needs a learned own-pose map)")
    ap.add_argument("--game", required=True, type=Path, help="a Disgaea 5 folder (read only)")
    ap.add_argument("--mods-root", type=Path, default=None, help="installed mods (read only), so ids and sprite numbers do not collide")
    ap.add_argument("--mod-id", default=None)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--no-timeline", action="store_true", help="build with D5's own attack timing (the control build)")
    ap.add_argument("--source-true", action="store_true",
                    help="TECDRPG3: also the jump on the source's arc (no D5 hop), stand / hurt placed per look, resampled cells "
                         "where the source draws a sprite at another size, and the idle on the source clock and ground point "
                         "(exports the unit's idle clock into <out>/drpg-root/rpg-idle-sources).  Changes the bank shape.")
    a = ap.parse_args(argv)

    import build_drpg_sample as bs
    out = a.out.resolve()
    if str(out).startswith("/Volumes/Data/Projects/D5"):
        raise SystemExit("refusing to write outside the scratch area")
    out.mkdir(parents=True, exist_ok=True)
    bs.SAMPLE_OUT = str(out)
    import tempfile
    tempfile.tempdir = str(out)
    from d5lib import drpg, drpgmap, gamefs, modsys, outfits, slots, sprites, database
    sprites.CACHE_DIR = str(out / "cache")
    tl_note = "not used (--no-timeline)" if a.no_timeline else ensure_timeline(a.assetbundle, a.unit)
    root = stage_root(a.assetbundle, a.unit, out)
    if a.source_true and not a.no_timeline:
        receipt_idle = export_idle(a.assetbundle, a.unit, root)
    else:
        receipt_idle = "not exported"
    drpg.ROOTS[:] = [str(root)]
    fs = gamefs.GameFS(str(a.game))
    receipt = dict(schema="drpg-bundle-character/1", unit=a.unit, name=a.name, template=a.template, timeline=tl_note,
                   hand_pieces_note="see hand_pieces_in_source_clips", source_true=bool(a.source_true and not a.no_timeline),
                   idle_source=receipt_idle)
    try:
        taken = bs.free_slots(a.mods_root) if a.mods_root else dict(slots=set(), sprites=set())
        vanilla_char = database.load_table("char.dat", fs.read(bs.DB0 + "char.dat"))
        sprite = bs.sprite_blocks(fs, 1)[0]
        row = bs.allocate_rows(fs, taken["slots"], 1)[0]
        mod_id = a.mod_id or "DRPG_Bundle_" + "".join(c for c in a.name if c.isalnum())
        folder = out / "mods" / mod_id
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
        mod = modsys.Mod(str(folder))
        mod.meta.update({"name": f"{a.name} (Disgaea RPG unit {a.unit})", "author": "built with D5 Mod Kit tools/drpg_bundle_character.py",
                         "version": "0.1.0-private", "category": "characters",
                         "description": f"{a.name}: Disgaea RPG unit {a.unit} read from the client's asset bundles, on D5 character {a.template}'s animation set."})
        mod.save_meta()
        slots.free_unique_ids = lambda *x, **k: [row]
        outfits._free_sprite = lambda *x, **k: sprite
        res = outfits.create_drpg_character(fs, mod, 40, a.template, a.unit, a.name, a.title, None, (), None,
                                            log=lambda s: receipt.setdefault("log", []).append(s),
                                            humanoid_timeline=not a.no_timeline, source_true=a.source_true)
        receipt.update(mod=mod_id, char_row=res["id"], sprite=res["sprite"], report={k: v for k, v in res["report"].items() if k in ("cells", "missing", "frames", "held", "source_timeline")})
        receipt["hand_pieces"] = hand_pieces(a.assetbundle, a.unit)
        receipt["hand_pieces_in_source_clips"] = receipt["hand_pieces"]["in_source_clips"]
    finally:
        fs.reset()
    (out / "receipt.json").write_text(json.dumps(receipt, indent=1, ensure_ascii=False, default=str) + "\n")
    print(json.dumps({k: receipt[k] for k in ("mod", "char_row", "sprite", "timeline", "hand_pieces_in_source_clips") if k in receipt}, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
