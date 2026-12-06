"""D1CSPECFX1 (real-bytes tests): op 24 tint byte order, the layer -> tint rule at an effect spawn, signed effect speed
(backwards play) and the baked reverse model, on the real D1C bytes (Robo Attack 2002201, Hero Slash 2002601).

Needs the private D1C source and the project's D5 Steam copy; skipped elsewhere."""
import os
import sys
from pathlib import Path

import numpy as np
import pytest

KIT = Path(__file__).resolve().parents[1]
PROJECT = Path(os.environ.get("D5_PROJECT", "/Volumes/Data/Projects/D5"))
sys.path.insert(0, str(KIT))
sys.path.insert(0, str(PROJECT))

from d5lib import d1ceffects, d1cscene  # noqa: E402

ROMFS = PROJECT / "Disgaea Source/Disgaea 1 Complete Switch (01004B100AF18000)/extracted/romfs/data"
STEAM = PROJECT / "Disgaea Source/Disgaea 5 Complete (Steam 803600)"
pytestmark = pytest.mark.skipif(not (ROMFS / "script.dat").is_file(), reason="private D1C source not present")


def script():
    return d1cscene.Script((ROMFS / "script.dat").read_bytes())


def lower_with_probe(root, frames):
    """Lowering with an effects table whose callable records (effect, group tint at the spawn, reversed, speed)"""
    seen = []

    def lookup(src):
        def make(e, low):
            lay = e.fields["layer"]
            g = lay - 100 if lay >= 100 else lay
            seen.append((src, low.group_tint.get(g), d1cscene.effect_reversed(e.fields), e.fields["speed"]))
            return {"d5": 11000 + src, "frames": frames}
        return make

    run = d1cscene.Run(script(), root, quadrant=1)
    low = d1cscene.Lowering({}, {}, effects={k: lookup(k) for k in range(300)}).run(run)
    return low, seen


def test_robo_attack_tint_bytes_are_red_heavy_rgb():
    """event 2002201 op 24: bytes f4 64 64 46 = R 244 %, G 100 %, B 100 %, A 70 %"""
    low, seen = lower_with_probe(2002201, 75)
    assert low.group_tint[2] == (2.44, 1.0, 1.0, 0.7)
    spawns = [s for s in seen if s[0] == 27]
    assert spawns and all(s[1] == (2.44, 1.0, 1.0, 0.7) and not s[2] for s in spawns)


def test_negative_control_old_byte_order_is_blue():
    raw = bytes.fromhex("0000f4646446000000000000")
    old = (raw[4] / 100.0, raw[3] / 100.0, raw[2] / 100.0, raw[5] / 100.0)
    assert old == (1.0, 1.0, 2.44, 0.7) and old != (2.44, 1.0, 1.0, 0.7)


def test_hero_slash_effect_21_is_carried_with_positive_speed():
    """effect 21: size 100, speed 0xffc4 (-60): carried at |speed| 600, reversed"""
    low, seen = lower_with_probe(2002601, 66)
    fx21 = [s for s in seen if s[0] == 21]
    assert fx21 and all(s[2] and s[3] == 0xFFC4 for s in fx21)
    shows = [a for _t, c, a, _w in low.out if c == 0x3C10]
    assert any(a[5] == 1000 and a[6] == 600 for a in shows)


@pytest.mark.skipif(not STEAM.is_dir(), reason="D5 Steam copy not present")
def test_reverse_model_plays_the_effect_backwards():
    """baked model frame f equals the effect's own pose at max_frame - f (part 1, the big-scale one)"""
    from d5lib import fxanim, gamefs, skills
    from Tools.source_readers.d1c import container
    recs = d1ceffects.records(container.start_dat().bytes(33))
    eff = d1ceffects.Effect.parse(recs[21])
    fs = gamefs.GameFS(str(STEAM))
    members = skills.effect_members(fs.read)
    base = lambda: skills.load_effect(fs.read, 1200, members)
    rev = fxanim.read(d1ceffects.to_d5(eff, base(), reverse=True))
    fwd = fxanim.read(d1ceffects.to_d5(eff, base()))
    top = int(eff.max_frame)
    for f in (0, 10, 33, 50, 60):
        want = {i: (np.asarray(sc), al) for i, _m, _p, _r, sc, al in eff.pose(float(top - f))}
        got = rev.values(1, f)
        assert np.allclose(got[6:9], want[1][0], atol=1e-3) and abs(got[9] - want[1][1]) < 1e-3
    assert not np.allclose(fwd.values(1, 10)[6:9], rev.values(1, 10)[6:9])


def test_group_colour_is_stored_blue_first():
    """effect 146's stored (255, 62, 62) group bytes are a blue-heavy colour"""
    from Tools.source_readers.d1c import container
    recs = d1ceffects.records(container.start_dat().bytes(33))
    eff = d1ceffects.Effect.parse(recs[146])
    colours = {g.rgba[:3] for m in eff.meshes for g in m.groups}
    assert (62, 62, 255) in colours and (255, 62, 62) not in colours
