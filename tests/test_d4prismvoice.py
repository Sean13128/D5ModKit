"""SRCVOICE-D4PRISM1: Prism Ranger rank voices 9200-9204 are leased to D4_Class_1220 in importcore.lease_claims."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from d5lib import importcore as ic            # noqa: E402
from d5lib.importers import d4                # noqa: E402

IDS = [9200, 9201, 9202, 9203, 9204]


class NoGame(ic.UsedIds):
    def vanilla(self):
        return {}, set()

    def vanilla_ids(self, kind):
        return {}


def voice_mod(root, name, ids):
    mod = Path(root) / name
    (mod / "patches/voices").mkdir(parents=True, exist_ok=True)
    (mod / "mod.json").write_text('{"name": "%s"}' % name)
    (mod / "patches/voices/voices.json").write_text(json.dumps({"voices": {str(i): {"lines": []} for i in ids}}))
    return mod


def test_leased_to_the_class_owner_and_importer_uses_the_record():
    got = [(s, o, c) for s, o, c in ic.lease_claims() if s == "d4-rank-voice"]
    assert got == [("d4-rank-voice", "D4_Class_1220", {"voice": set(IDS)})]
    assert d4.RANK_VOICE_CLASSES == {1220: {r: IDS[r - 1] for r in range(1, 6)}}


def test_no_other_recorded_lease_or_pack_holds_them():
    other = {o for _s, o, c in ic.lease_claims() if set(c.get("voice", ())) & set(IDS)}
    assert other == {"D4_Class_1220"}


def test_gate_accepts_owner_and_rejects_every_competing_claim(tmp_path):
    used = NoGame("g", "s", [])
    ok, why = used.check(voice_mod(tmp_path, "D4_Class_1220", IDS))
    assert ok, why
    for i in IDS:
        for name in ("D4_Unique_9999", "DRPG_Rival", "Some_Pack"):
            ok, why = used.check(voice_mod(tmp_path, name, [i]))
            assert not ok and "lease d4-rank-voice:D4_Class_1220" in why and f"voice {i}" in why, (name, i, why)
