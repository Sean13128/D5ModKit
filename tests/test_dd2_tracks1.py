"""DD2TRACKS1: unique DD2 packs through the source-track converter (options dd2_monster_tracks / dd2_humanoid_tracks).

The unit tests need no game data.  The build tests run the real importer (tools/import_game.py dd2) for one unique
monster (Pringer Z) and one unique humanoid (Virunga, row palette 5) and are skipped without a prepared DD2 source
(D5_SOURCE_DIR), the Forge readers (D5_DD2_FORGE) and a Disgaea 5 install with the kit's backups.
"""
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pytest

from d5lib import anm, importcore
from d5lib.importers import _dd2_baseline as base

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import dd2_motion_audit as audit                                   # noqa: E402

# sha256 of the banks the importer wrote before this change (integ-next 17d6777; equal to the installed packs)
OLD_PATH = {
    "DD2_Unique_300": {"anm00676.lzs": "bac3995a77b1c1e0eb97bbde1800b8e9017f0f2f6258b39d9ad90e5d35758dd3",
                       "anm00677.lzs": "a0893c4ac68a57e8363abdb6b161ba4bfab298a66dc05d047ac5986e274be6fc"},
    "DD2_Unique_140": {"anm00416.lzs": "fefbc48d3d4b8dd48c90b0e753f8ee22a79d9fd92ac1316f5ece17622518c304",
                       "anm00417.lzs": "1ba186db5553d47a7cf3e5c2423e16737e488b73414915f95838eda299004dee"},
}
BANKS = "files/Anime/ANM_HI_JP.dat"


def _palette(seed):
    data = bytes((seed + i) % 256 for i in range(1024))
    return anm.Image8(bytes([0, 1, 1, 1]), 256, 1, 1, data)


def _bank(palettes, anims=((1, (0, 8)), (7, (0,)))):
    b = anm.AnmBlock(676)
    b.cells = [anm.Cell(0, 0, 0, 0, 0, 0, 0, 0, 0), anm.Cell(0, 0, 0, 0, 0, 0, 16, 16, 0)]
    b.transforms = [anm.Transform(0, 0, 0, 0, 100, 100, 0)]
    b.pivots = [anm.Pivot(0, 0)]
    for aid, times in anims:
        root = len(b.nodes)
        b.nodes += [anm.Node(0, 0, 0, 0, 0, 0, -1, 0, -1, root + 1)]
        first = len(b.keys)
        b.keys += [anm.Key(t, 0, 1, 0, 0, 0) for t in times]
        b.nodes.append(anm.Node(1, 0, 0, 0, 0, 0, first, len(times), -1, -1))
        b.animations.append(anm.Animation(aid, root))
    b.palette_infos = [anm.PaletteInfo(0, 256, 0) for _ in range(palettes)]
    b.texture_infos = [anm.TextureInfo(0, 16, 16, 8, 16, 16, 0)]
    return anm.AnmFile([b], [anm.Image8(bytes([9, 1, 1, 1]), 16, 16, 1, bytes(256))], [_palette(k * 7) for k in range(palettes)])


def test_options_are_recorded_and_default_on():
    assert {"dd2_monster_tracks", "dd2_humanoid_tracks"} <= set(importcore.RECORDED_OPTIONS["dd2"])


def test_unique_bank_pads_palettes_and_puts_the_row_palette_first():
    bank = _bank(9)
    before = [anm.get_palette(bank, k).copy() for k in range(9)]
    rec = base.unique_track_bank(bank, dict(palette=5, body=140), dict(body_kind="humanoid"))
    assert len(bank.palettes) == len(bank.blocks[0].palette_infos) == base.UNIQUE_PALETTES == 10
    assert np.array_equal(anm.get_palette(bank, 0), before[5])       # the row's palette is the slot the game draws
    assert np.array_equal(anm.get_palette(bank, 5), before[0])
    assert np.array_equal(anm.get_palette(bank, 9), before[0])       # padding = source palettes in order
    assert rec["source_palettes"] == 9 and rec["default_palette"] == 5 and rec["swapped"] == [[0, 5]]
    anm.parse(bank.to_bytes())                                        # still a bank


def test_unique_bank_with_one_palette_and_palette_zero():
    bank = _bank(1)
    first = anm.get_palette(bank, 0).copy()
    rec = base.unique_track_bank(bank, dict(palette=0, body=300), dict(body_kind="monster"))
    assert len(bank.palettes) == 10 and rec["swapped"] == []
    assert all(np.array_equal(anm.get_palette(bank, k), first) for k in range(10))


def test_audit_tells_source_tracks_from_other_trees():
    src = _bank(1, anims=((1, (0, 8)), (7, (0,)), (11, (0, 4, 8))))
    sigs = audit.source_signatures(src)
    same = audit.audit_bank(_bank(10, anims=((1, (0, 8)), (7, (0,)), (11, (0, 4, 8)), (1001, (0,)))), sigs)
    assert (same["source"], same["other"], same["missing"], same["pack_only"]) == (3, 0, 0, 1)
    assert audit.gate(same)[0]
    held = audit.audit_bank(_bank(10, anims=((1, (0, 8)), (7, (0,)), (11, (0,)))), sigs)       # 11 is a held pose
    assert (held["source"], held["other"], held["other_ids"]) == (2, 1, [11])
    assert not audit.gate(held)[0]
    lacking = audit.audit_bank(_bank(10, anims=((1, (0, 8)),)), sigs)
    assert lacking["missing_ids"] == [7, 11] and not audit.gate(lacking)[0]


# ----------------------------------------------------------------------------------------------- real importer runs
def _install():
    """(game folder, kit state folder with the backups) or None; a worktree has no state link, so the kit
    folder inside the game (the installed kit) is tried as well."""
    try:
        from d5lib import modsys, paths
        from d5lib.importers import _dd2_source as sources
        sources.data_dir()
        sources.forge_root()
        game = Path(paths.require_game_dir())
        own = Path(modsys.game_state_dir(str(game), str(ROOT)))
        for state in (own, game / "D5ModKit" / "state" / "games" / own.name):
            if (state / "backups.json").is_file():
                return game, state
    except Exception:                                                # noqa: BLE001
        pass
    return None


def _ready():
    return _install() is not None


needs_source = pytest.mark.skipif(not _ready(), reason="needs a prepared DD2 source, the Forge readers and a kit-managed Disgaea 5")


@pytest.fixture(scope="module")
def builds(tmp_path_factory):
    import import_game
    game, state = _install()
    out = {}
    for name, flags in (("new", []), ("old", ["--no-dd2-monster-tracks", "--no-dd2-humanoid-tracks"])):
        root = tmp_path_factory.mktemp("dd2tracks-" + name)
        os.environ.setdefault("D5_INSTALLED_MODS", str(tmp_path_factory.mktemp("no-installed-mods")))
        import_game.main(["dd2", "--only", ",".join(OLD_PATH), "--out", str(root), "--jobs", "2",
                          "--game-path", str(game), "--state", str(state), *flags])
        out[name] = (root / "dd2/mods", json.loads((root / "dd2/results.json").read_text()))
    return out


@needs_source
def test_options_off_write_the_banks_of_the_old_path(builds):
    mods, results = builds["old"]
    for folder, banks in OLD_PATH.items():
        for name, digest in banks.items():
            assert hashlib.sha256((mods / folder / BANKS / name).read_bytes()).hexdigest() == digest, (folder, name)
        si = json.loads((mods / folder / "mod.json").read_text())["source_import"]
        assert "dd2_tracks" not in si and "shape_changes" not in si
        assert si["importer_options"]["dd2_monster_tracks"] is False and si["importer_options"]["dd2_humanoid_tracks"] is False


@needs_source
def test_options_on_convert_the_source_tracks(builds):
    from d5lib import dd2source
    from d5lib.importers import _dd2_prepare as prep, _dd2_source as sources
    sys.path.insert(0, str(sources.forge_root()))
    from forge import nisfiles
    mods, results = builds["new"]
    assert all(r["built"] and all(r["gates"].values()) for r in results["results"]), results["results"]
    data = sources.data_dir()
    common = base.decode_dd2(nisfiles.expand(prep.archive_member(data, "ANM_HI", "anm00001.lzs")[0]))
    for folder, body_id, shared, row_palette, pages in (("DD2_Unique_300", 300, None, 0, 1), ("DD2_Unique_140", 140, common, 5, 10)):
        phys = base.leases()[folder]["physical"]
        bank = anm.load(mods / folder / BANKS / f"anm{phys:05d}.lzs")
        body = base.decode_dd2(nisfiles.expand(prep.archive_member(data, "ANM_HI", f"anm{body_id:05d}.lzs")[0]))
        sigs = audit.source_signatures(body, shared)
        ids = {a.id for a in bank.blocks[0].animations}
        assert set(sigs) <= ids                                             # every source motion id is in the bank
        row = audit.audit_bank(bank, sigs)
        assert row["source"] == row["total"] and audit.gate(row)[0]         # ... as the source's own track
        assert {1001, 1007} <= ids
        assert len(bank.palettes) == 10 and len(bank.textures) == pages
        # default slot = the row's palette of the source body
        source = base.to_d5_images(base.decode_dd2(nisfiles.expand(prep.archive_member(data, "ANM_HI", f"anm{body_id:05d}.lzs")[0])))
        dd2source.normalize_image_byte_order(source)
        assert np.array_equal(anm.get_palette(bank, 0), anm.get_palette(source, row_palette))
        meta = json.loads((mods / folder / "mod.json").read_text())["source_import"]
        assert meta["dd2_tracks"]["default_palette"] == row_palette
        for k in (0, 1):
            rel = f"Anime/ANM_HI_JP.dat/anm{phys + k:05d}.lzs"
            decl = meta["shape_changes"][rel]
            built = anm.load(mods / folder / "files" / rel)
            assert (decl["textures"], decl["palettes"]) == (len(built.textures), len(built.palettes)) == (pages, 10)
            assert decl["pages"] == [[t.width, t.height] for t in built.textures]
        assert importcore.declared_shapes(mods / folder).keys() == meta["shape_changes"].keys()
        ok, why = importcore.wheel_gate(mods / folder, None, reference={})
        key = "dd2_monster_tracks" if shared is None else "dd2_humanoid_tracks"
        assert meta["importer_options"][key] is True
    # a humanoid keeps the six weapon mount nodes of the shared block
    bank = anm.load(mods / "DD2_Unique_140" / BANKS / "anm00416.lzs")
    assert {11, 12, 13, 14, 15, 16} <= {n.id for n in bank.blocks[0].nodes}


def test_unbound_part_nodes_draw_nothing_and_keep_their_keys():
    bank = _bank(4)
    b = bank.blocks[0]
    first = len(b.keys)
    b.keys += [anm.Key(0, 0, 1, 0, 0, 0), anm.Key(4, 0, 1, 0, 0, 0)]
    b.nodes.append(anm.Node(31, 0x100, 0, 0, 0, 0, first, 2, -1, -1))
    body_keys = [k.cell for k in b.keys[:first]]
    assert base.blank_unbound_parts(bank) == 2
    assert [k.cell for k in b.keys[:first]] == body_keys                    # the body node (id 1) is untouched
    for k in b.keys[first:]:
        assert k.cell and (b.cells[k.cell].w, b.cells[k.cell].h) == (0, 0)  # still a drawn key, of nothing
    assert base.blank_unbound_parts(bank) == 0
