"""Exercise the actual C list model and the kit publisher with no game running."""

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

from d5lib import recruiter


def row(n, name):
    return dict(
        id=n,
        quest=n + 10,
        slot=n,
        source="DRPG",
        name=name,
        pack=f"owner{n}",
        level=100,
        outfits=[],
        aliases=[],
    )


def test_ambiguous_entries_fail():
    a = row(21, "A")
    a["outfits"] = [22]
    with pytest.raises(ValueError):
        recruiter.encode([a, row(22, "B")], "0" * 64, {})
    with pytest.raises(ValueError):
        recruiter.encode([a], "0" * 64, {999: "3" * 32})


def test_installed_protocol(tmp_path):
    cc = shutil.which("cc")
    if not cc:
        pytest.skip("host C compiler needed")
    rows = [row(i, "Unit " + str(i)) for i in range(10, 227)]
    rows[0].update(name="Noel", outfits=[30170], aliases=["Dark Santa Noel"])
    rows[7].update(name="Kurtis", source="D1C")
    rows[8].update(name="Kurtis", source="D1C")
    data = recruiter.encode(
        rows, hashlib.sha256(b"catalogue").hexdigest(), {15: "a" * 32}
    )
    path = tmp_path / "list.tsv"
    path.write_bytes(data)
    source = tmp_path / "model.c"
    source.write_text(r"""
#include "d5recruit.h"
#include <assert.h>
static RcList m;
static unsigned char s[0x89b8c8];
static int calls, fail;
static void *create(unsigned int id,void *unused,unsigned int level) {
    calls++;
    if (fail) return NULL;
    unsigned char *u=rc_record(s,(*(short *)(s+0x5a7f9c))++);
    *(int *)(u+0x2e04)=id;
    *(unsigned short *)(u+0x2dfc)=level;
    return u;
}
int main(int argc, char **argv) {
    assert(argc == 2);
    FILE *fp=fopen(argv[1],"rb"); assert(fp);
    if (!rc_parse(&m,fp)) return 3;
    fclose(fp);
    assert(m.n==217);
    assert(rc_owns(&m.rows[0],30170));
    assert(!rc_owns(&m.rows[0],30171));
    strcpy(m.query,"nOeL sAnt");
    rc_filter(&m); assert(m.matches==1 && rc_selected(&m)->id==10);
    strcpy(m.query,"KURTIS"); m.source=1;
    rc_filter(&m); assert(m.matches==2);
    m.source=4; rc_filter(&m); assert(!rc_selected(&m));
    m.query[0]=0;
    m.rows[5].state=RC_BANK; m.filter=3;
    rc_filter(&m); assert(m.matches==1 && rc_selected(&m)->id==15);
    assert(strlen(rc_selected(&m)->bank)==32);
    m.filter=m.source=0; m.at=400; rc_filter(&m);
    assert(m.matches==217 && rc_selected(&m)->id==226);
    int room;
    m.at=0;
    RcRow *r=&m.rows[0];
    assert(!rc_scan(&m,s,&room));
    *(short *)(s+0x5a7f9c)=127;
    assert(rc_scan(&m,s,&room) && room==1 && r->state==RC_LOCKED);
    assert(!rc_join(&m,r,s,create));
    *(unsigned *)(s+0x4767d8)=101;
    s[0x4767d8+40]=s[0x4767d8+4]=1;
    *(short *)(s+0x5a7f9e)=1;
    assert(rc_scan(&m,s,&room) && !room && r->state==RC_FULL);
    assert(!rc_join(&m,r,s,create));
    *(int *)(rc_record(s,127)+0x2e04)=30170;
    assert(!rc_join(&m,r,s,create) && r->state==RC_RESERVE);
    *(short *)(s+0x5a7f9e)=0;
    s[0x87d222+10]=1;
    assert(!rc_join(&m,r,s,create) && r->state==RC_PENDING);
    s[0x87d222+10]=0;
    assert(!calls);
    fail=1;
    assert(!rc_join(&m,r,s,create) && !s[0x87ce22+10]);
    fail=0;
    assert(rc_join(&m,r,s,create));
    assert(s[0x87ce22+10] && s[0x87d222+10] && s[0x87d622+10]);
    assert(!s[0x87ce22+11] && !rc_join(&m,r,s,create) && calls==2);
    assert(r->state==RC_OWNED && r->current_level==100);
    return 0;
}
""")
    exe = tmp_path / "model"
    subprocess.run(
        [
            cc,
            "-std=c11",
            "-I",
            str(Path(recruiter.__file__).parent / "native"),
            str(source),
            "-o",
            str(exe),
        ],
        check=True,
    )
    subprocess.run([str(exe), str(path)], check=True)
    for bad in (
        data[:-1],
        data + data.splitlines(keepends=True)[1],
        data.replace(b"\t100\t", b"\t999\t"),
    ):
        path.write_bytes(bad)
        assert subprocess.run([str(exe), str(path)]).returncode == 3


def test_portrait_art_bound_to_revision(monkeypatch):
    import struct

    from PIL import Image

    from d5lib import database, outfits, recruiter

    class Table:
        rows = [{"id": 21, "color_id": 21}, {"id": 22, "color_id": 22}]

    class FS:
        def read(self, path):
            return b""

    monkeypatch.setattr(database, "load_table", lambda name, data: Table())
    monkeypatch.setattr(outfits, "_face_file", lambda fs, fresh=False: object())
    monkeypatch.setattr(
        outfits,
        "base_face_image",
        lambda fs, colour, faces: Image.new("RGBA", (204, 204), (1, 2, 3, 255))
        if colour == 21
        else None,
    )
    rev = "b" * 64
    data = recruiter.art_bytes([row(21, "A"), row(22, "B")], FS(), rev)
    assert data[:8] == recruiter.ART_MAGIC
    assert data[8:72] == rev.encode()
    assert struct.unpack_from("<II", data, 72) == (2, recruiter.ART_TILE)
    size = recruiter.ART_TILE * recruiter.ART_TILE * 4
    assert len(data) == 80 + 2 * size
    assert data[80:84] == bytes([3, 2, 1, 255])
    placeholder = data[80 + size :]
    assert placeholder[:4] == bytes([48, 21, 26, 255])
    with pytest.raises(ValueError):
        recruiter.art_bytes([row(21, "A")], FS(), "not-a-revision")


def test_quest_protection(tmp_path, monkeypatch):
    from d5lib import recruitbank

    root = tmp_path / "state" / "recruiter"
    root.mkdir(parents=True)
    recruits = [(90, "A", "A", {12, 13}), (91, "B", "B", {15})]
    monkeypatch.setattr(recruitbank, "available", lambda path: {12: "2" * 32})
    assert recruiter.protect_quests(tmp_path, recruits) == {90}
    monkeypatch.setattr(recruitbank, "available", lambda path: 1 / 0)
    assert recruiter.protect_quests(tmp_path, recruits) == {90, 91}


def test_preview_disarms_trial_and_protects_normal_slots(tmp_path, monkeypatch):
    import sys

    sys.path.insert(0, str(Path(__file__).parent))
    from test_unit_bank_cli import write_save, unit_bank
    from tools import imported_recruiter as cli
    pytest.importorskip("fcntl", reason="Managed Bank trials require POSIX file locks")

    monkeypatch.setattr(unit_bank, "game_running", lambda: False)
    kit = tmp_path / "Kit"
    kit.mkdir()
    db = tmp_path / "Data" / "Database" / "Database_0.dat"
    db.parent.mkdir(parents=True)
    db.write_bytes(b"database")
    save = tmp_path / "Save_010.sav"
    write_save(
        str(save), army=1, uid=2, slots=[(0, dict(name="Test", cls=10, serial=1))]
    )
    monkeypatch.setattr(
        recruiter, "installed", lambda _: ("test", object(), [row(99, "Example")], "a" * 64)
    )
    monkeypatch.setattr(recruiter, "art_bytes", lambda rows, fs, rev: b"ARTDATA")
    trial = tmp_path / "d5recruit.trial"
    args = ["--kit", str(kit), "--save", str(save)]
    cli.main(["check", *args])
    assert not trial.exists() and not (tmp_path / recruiter.FILE).exists()
    assert not (tmp_path / recruiter.ART).exists()
    cli.main(["trial", *args])
    assert trial.read_text().split() == [
        "10",
        *[
            hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (save, tmp_path / recruiter.FILE, db)
        ],
    ]
    assert (tmp_path / recruiter.ART).read_bytes() == b"ARTDATA"
    cli.main(["preview", *args])
    assert trial.read_text().strip() == "disabled"
    assert (tmp_path / recruiter.ART).read_bytes() == b"ARTDATA"
    normal = tmp_path / "Save_001.sav"
    normal.write_bytes(save.read_bytes())
    with pytest.raises(SystemExit):
        cli.main(["trial", *args[:-1], str(normal)])
    monkeypatch.setattr(unit_bank, "game_running", lambda: True)
    with pytest.raises(RuntimeError):
        cli.main(["trial", *args])
