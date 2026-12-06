"""COPYBANK2: Kurtis (D4_Unique_190, 922 -> 586) and Maderas (D1C_Unique_2550, 862 -> 886) sit on art windows released from the
descoped D1C_Unique_3000 / D1C_Unique_2910 (Sean 2026-11-22, Research/class-registry/IMPORT-EXCLUSIONS.json). Data-only checks: the
recorded leases, the released windows, the copy rule for the new bases, and the ownership manifest. No game files needed."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from d5lib import copybank, importcore  # noqa: E402
from d5lib.importers import d1c  # noqa: E402

IMP = ROOT / "d5lib/importers"


def _j(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def test_kurtis_lease_is_moved_everywhere_it_is_recorded():
    leases = _j("d5lib/importers/d4-leases.json")
    c = leases["characters"]["190"]
    assert (c["identity"], c["physical"], c["physical_supersedes"]) == (10230, 586, 922) and "COPYBANK2" in c["physical_why"]
    assert leases["released"]["D4_Unique_190"]["physical"] == 586 and leases["released"]["D4_Unique_190"]["supersedes"] == 922
    assert _j("d5lib/importers/d4-unique-commands.json")["uniques"]["190"]["physical"] == 586
    art = _j("d5lib/data/unique_art_leases.json")
    assert art["leases"]["D4_Unique_190"]["physical"] == 586 and art["leases"]["D4_Unique_190"]["supersedes"] == 922
    # the 934 -> 643 precedent is untouched
    assert leases["characters"]["210"]["physical"] == 643 and leases["characters"]["210"]["physical_supersedes"] == 934


def test_maderas_lease_is_moved_and_the_old_window_is_released():
    ls = d1c.unique_leases()
    assert (ls["2550"]["identity"], ls["2550"]["physical"], ls["2550"]["physical_supersedes"]) == (10030, 886, 862)
    assert (ls["2550"]["help_id"], ls["2550"]["quest_id"], ls["2550"]["quest_slot"]) == (22796, 327, 570)   # unchanged by the move


def test_descoped_packs_release_art_but_keep_their_other_claims():
    ls = d1c.unique_leases()
    for k, was, ident in (("2910", 886, 10110), ("3000", 586, 10760)):
        assert "physical" not in ls[k] and ls[k]["art_released"]["was"] == was and "2026-11-22" in ls[k]["art_released"]["why"]
        assert ls[k]["identity"] == ident and ls[k]["help_id"] and ls[k]["quest_id"] and ls[k]["quest_slot"]
    art = _j("d5lib/data/unique_art_leases.json")
    assert "D1C_Unique_3000" not in art["leases"] and art["released"]["D1C_Unique_3000"]["was"] == 586


def test_no_lease_holds_a_window_that_overlaps_the_new_or_the_freed_numbers():
    owners = {}
    for src, name, claims in importcore.lease_claims():
        for n in claims.get("anm", ()):
            owners.setdefault(int(n), set()).add(name)
    assert owners[586] == {"D4_Unique_190"} and owners[886] == {"D1C_Unique_2550"}
    for n in (587, 588, 10586, 10587):
        assert owners[n] == {"D4_Unique_190"}, n
    for n in (887, 888, 10886, 10887):
        assert owners[n] == {"D1C_Unique_2550"}, n
    freed = (922, 923, 924, 10922, 10923, 862, 863, 864, 10862, 10863, 922 + 10000)
    assert not [n for n in freed if owners.get(n)], {n: owners[n] for n in freed if owners.get(n)}


def test_the_new_bases_bind_the_base_bank_for_a_copy():
    for sprite in (586, 886):
        assert copybank.copy_offset(copybank.bound_bank(sprite)) == 0 and copybank.copy_bank(sprite) == (sprite, sprite)
    # the old numbers are the broken ones: the copy binds the 3-animation stub
    assert copybank.copy_bank(922) == (924, 922) and copybank.copy_bank(862) == (864, 862)


def test_manifest_labels_the_window_with_its_new_holder():
    m = _j("d5lib/data/ownership_manifest.json")["namespaces"]["anm_id"]["bands"]
    band = next(b for b in m if b["start"] == 583)
    assert (band["start"], band["end"]) == (583, 588) and "D4_Unique_190" in band["label"] and "D1C_Unique_3000" not in band["label"]
