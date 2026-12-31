"""Validated catalogue of imported characters available through the Recruiter.

The installed game tables are authoritative for quest and character rows. Active mod
manifests provide only provenance and named outfit aliases; an offer is emitted only
when its manifest row matches the final installed row.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import database

QUEST = "Database/Database_0.dat/Quest.dat"
CHAR = "Database/Database_0.dat/char.dat"


def _rows(table):
    return {int(row["id"]): row for row in table.rows}


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _meta(folder):
    data = _read_json(folder / "mod.json")
    return data if isinstance(data, dict) else {}


def _patch(folder, table):
    data = _read_json(folder / "patches" / "db" / f"{table}.json")
    return data if isinstance(data, dict) else {}


def _source(folder, meta):
    """Return a compact source label from explicit importer provenance or pack naming."""
    source = (meta.get("source_import") or {}).get("game", "")
    text = f"{folder.name} {source} {meta.get('name', '')}".casefold().replace("_", "-")
    if "drpg" in text or "disgaea rpg" in text:
        return "DRPG"
    if "d1c" in text or "disgaea 1 complete" in text:
        return "D1C"
    if "dd2" in text or "disgaea d2" in text:
        return "DD2"
    if "d4" in text or "disgaea 4" in text:
        return "D4"
    return "Other"


def _eligible(row):
    """The recruiter catalogue includes only unrestricted Dried Up Wasteland offers."""
    zero_fields = (
        "cond_target2",
        "cond_target3",
        "cond_count2",
        "cond_count3",
        "cond_option",
        "cond_option_value",
        "prereq_quest_count",
        "req_flag_count",
        "exclude_flag_id",
        "min_level",
        "unlock_stage",
        "unlock_stage2",
        "mode_restriction",
    )
    if int(row["reward_type"]) != 5 or int(row["cond_type"]) != 4:
        return False
    if int(row["cond_target1"]) != 101 or int(row["cond_count1"]) != 1:
        return False
    if any(int(row[name]) != 0 for name in zero_fields):
        return False
    if any(int(row[f"prereq_quest{i}"]) != 0 for i in range(1, 5)):
        return False
    if any(int(row[f"req_flag{i}"]) != 0 for i in range(1, 5)):
        return False
    return True


def build(fs, mods):
    """Build catalogue entries from final installed tables and active mod folders.

    Each entry has id (reward class), quest (Quest.dat id), slot
    (progress sort_order), name (quest client_EN), source, pack
    (folder), outfits (installed outfit class IDs), aliases (named outfit
    labels), and level (the questpatch level for imported characters).

    Ambiguous ownership, stale quest manifests, missing character rows, duplicate
    progress slots, or duplicate character identities fail closed with ValueError.
    """
    mods = [Path(p) for p in mods]
    quests = _rows(database.load_table("Quest.dat", fs.read(QUEST)))
    chars = _rows(database.load_table("char.dat", fs.read(CHAR)))

    owners = {}
    outfits = {}
    metas = {}
    for folder in mods:
        meta = _meta(folder)
        metas[folder] = meta
        qpatch = _patch(folder, "Quest.dat")
        for added in qpatch.get("added") or []:
            if "id" not in added:
                continue
            qid = int(added["id"])
            if qid in owners and owners[qid] != folder:
                raise ValueError(
                    f"quest {qid} has ambiguous active owners: {owners[qid].name}, {folder.name}"
                )
            owners[qid] = folder
            live = quests.get(qid)
            if live is None:
                raise ValueError(
                    f"active pack {folder.name} adds quest {qid}, absent from final Quest.dat"
                )
            for field, expected in added.items():
                if (
                    not field.startswith("pad_")
                    and field in live
                    and live[field] != expected
                ):
                    raise ValueError(
                        f"active pack {folder.name} quest {qid} disagrees with final Quest.dat field {field}"
                    )
        data = _read_json(folder / "patches" / "outfits" / "outfits.json")
        data = data if isinstance(data, dict) else {}
        hidden = {int(v) for v in data.get("hide") or []}
        names = data.get("names") or {}
        for pair in data.get("pairs") or []:
            if len(pair) != 2:
                continue
            base, outfit = map(int, pair)
            if outfit in hidden:
                continue
            outfits.setdefault(base, []).append(
                (outfit, str(names.get(str(outfit)) or ""))
            )

    entries = []
    seen_ids = {}
    seen_slots = {}
    for qid, folder in owners.items():
        row = quests[qid]
        if not _eligible(row):
            continue
        cid = int(row["reward_value"])
        if cid not in chars:
            raise ValueError(
                f"recruit quest {qid} in {folder.name} rewards class {cid}, absent from final char.dat"
            )
        # Import packs are explicit provenance-bearing content. Generic class and story quests
        # never become catalogue entries merely because they share the same reward encoding.
        meta = metas[folder]
        if not meta.get("source_import") and folder.name not in (
            "Future_Pleinair",
            "DRPG_Bundle_DarkEclair",
        ):
            continue
        if cid in seen_ids:
            raise ValueError(
                f"class {cid} has multiple active imported recruit identities: quests {seen_ids[cid]} and {qid}"
            )
        slot = int(row["sort_order"])
        if slot in seen_slots:
            raise ValueError(
                f"recruit progress slot {slot} is shared by quests {seen_slots[slot]} and {qid}"
            )
        seen_ids[cid] = qid
        seen_slots[slot] = qid
        pairs = sorted(set(outfits.get(cid, ())))
        installed = [outfit for outfit, _ in pairs if outfit in chars]
        missing = [outfit for outfit, _ in pairs if outfit not in chars]
        if missing:
            raise ValueError(
                f"active pack {folder.name} declares outfits absent from final char.dat: {missing}"
            )
        aliases = sorted({name for outfit, name in pairs if name})
        entries.append(
            {
                "id": cid,
                "quest": qid,
                "slot": slot,
                "name": str(row["client_EN"]),
                "source": _source(folder, meta),
                "pack": folder.name,
                "outfits": installed,
                "aliases": aliases,
                "level": 100,
            }
        )
    return sorted(
        entries,
        key=lambda entry: (entry["name"].casefold(), entry["id"], entry["pack"]),
    )
