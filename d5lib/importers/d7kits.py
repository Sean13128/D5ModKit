"""D7BACK1: Disgaea 7 kits on imported characters.

Disgaea 7 gave nine Disgaea RPG / Disgaea 4 characters official evilities, specials, spells and Overloads
(Sean's reference sheet, Research/d7-backport/D7-NEW-CHARACTERS-20261217.md; ruling DECISIONS.md 2026-12-17).  The
table `d7-kits.json` (next to this file) holds each kit in the kit's own vocabulary; `apply(pack, fs)` writes it
into a built pack after the importer's own passes (DRPG: after drpg_skills; D4: after the reviewed evilities), so a
rebuild keeps it.  Nothing here is game text: copied skill and Overload rows are read from the user's game.

What one apply does to a pack, base character row only (outfits keep their present kit through `own_fields`):

* evilities: one innate Skill.dat row per slot (a copy of the pack's own innate row, so kind/source follow the
  pack), runtime rows in patches/evilities/evilities.json, aliases in aliases.json; char evility1..4 linked.
* specials: renamed in place (the row, its numbers and choreography stay) or added as a copy of a donor row with
  the donor's choreography; the base learn list becomes D7 specials, then the sheet's spells, then the row's other
  old links while the 16 slots last.
* Overload: a new OverlordSkill row (id 7100 + index) that works like a game Overload, its name the D7 one and its
  description the game Overload's own (what it really does); char overload_id set.

Idempotent: a second apply leaves the pack byte-identical.  `gate(pack)` checks the result.
"""
import json
import re
from pathlib import Path

TABLE_PATH = Path(__file__).with_name("d7-kits.json")
LANGS = ("JP", "EN", "FR", "CHN", "KOR")
OVL_KEY = 1000000
OVL_WRAPPER = 13270000
EVIL_FIELDS = ("evility1", "evility2", "evility3", "evility4")
LEARN_SLOTS = 16
ELEMENT_WORD = {1: "Fire", 2: "Wind", 3: "Ice", 4: "Star"}


def table():
    return json.loads(TABLE_PATH.read_text(encoding="utf-8"))


def kit_for(pack):
    """the kit of a pack folder (by folder name), or None"""
    return table()["kits"].get(Path(pack).name)


def _read(p, default=None):
    p = Path(p)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def _write(p, doc):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")


def _text(row, field, text):
    for L in LANGS:
        k = f"{field}_{L}"
        if k in row:
            row[k] = text


def _vanilla_rows(fs, member):
    from .. import database, dbpatch
    t = database.load_table(member, fs.read(f"{dbpatch.DB_ARCHIVE}/{member}"))
    return {int(r["id"]): dbpatch._row_values(r) for r in t.rows}


def _special_desc(row):
    el = ELEMENT_WORD.get(int(row.get("element", 0)))
    what = "attack on the enemies in its area." if int(row.get("area_flag", 0)) == 1 else "attack on one enemy."
    return "Unique:%s" + (f"{el} {what}" if el else what[0].upper() + what[1:])


def _first_number(text):
    m = re.search(r"\d+", text)
    return int(m.group()) if m else 0


def apply(pack, fs, scripts=None):
    """write the D7 kit of `pack` (a built pack folder) -> summary dict, or None when the pack has no kit.
    fs: a GameFS of the clean game (vanilla donor rows); scripts: skills.vanilla_scripts(fs) (loaded if None)."""
    pack = Path(pack)
    kit = kit_for(pack)
    if not kit:
        return None
    db = pack / "patches" / "db"
    char_doc, magic_doc, skill_doc = (_read(db / f"{t}.json") for t in ("char.dat", "magic.dat", "Skill.dat"))
    base = next(r for r in char_doc["added"] if int(r["id"]) == kit["class_id"])
    old = {f: base[f] for f in EVIL_FIELDS + ("evility_count", "learn_count", "overload_id")}
    old.update({f"learn{k}_{x}": base[f"learn{k}_{x}"] for k in range(1, 17) for x in ("skill", "level")})
    old_learn = [(base[f"learn{k}_skill"], base[f"learn{k}_level"]) for k in range(1, 17) if base[f"learn{k}_skill"]]
    summary = dict(lane="D7BACK1", d7_name=kit["d7_name"], evilities=[], specials=[], learn=[], dropped=[],
                   overload=None, outfits_pinned=[])

    # ---- outfits keep what they show today (pinned once, before the base row changes) ----
    of_path = pack / "patches" / "outfits" / "outfits.json"
    of = _read(of_path)
    if of and any(int(b) == kit["class_id"] for b, _s in of.get("pairs", [])):
        own = of.setdefault("own_fields", {})
        for b, slot in of.get("pairs", []):
            if int(b) != kit["class_id"]:
                continue
            g = own.setdefault(str(slot), {})
            if "evilities" not in g:
                g["evilities"] = {f: int(old[f]) for f in EVIL_FIELDS}
                g["skills"] = {f"learn{k}_{x}": int(old[f"learn{k}_{x}"]) for k in range(1, 17)
                               for x in ("skill", "level") if old[f"learn{k}_skill"]}
                g["overload"] = {"overload_id": int(old["overload_id"])}
            summary["outfits_pinned"].append(int(slot))
        _write(of_path, of)

    # ---- evilities ----
    srows = {int(r["id"]): r for r in skill_doc["added"]}
    tmpl_id = next((int(old[f]) for f in EVIL_FIELDS if int(old[f]) in srows), None)
    if tmpl_id is None:
        tmpl_id = next(i for i, r in srows.items() if int(r.get("slot_cost", 1)) == 0 and int(r.get("kind", 0)) in (1, 2))
    tmpl = srows[tmpl_id]
    ev_path = pack / "patches" / "evilities" / "evilities.json"
    ev_doc = _read(ev_path, {"evilities": {}})
    ev_doc.setdefault("evilities", {})
    al_path = pack / "patches" / "evilities" / "aliases.json"
    aliases = _read(al_path, {})
    links = []
    for e in sorted(kit["evilities"], key=lambda x: x["slot"]):
        row = dict(srows.get(e["id"]) or tmpl)
        row["id"] = e["id"]
        _text(row, "name", e["name"])
        _text(row, "desc", e["desc"])
        row["value1"], row["value2"] = _first_number(e["desc"]), 0
        row["owner"] = kit["class_id"]
        row["slot_cost"], row["mana_cost"], row["shop_rank"] = 0, 0, 0
        if e["id"] in srows:
            srows[e["id"]].clear()
            srows[e["id"]].update(row)
        else:
            skill_doc["added"].append(row)
            srows[e["id"]] = row
        if e.get("rows"):
            ev_doc["evilities"][str(e["id"])] = e["rows"] if len(e["rows"]) > 1 else e["rows"][0]
        else:
            ev_doc["evilities"].pop(str(e["id"]), None)
        if e.get("alias"):
            aliases[str(e["id"])] = int(e["alias"])
        else:
            aliases.pop(str(e["id"]), None)
        links.append(e["id"])
        summary["evilities"].append(dict(id=e["id"], name=e["name"], labels=[p["label"] for p in e["parts"]]))
    skill_doc["added"].sort(key=lambda r: int(r["id"]))
    _write(ev_path, ev_doc)
    if aliases:
        _write(al_path, aliases)
    for f, v in zip(EVIL_FIELDS, links + [0] * 4):
        base[f] = v
    base["evility_count"] = len(links)

    # ---- specials ----
    mrows = {int(r["id"]): r for r in magic_doc["added"]}
    sk_path = pack / "patches" / "skills" / "skills.json"
    sk_doc = _read(sk_path, {"skills": {}, "events": {}, "effects": {}})
    sk_doc.setdefault("skills", {})
    vmagic = None
    if scripts is None and any(s["relation"] == "new" and "vanilla" in s["copy_of"] for s in kit["specials"]):
        from .. import skills as _skills
        scripts = _skills.vanilla_scripts(fs)
    for rank, s in enumerate(kit["specials"]):
        sid = s["id"]
        if s["relation"] == "new":
            src = s["copy_of"]
            if "vanilla" in src:
                if vmagic is None:
                    vmagic = _vanilla_rows(fs, "magic.dat")
                row = dict(vmagic[int(src["vanilla"])])
                root = scripts.root_of(int(src["vanilla"]))
            else:
                row = dict(mrows[int(src["pack"])])
                root = (sk_doc["skills"].get(str(src["pack"])) or {}).get("choreography")
            row["id"] = sid
            if kit.get("formula") is not None:
                row["formula"] = kit["formula"]
            row.update(s.get("set") or {})
            row.update(rank=rank, learn_level=0, base_skill=0, dual_skill=0)
            _text(row, "name", s["d7"])
            _text(row, "desc", _special_desc(row))
            if sid in mrows:
                mrows[sid].clear()
                mrows[sid].update(row)
            else:
                magic_doc["added"].append(row)
                mrows[sid] = row
            if root:
                sk_doc["skills"][str(sid)] = {"choreography": int(root)}
            summary["specials"].append(dict(id=sid, name=s["d7"], relation="new", donor=src, choreography=root))
        else:
            row = mrows[sid]
            was = row["name_EN"]
            if s["relation"] == "renamed":
                for L in LANGS:
                    if L != "JP" or row.get("name_JP") in (None, "", was, s["d7"]):
                        row[f"name_{L}"] = s["d7"]
            summary["specials"].append(dict(id=sid, name=s["d7"], relation=s["relation"], was=s.get("old", was),
                                            choreography=(sk_doc["skills"].get(str(sid)) or {}).get("choreography")))
    magic_doc["added"].sort(key=lambda r: int(r["id"]))
    _write(sk_path, sk_doc)

    # ---- learn list: D7 specials, the sheet's spells, then the old links while slots last ----
    learn = [(s["id"], s["level"]) for s in kit["specials"]] + [tuple(x) for x in kit.get("spells", [])]
    have = {i for i, _ in learn}
    for i, lv in old_learn:
        if i in have:
            continue
        if len(learn) < LEARN_SLOTS:
            learn.append((i, lv))
            summary["kept"] = summary.get("kept", []) + [i]
        else:
            summary["dropped"].append(dict(id=i, level=lv, why="16 learn slots full"))
        have.add(i)
    if len(learn) > LEARN_SLOTS:
        raise ValueError(f"{pack.name}: {len(learn)} learn entries, {LEARN_SLOTS} max")
    for k in range(1, 17):
        sk, lv = learn[k - 1] if k <= len(learn) else (0, 0)
        base[f"learn{k}_skill"], base[f"learn{k}_level"] = sk, lv
    base["learn_count"] = len(learn)
    summary["learn"] = [list(x) for x in learn]

    # ---- Overload ----
    ov = kit.get("overload")
    if ov:
        vo = _vanilla_rows(fs, "OverlordSkill.dat")
        row = dict(vo[int(ov["like"])])
        row["id"] = ov["id"]
        _text(row, "name", ov["name"])
        row["script_id"] = OVL_WRAPPER + ov["id"]
        op = db / "OverlordSkill.dat.json"
        od = _read(op, {"table": "OverlordSkill.dat", "added": []})
        od["added"] = [r for r in od.get("added", []) if int(r["id"]) != ov["id"]] + [row]
        _write(op, od)
        ovp = pack / "patches" / "overloads" / "overloads.json"
        ovd = _read(ovp, {"overloads": {}})
        ovd.setdefault("overloads", {})[str(ov["id"])] = {"like": int(ov["like"]), "banner": int(ov.get("banner", ov["like"]))}
        _write(ovp, ovd)
        if scripts is None:
            from .. import skills as _skills
            scripts = _skills.vanilla_scripts(fs)
        root = scripts.root_of(OVL_KEY + int(ov["like"]))
        if root:
            sk_doc["skills"][str(OVL_KEY + ov["id"])] = {"choreography": int(root)}
            _write(sk_path, sk_doc)
        base["overload_id"] = ov["id"]
        summary["overload"] = dict(id=ov["id"], name=ov["name"], like=ov["like"], label=ov["label"], choreography=root)

    for t, d in (("char.dat", char_doc), ("magic.dat", magic_doc), ("Skill.dat", skill_doc)):
        _write(db / f"{t}.json", d)

    # ---- receipt in mod.json ----
    mj = pack / "mod.json"
    meta = _read(mj, {})
    si = meta.setdefault("source_import", {})
    prev = si.get("d7_kit")
    if prev:                         # a re-apply: what the first apply kept, dropped and pinned is the record
        for k in ("kept", "dropped", "outfits_pinned"):
            if k in prev:
                summary[k] = prev[k]
    si["d7_kit"] = dict(summary, reference=table()["reference"],
                        not_implemented=[dict(d7=n["d7"], why=n["why"]) for n in kit.get("not_implemented", [])],
                        not_learnable=kit.get("not_learnable", []))
    _write(mj, meta)
    return summary


def gate(pack, fs=None):
    """(ok, why): the pack carries its D7 kit (links, rows, learn list, Overload) and the evility rows encode"""
    pack = Path(pack)
    kit = kit_for(pack)
    if not kit:
        return True, "no D7 kit for this pack"
    from .. import evility
    db = pack / "patches" / "db"
    char_doc = _read(db / "char.dat.json")
    base = next(r for r in char_doc["added"] if int(r["id"]) == kit["class_id"])
    probs = []
    want = [e["id"] for e in sorted(kit["evilities"], key=lambda x: x["slot"])]
    have = [base[f] for f in EVIL_FIELDS][: base["evility_count"]]
    if have != want:
        probs.append(f"evility links {have} != {want}")
    skill_ids = {int(r["id"]) for r in _read(db / "Skill.dat.json")["added"]}
    miss = [i for i in want if i not in skill_ids]
    if miss:
        probs.append(f"no Skill.dat row for {miss}")
    ev = (_read(pack / "patches" / "evilities" / "evilities.json") or {}).get("evilities", {})
    al = _read(pack / "patches" / "evilities" / "aliases.json", {})
    for e in kit["evilities"]:
        if e.get("rows") and str(e["id"]) not in ev:
            probs.append(f"evility {e['id']}: no runtime rows")
        if e.get("alias") and al.get(str(e["id"])) != e["alias"]:
            probs.append(f"evility {e['id']}: alias missing")
        if not e.get("rows") and not e.get("alias"):
            probs.append(f"evility {e['id']}: neither rows nor alias")
    try:
        evility.table({k: v for k, v in ev.items()})
    except ValueError as exc:
        probs.append(f"evility rows do not encode: {exc}")
    mids = {int(r["id"]): r for r in _read(db / "magic.dat.json")["added"]}
    learn = [base[f"learn{k}_skill"] for k in range(1, base["learn_count"] + 1)]
    sk = (_read(pack / "patches" / "skills" / "skills.json") or {}).get("skills", {})
    for s in kit["specials"]:
        r = mids.get(s["id"])
        if not r:
            probs.append(f"special {s['id']}: no magic row")
            continue
        if r["name_EN"] != s["d7"]:
            probs.append(f"special {s['id']}: name {r['name_EN']!r} != {s['d7']!r}")
        if s["id"] not in learn:
            probs.append(f"special {s['id']} not in the learn list")
        if s["relation"] == "new" and str(s["id"]) not in sk:
            probs.append(f"special {s['id']}: no choreography link")
    for sp, _lv in kit.get("spells", []):
        if sp not in learn:
            probs.append(f"spell {sp} not in the learn list")
    ov = kit.get("overload")
    if ov:
        if base["overload_id"] != ov["id"]:
            probs.append(f"overload_id {base['overload_id']} != {ov['id']}")
        orows = {int(r["id"]) for r in (_read(db / "OverlordSkill.dat.json") or {}).get("added", [])}
        if ov["id"] not in orows:
            probs.append(f"no OverlordSkill row {ov['id']}")
        if str(ov["id"]) not in ((_read(pack / "patches" / "overloads" / "overloads.json") or {}).get("overloads") or {}):
            probs.append(f"overload {ov['id']} missing from overloads.json")
    if fs is not None:
        from .. import database, dbpatch
        for member in ("magic.dat", "Skill.dat", "char.dat", "OverlordSkill.dat"):
            p = _read(db / f"{member}.json")
            if not p:
                continue
            try:
                t = database.load_table(member, fs.read(f"{dbpatch.DB_ARCHIVE}/{member}"))
                dbpatch.apply_patch(t, p)
                t.to_bytes() if hasattr(t, "to_bytes") else None
            except Exception as exc:                            # noqa: BLE001
                probs.append(f"{member} patch does not apply: {type(exc).__name__}: {exc}")
    lo, hi = table()["evility_band"]
    out = [i for i in want if not lo <= i <= hi]
    if out:
        probs.append(f"evility ids outside the D7 band: {out}")
    return (not probs), ("; ".join(probs) if probs else
                         f"D7 kit: {len(want)} evilities, {len(kit['specials'])} specials, "
                         f"{len(kit.get('spells', []))} spells, Overload {ov['id'] if ov else 'none'}")
