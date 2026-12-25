"""INSTALLMEM1: the build and the installer do not hold every replacement file in memory.

Measured 2026-12-19 on the 282-mod profile: the build kept 3.9 GiB of mod files plus the generated members as bytes
until the last archive was written, and the installer prepared every member of an archive before writing the first
one; with the transient buffers on top the process passed 10 GB and the memory guard stopped it.  Now a mod's file
is a path that is read when asked for, generated content beyond an allowance lives in a temporary file, and the
installer reads, encodes and writes one member at a time.  The written archives must not change by a byte.
"""
import os

import pytest

from d5lib import fafs, modsys
from d5lib.gamefs import GameFS
from d5lib.nispack import NisPack, write_nispack

ARCHIVE = "Anime/ANM_TEST.dat"
BIG = 3 << 20


def _held(ctx):
    """bytes of output content in memory (the plain dict of older kits held all of it)"""
    held = getattr(ctx.outputs, "held_bytes", None)
    return held() if held else sum(len(d) for _, d in ctx.outputs.values())


def _game(tmp_path, members=None):
    game = tmp_path / "game"
    (game / "Data" / "Anime").mkdir(parents=True)
    files = members or ([(f"anm{i:05d}.bin", bytes([65 + i]) * 5000, 0) for i in range(4)]
                        + [("filler.bin", b"F" * 300000, 0)])
    write_nispack(str(game / "Data" / "Anime" / "ANM_TEST.dat"), files)
    inst = modsys.Installer(str(game), kit_dir=str(tmp_path / "kit"), log=lambda *a: None)
    fs = GameFS(str(game), backup_resolver=inst.backup_resolver)
    return inst, fs, game / "Data" / "Anime" / "ANM_TEST.dat"


def _mod(tmp_path, files):
    mod = modsys.Mod(str(tmp_path / "mods" / "Big"))
    for vpath, data in files.items():
        mod.write_file(vpath, data)
    return mod


def test_build_does_not_hold_a_mods_large_file(tmp_path, monkeypatch):
    """the old behaviour: _build read every file of every mod into ctx.outputs and kept it"""
    inst, fs, _ = _game(tmp_path)
    content = os.urandom(BIG)
    mod = _mod(tmp_path, {f"{ARCHIVE}/anm00001.bin": content, f"{ARCHIVE}/new.bin": b"small"})
    monkeypatch.setattr(modsys, "load_handlers", lambda log=print: None)
    monkeypatch.setattr(modsys, "ordered_patch_handlers", lambda: [])
    monkeypatch.setattr(modsys, "ordered_finalizers", lambda: [])
    ctx = modsys._build(fs, [mod], lambda *a: None)
    key = f"{ARCHIVE}/anm00001.bin".lower()
    assert key in ctx.outputs and len(ctx.outputs) == 2
    assert _held(ctx) < BIG                                  # not held ...
    assert ctx.get(f"{ARCHIVE}/anm00001.bin") == content     # ... and still there for whoever asks
    assert ctx.outputs[key] == (f"{ARCHIVE}/anm00001.bin", content)
    assert ctx.outputs.size(key) == BIG
    assert _held(ctx) < BIG


def test_a_mod_object_with_its_own_reader_is_still_read(tmp_path, monkeypatch):
    class Odd(modsys.Mod):
        def read_file(self, vpath):
            return b"from the reader"
    inst, fs, _ = _game(tmp_path)
    plain = _mod(tmp_path, {f"{ARCHIVE}/x.bin": b"on disk"})
    monkeypatch.setattr(modsys, "load_handlers", lambda log=print: None)
    monkeypatch.setattr(modsys, "ordered_patch_handlers", lambda: [])
    monkeypatch.setattr(modsys, "ordered_finalizers", lambda: [])
    ctx = modsys._build(fs, [Odd(plain.folder)], lambda *a: None)
    assert ctx.get(f"{ARCHIVE}/x.bin") == b"from the reader"


def test_outputs_behave_like_the_dict_they_replace(tmp_path):
    o = modsys.BuildOutputs(memory=200_000)
    f = tmp_path / "f.bin"
    f.write_bytes(b"file content")
    o["a"] = ("A", b"x" * 10)
    o.set_file("b", "B", str(f))
    o["c"] = ("C", b"c" * 150_000)
    o["d"] = ("D", b"d" * 150_000)              # over the allowance: "c", the older one, leaves memory
    o["e"] = ("E", bytearray(b"e" * 150_000))   # not bytes: kept as the object it is
    assert o._e["c"][1] == "spool" and o._e["d"][1] == "mem"
    assert o.held_bytes() == 10 + 150_000 + 150_000
    assert o["c"] == ("C", b"c" * 150_000) and o["b"] == ("B", b"file content") and o["a"] == ("A", b"x" * 10)
    assert type(o["e"][1]) is bytearray
    assert list(o) == ["a", "b", "c", "d", "e"] and len(o) == 5 and "b" in o and "z" not in o
    o["a"] = ("A2", b"new")                     # a key keeps its place, as in a dict
    o["b"] = ("B", b"now generated")            # a put over a mod's file
    o["c"] = ("C", b"C" * 150_000)              # a put over content that had left memory
    assert list(o) == ["a", "b", "c", "d", "e"]
    assert o["a"] == ("A2", b"new") and o["b"][1] == b"now generated" and o["c"][1] == b"C" * 150_000
    assert o["d"][1] == b"d" * 150_000          # "d" has left memory by now and reads back the same
    assert [k for k, _ in o.items()] == list(o) and [v[0] for v in o.values()] == ["A2", "B", "C", "D", "E"]
    assert o.get("zz") is None and o.pop("a") == ("A2", b"new") and "a" not in o
    del o["d"]
    assert list(o) == ["b", "c", "e"] and o.vpath("c") == "C" and o.size("c") == 150_000
    o.close()


def test_outputs_stay_in_memory_when_the_temporary_file_cannot_be_written(monkeypatch):
    def refuse(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(modsys.tempfile, "TemporaryFile", refuse)
    o = modsys.BuildOutputs(memory=100_000)
    o["a"] = ("A", b"a" * 90_000)
    o["b"] = ("B", b"b" * 90_000)
    assert o["a"][1] == b"a" * 90_000 and o["b"][1] == b"b" * 90_000 and o.held_bytes() == 180_000


def test_context_put_get_parsed_changed(tmp_path):
    inst, fs, _ = _game(tmp_path)
    ctx = modsys.BuildContext(fs, lambda *a: None)
    ctx.outputs = modsys.BuildOutputs(memory=70_000)
    f = tmp_path / "t.bin"
    f.write_bytes(b"1,2,3")
    ctx.put_file("X/T.dat/t.bin", str(f))
    rows = ctx.parsed("X/T.dat/t.bin", lambda b: b.split(b","))
    rows.append(b"4")
    ctx.changed("X/T.dat/t.bin", b",".join)
    assert ctx.get("x/t.dat/T.BIN") == b"1,2,3,4"           # serialised when someone reads the bytes
    ctx.put("X/T.dat/big1.bin", b"p" * 69_000)
    ctx.put("X/T.dat/big2.bin", b"q" * 69_000)
    assert ctx.get("X/T.dat/big1.bin") == b"p" * 69_000
    ctx.put_file("X/T.dat/big1.bin", str(f))                # a later mod's own file replaces generated content
    assert ctx.get("X/T.dat/big1.bin") == b"1,2,3"
    assert ctx.get(f"{ARCHIVE}/anm00002.bin") == b"C" * 5000   # not an output: the game's


def _install(tmp_path, name, outputs_of):
    inst, fs, path = _game(tmp_path / name)
    ctx = modsys.BuildContext(fs, lambda *a: None)
    outputs_of(ctx)
    groups = modsys._group_outputs(ctx)
    fps = {a: modsys._fingerprint(ch) for a, ch in groups.items()}
    inst.install(fs, ctx)
    return path.read_bytes(), fps


def test_install_writes_the_same_archive_from_files_spool_or_memory(tmp_path):
    """the archive bytes and the per-archive fingerprint do not depend on where the build kept the content"""
    data = {f"{ARCHIVE}/anm00002.bin": b"N" * 90_000,       # replaces a member
            f"{ARCHIVE}/zzz_new.bin": os.urandom(120_000),  # new members
            f"{ARCHIVE}/aaa_new.bin": b"a" * 70_000,
            f"{ARCHIVE}/anm00000.bin": b"tiny"}

    def plain(ctx):                                         # as kits before INSTALLMEM1: a dict of bytes
        ctx.outputs = {k.lower(): (k, v) for k, v in data.items()}

    def spooled(ctx):
        ctx.outputs = modsys.BuildOutputs(memory=65_536)
        for k, v in data.items():
            ctx.put(k, v)
        assert sum(1 for e in ctx.outputs._e.values() if e[1] == "spool") >= 2

    def from_files(ctx):
        mod = _mod(tmp_path / "m", data)
        for k in data:
            ctx.put_file(k, mod.file_path(k))
        assert _held(ctx) == 0

    ref, ref_fp = _install(tmp_path, "plain", plain)
    for name, how in (("spooled", spooled), ("files", from_files)):
        got, fp = _install(tmp_path, name, how)
        assert got == ref, name
        assert fp == ref_fp, name


def test_installer_takes_one_member_at_a_time(tmp_path):
    """each member is asked for only after the one before it was written (the old installer prepared them all
    first, so every request saw the archive at its original size)"""
    inst, fs, path = _game(tmp_path)
    staged = str(path) + ".d5-new"
    seen = []

    class Watching(dict):
        def __getitem__(self, parts):
            seen.append(os.path.getsize(staged) if os.path.exists(staged) else -1)
            return dict.__getitem__(self, parts)

    changes = Watching({(f"new{i}.bin",): bytes([i]) * 50_000 for i in range(5)})
    inst._install_one(fs, ARCHIVE, changes)
    assert len(seen) == 5 and seen == sorted(seen) and len(set(seen)) == 5, seen
    with NisPack(str(path)) as p:
        assert [p.read(f"new{i}.bin") for i in range(5)] == [bytes([i]) * 50_000 for i in range(5)]


def test_append_patch_still_takes_a_plain_dict(tmp_path):
    inst, fs, path = _game(tmp_path)
    inst._ensure_backup(ARCHIVE, "append")
    inst._append_patch(ARCHIVE, {"anm00001.bin": b"one", "new.bin": b"two"})
    with NisPack(str(path)) as p:
        assert p.read("anm00001.bin") == b"one" and p.read("new.bin") == b"two" and p.read("anm00003.bin") == b"D" * 5000


def _fafs_archive(path, packs):
    """a small FAFULLFS archive holding `packs` ({name: bytes}), made with the patcher itself from an empty one"""
    head = bytearray(fafs.HEADER)
    head[:8] = b"FAFULLFS"
    with open(path, "wb") as f:
        f.write(head)
    fafs.append_patch(path, bytes(head), fafs.HEADER, packs)


def test_voice_archive_same_bytes_from_a_dict_or_one_pack_at_a_time(tmp_path):
    packs = {"voice_en/000100.dat": b"A" * 700, "voice_jp/000100.dat": b"A" * 700,      # the same data: stored once
             "voice_en/000200.dat": os.urandom(1500), "voice_en/000300.dat": b""}
    a, b = str(tmp_path / "a.dat"), str(tmp_path / "b.dat")
    _fafs_archive(a, packs)
    asked = []
    lazy = modsys._Lazy({k: k for k in packs}, lambda name, k: asked.append(name) or packs[k])
    _fafs_archive(b, lazy)
    assert open(a, "rb").read() == open(b, "rb").read()
    assert asked == list(packs)
    with open(a, "rb") as f:
        entries = {e.name: e for e in fafs.read_index(f, f.read(fafs.HEADER))}
    assert entries["voice_en/000100.dat"].offset == entries["voice_jp/000100.dat"].offset
    assert entries["voice_en/000200.dat"].offset != entries["voice_en/000100.dat"].offset


@pytest.mark.parametrize("kind", ["dict", "outputs"])
def test_group_outputs_reads_on_demand(tmp_path, kind):
    inst, fs, _ = _game(tmp_path)
    ctx = modsys.BuildContext(fs, lambda *a: None)
    if kind == "dict":
        ctx.outputs = {}
    ctx.put(f"{ARCHIVE}/a.bin", b"1")
    ctx.put("Start/Start_JP.dat/Texture.dat/x.txf", b"2")
    ctx.put("Script/script.dat", b"3")
    groups = modsys._group_outputs(ctx)
    assert sorted(groups) == [ARCHIVE, "Script/script.dat", "Start/Start_JP.dat"]
    assert dict(groups[ARCHIVE]) == {("a.bin",): b"1"}
    assert dict(groups["Start/Start_JP.dat"]) == {("Texture.dat", "x.txf"): b"2"}
    assert groups["Script/script.dat"].get(()) == b"3" and groups["Script/script.dat"].get(("no",)) is None
    assert len(groups[ARCHIVE]) == 1
    ctx.put(f"{ARCHIVE}/a.bin", b"later")                    # read when asked for, so the newest content
    assert groups[ARCHIVE][("a.bin",)] == b"later"
