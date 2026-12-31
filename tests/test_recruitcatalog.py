"""Recruiter catalogue joins active imported quests to the final installed tables."""

import json

import pytest

from d5lib import recruitcatalog


class Table:
    def __init__(self, rows):
        self.rows = rows


class FS:
    def __init__(self, quests, chars):
        self.tables = {
            "Database/Database_0.dat/Quest.dat": quests,
            "Database/Database_0.dat/char.dat": chars,
        }

    def read(self, path):
        return self.tables[path]


def quest(qid, cid, slot, **changes):
    row = dict(
        id=qid,
        reward_type=5,
        reward_value=cid,
        sort_order=slot,
        client_EN=f"Client {cid}",
        cond_type=4,
        cond_target1=101,
        cond_count1=1,
        cond_target2=0,
        cond_target3=0,
        cond_count2=0,
        cond_count3=0,
        cond_option=0,
        cond_option_value=0,
        prereq_quest_count=0,
        req_flag_count=0,
        exclude_flag_id=0,
        min_level=0,
        unlock_stage=0,
        unlock_stage2=0,
        mode_restriction=0,
    )
    row.update({f"prereq_quest{i}": 0 for i in range(1, 5)})
    row.update({f"req_flag{i}": 0 for i in range(1, 5)})
    row.update(changes)
    return row


def setup_pack(root, name, added, *, source="d1c", outfits=None):
    folder = root / name
    (folder / "patches/db").mkdir(parents=True)
    (folder / "patches/outfits").mkdir(parents=True)
    (folder / "mod.json").write_text(
        json.dumps({"name": name, "source_import": {"game": source}})
    )
    (folder / "patches/db/Quest.dat.json").write_text(json.dumps({"added": added}))
    (folder / "patches/outfits/outfits.json").write_text(json.dumps(outfits or {}))
    return folder


def test_build_uses_final_rows_and_named_installed_outfits(tmp_path, monkeypatch):
    offer = quest(7001, 217, 900)
    fs = FS([offer], [{"id": 217}, {"id": 470}])
    pack = setup_pack(
        tmp_path,
        "D1C_Future_Pleinair",
        [offer],
        outfits={"pairs": [[217, 470]], "names": {"470": "Future Pleinair (D1C)"}},
    )
    monkeypatch.setattr(
        recruitcatalog.database,
        "load_table",
        lambda name, _data: Table(
            fs.tables[
                recruitcatalog.QUEST if name == "Quest.dat" else recruitcatalog.CHAR
            ]
        ),
    )

    assert recruitcatalog.build(fs, [pack]) == [
        {
            "id": 217,
            "quest": 7001,
            "slot": 900,
            "name": "Client 217",
            "source": "D1C",
            "pack": "D1C_Future_Pleinair",
            "outfits": [470],
            "aliases": ["Future Pleinair (D1C)"],
            "level": 100,
        }
    ]


def test_skips_non_recruits_and_restricted_import_quests(tmp_path, monkeypatch):
    base = quest(11, 217, 1)
    generic = quest(12, 218, 2, reward_type=6)
    restricted = quest(13, 219, 3, prereq_quest_count=1, prereq_quest1=2)
    source = setup_pack(tmp_path, "D4_batch", [base, restricted], source="d4")
    other = setup_pack(tmp_path, "user_extra", [generic], source="d4")
    fs = FS([base, restricted, generic], [{"id": 217}, {"id": 218}, {"id": 219}])
    monkeypatch.setattr(
        recruitcatalog.database,
        "load_table",
        lambda name, _data: Table(
            fs.tables[
                recruitcatalog.QUEST if name == "Quest.dat" else recruitcatalog.CHAR
            ]
        ),
    )

    assert [
        (entry["id"], entry["source"])
        for entry in recruitcatalog.build(fs, [source, other])
    ] == [(217, "D4")]


def test_rejects_active_manifest_that_does_not_match_final_quest(tmp_path, monkeypatch):
    manifest = quest(70, 931, 22)
    live = quest(70, 932, 22)
    pack = setup_pack(tmp_path, "DRPG_Shark_King", [manifest], source="drpg")
    fs = FS([live], [{"id": 931}, {"id": 932}])
    monkeypatch.setattr(
        recruitcatalog.database,
        "load_table",
        lambda name, _data: Table(
            fs.tables[
                recruitcatalog.QUEST if name == "Quest.dat" else recruitcatalog.CHAR
            ]
        ),
    )

    with pytest.raises(ValueError, match="disagrees with final Quest.dat"):
        recruitcatalog.build(fs, [pack])


def test_rejects_missing_character_and_duplicate_progress_slots(tmp_path, monkeypatch):
    first = quest(80, 941, 24)
    second = quest(81, 931, 24)
    one = setup_pack(tmp_path, "DRPG_Xenolith", [first], source="drpg")
    two = setup_pack(tmp_path, "D4_Shark_King", [second], source="d4")
    fs = FS([first, second], [{"id": 941}, {"id": 931}])
    monkeypatch.setattr(
        recruitcatalog.database,
        "load_table",
        lambda name, _data: Table(
            fs.tables[
                recruitcatalog.QUEST if name == "Quest.dat" else recruitcatalog.CHAR
            ]
        ),
    )

    with pytest.raises(ValueError, match="progress slot 24"):
        recruitcatalog.build(fs, [one, two])

    fs.tables[recruitcatalog.QUEST] = [first]
    fs.tables[recruitcatalog.CHAR] = []
    with pytest.raises(ValueError, match="absent from final char.dat"):
        recruitcatalog.build(fs, [one])


def test_rejects_ambiguous_active_quest_ownership(tmp_path, monkeypatch):
    offer = quest(90, 990, 30)
    one = setup_pack(tmp_path, "D1C_A", [offer])
    two = setup_pack(tmp_path, "D1C_B", [offer])
    fs = FS([offer], [{"id": 990}])
    monkeypatch.setattr(
        recruitcatalog.database,
        "load_table",
        lambda name, _data: Table(
            fs.tables[
                recruitcatalog.QUEST if name == "Quest.dat" else recruitcatalog.CHAR
            ]
        ),
    )

    with pytest.raises(ValueError, match="ambiguous active owners"):
        recruitcatalog.build(fs, [one, two])
