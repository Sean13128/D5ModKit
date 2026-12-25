#!/usr/bin/env python3
"""D7BACK1: stage the packs with a Disgaea 7 kit (d5lib/importers/d7-kits.json) without rebuilding art.

    python tools/stage_d7kits.py SOURCE_MODS OUT_DIR --game GAME_DIR [--choreo]

For every pack the table names: clone the source folder (APFS clone, no data copied), run d7kits.apply on the
clone (the function both importers call after their own passes), check d7kits.gate, and compare the clone with
the source file by file.  Only the table files the kit owns may differ, and in char.dat only the base row's
evility, learn-list and Overload fields.  Save safety: no installed learnable evility row may change its Skill.dat
position (d5lib.learned.moved over vanilla + every source pack, before and after).  --choreo also runs the
choreography simulator on every new or renamed special and on the Overload.  SOURCE_MODS is only read.
GAME_DIR is a clean game folder (donor rows and scripts).  Writes OUT_DIR/STAGE-RECEIPT.json.
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT))
sys.dont_write_bytecode = True
ALLOWED = ("patches/db/char.dat.json", "patches/db/Skill.dat.json", "patches/db/magic.dat.json",
           "patches/db/OverlordSkill.dat.json", "patches/evilities/evilities.json", "patches/evilities/aliases.json",
           "patches/skills/skills.json", "patches/outfits/outfits.json", "patches/overloads/overloads.json",
           "mod.json")
BASE_KEYS = ({"evility1", "evility2", "evility3", "evility4", "evility_count", "learn_count", "overload_id"}
             | {f"learn{k}_{x}" for k in range(1, 17) for x in ("skill", "level")})


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def skill_rows(fs, folders):
    from d5lib import database, dbpatch
    t = database.load_table("Skill.dat", fs.read(f"{dbpatch.DB_ARCHIVE}/Skill.dat"))
    rows = {int(r["id"]): int(r["kind"]) for r in t.rows}
    for d in folders:
        p = d / "patches/db/Skill.dat.json"
        if p.exists():
            rows.update({int(r["id"]): int(r.get("kind", 0)) for r in json.loads(p.read_text()).get("added") or []})
    return [dict(id=i, kind=k) for i, k in rows.items()]


def choreo_check(fs, pack, ids):
    """{skill id: {root, events, target motions}} with the pack's own events visible"""
    from d5lib import choreo, skills
    from d5lib.modsys import Mod
    sc = skills.with_mods(fs, [Mod(str(pack))])
    sk = json.loads((pack / "patches/skills/skills.json").read_text())["skills"]
    out = {}
    for i in ids:
        root = (sk.get(str(i)) or {}).get("choreography") or sc.root_of(i)
        if not root:
            out[i] = dict(root=None, ok=False)
            continue
        sim = choreo.simulate(sc.ev, int(root), choreo.Context())
        cm = [m[2] for m in sim.motions(choreo.CASTER)]
        tm = [m[2] for m in sim.motions(choreo.TARGET)]
        out[i] = dict(root=int(root), events=len(sc.tree(int(root))), frames=sim.length,
                      caster_motions=cm[:12], target_motions=tm[:12], ok=bool(sim.length) and bool(cm or tm))
    return out


def main(argv):
    from d5lib import gamefs, learned
    from d5lib.importers import d7kits
    want_choreo = "--choreo" in argv
    argv = [a for a in argv if a != "--choreo"]
    i = argv.index("--game")
    game = argv[i + 1]
    argv = argv[:i] + argv[i + 2:]
    src, out = Path(argv[0]).resolve(), Path(argv[1])
    fs = gamefs.GameFS(game)
    mods = out / "mods"
    mods.mkdir(parents=True, exist_ok=True)
    from d5lib import skills
    scripts = skills.vanilla_scripts(fs)
    tbl = d7kits.table()
    receipt = dict(lane="D7BACK1", source=str(src), table=str(d7kits.TABLE_PATH.relative_to(KIT)),
                   stopped=tbl.get("stopped", {}), packs=[])
    staged = []
    for name in sorted(tbl["kits"]):
        d = src / name
        if not d.is_dir():
            raise SystemExit(f"{name}: not in {src}")
        dest = mods / name
        if dest.exists():
            raise SystemExit(f"{dest} exists; stage into an empty folder")
        subprocess.run(["cp", "-cR", str(d), str(dest)], check=True)
        done = d7kits.apply(dest, fs, scripts)
        again = {str(p.relative_to(dest)): sha(p) for p in dest.rglob("*") if p.is_file()}
        d7kits.apply(dest, fs, scripts)
        idem = again == {str(p.relative_to(dest)): sha(p) for p in dest.rglob("*") if p.is_file()}
        ok, why = d7kits.gate(dest, fs)
        if not ok:
            raise SystemExit(f"{name}: gate failed: {why}")
        a = {str(p.relative_to(d)): p for p in d.rglob("*") if p.is_file()}
        b = {str(p.relative_to(dest)): p for p in dest.rglob("*") if p.is_file()}
        differ = sorted(k for k in a.keys() | b.keys() if k not in a or k not in b or sha(a[k]) != sha(b[k]))
        bad = [k for k in differ if k not in ALLOWED]
        if bad:
            raise SystemExit(f"{name}: files outside the table set differ: {bad}")
        old = {r["id"]: r for r in json.loads(a["patches/db/char.dat.json"].read_text())["added"]}
        new = {r["id"]: r for r in json.loads(b["patches/db/char.dat.json"].read_text())["added"]}
        cid = tbl["kits"][name]["class_id"]
        if old.keys() != new.keys():
            raise SystemExit(f"{name}: char.dat rows added or removed")
        other = {k for i in old if i != cid for k in old[i].keys() | new[i].keys() if old[i].get(k) != new[i].get(k)}
        keys = {k for k in old[cid].keys() | new[cid].keys() if old[cid].get(k) != new[cid].get(k)}
        if other or keys - BASE_KEYS:
            raise SystemExit(f"{name}: char.dat fields outside the base kit changed: {sorted(other | (keys - BASE_KEYS))}")
        kit = tbl["kits"][name]
        ch = None
        if want_choreo:
            ids = [s["id"] for s in kit["specials"] if s["relation"] in ("new", "renamed")]
            ids += [d7kits.OVL_KEY + kit["overload"]["id"]] if kit.get("overload") else []
            ch = choreo_check(fs, dest, ids)
            if not all(v["ok"] for v in ch.values()):
                raise SystemExit(f"{name}: choreography missing: {ch}")
        art = sorted(k for k in a if k.startswith("files/"))
        receipt["packs"].append(dict(folder=name, summary=done, gate=why, idempotent=idem, differ=differ,
                                     char_fields_changed=sorted(keys), files=len(a),
                                     art_identical=all(k not in differ for k in art), choreography=ch))
        staged.append(dest)
    # save safety: no installed learnable row moves (innate rows may sit anywhere, d5lib/learned.py)
    others = [p for p in src.iterdir() if p.is_dir() and p.name not in tbl["kits"]]
    before = skill_rows(fs, others + [src / n for n in tbl["kits"]])
    after = skill_rows(fs, others + staged)
    moved = learned.moved(before, after)
    if moved:
        raise SystemExit(f"learnable evility rows would move: {moved[:8]}")
    cap = {k: v for k, v in learned.budget(after).items() if k != "learnable_past"}
    receipt["save_safety"] = dict(learnable_rows_moved=0, capacity=cap)
    receipt["counts"] = dict(packs=len(receipt["packs"]),
                             evilities=sum(len(p["summary"]["evilities"]) for p in receipt["packs"]),
                             specials=sum(len(p["summary"]["specials"]) for p in receipt["packs"]),
                             overloads=sum(1 for p in receipt["packs"] if p["summary"]["overload"]),
                             idempotent=all(p["idempotent"] for p in receipt["packs"]),
                             art_identical=all(p["art_identical"] for p in receipt["packs"]))
    (out / "STAGE-RECEIPT.json").write_text(json.dumps(receipt, indent=1, ensure_ascii=False, default=str) + "\n")
    print(json.dumps(receipt["counts"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
