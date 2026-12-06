"""SNDREC1: the `sndrec` recorder log (d5ctl.inc.c).  The real rec_sound_mgr source is cut out of the runtime and
compiled on the host against a fake SE manager with known slots; the file it writes is decoded here.  Each PASS has a
negative control that must fail.  Live behaviour (the game's own table) is a live matter."""
import struct
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parent.parent
CTL = KIT / "d5lib" / "native" / "d5ctl.inc.c"
STUB = KIT / "tests" / "sndrec_stub"


def src_of(text=None):
    text = text or CTL.read_text()
    a = text.index("/* SNDREC1 begin")
    b = text.index("/* SNDREC1 end */")
    return text[a:b]


def run(tmp, src, *args):
    pytest.importorskip("ziglang")
    (tmp / "snd.inc.c").write_text(src)
    exe = tmp / "driver"
    subprocess.run([sys.executable, "-m", "ziglang", "cc", "-w", "-I", str(tmp), "-o", str(exe),
                    str(STUB / "driver.c")], check=True)
    out = tmp / "sndlog.bin"
    subprocess.run([str(exe), str(out), *args], check=True)
    return out.read_bytes()


def parse(b):
    recs, i = [], 0
    while i < len(b):
        assert b[i:i + 4] == b"SND1"
        tick, n = struct.unpack_from("<iH", b, i + 4)
        i += 10
        rows = []
        for _ in range(n):
            slot, id_, vol, mode, state = struct.unpack_from("<BIfBB", b, i)
            rows.append((slot, id_, round(vol, 3), mode, state))
            i += 11
        recs.append((tick, rows))
    return recs


def test_record_format_and_filter(tmp_path):
    recs = parse(run(tmp_path, src_of()))
    assert recs[0] == (5, [(0, 2046, 1.0, 0, 2), (3, 2082, 0.5, 0, 1), (126, 30, 0.25, 1, 2)])
    assert recs[1] == (6, [])                                   # no manager: an empty record, not a missing frame
    assert all(r[1] < 0x10000 for _t, rows in recs for r in rows)   # the id < 0x10000 filter dropped slot 7


def test_off_writes_nothing(tmp_path):
    assert run(tmp_path, src_of(), "off") == b""                # with sndrec off the recorder never calls it


def test_negative_control_filter_removed(tmp_path):
    recs = parse(run(tmp_path, src_of().replace("if (id >= 0x10000) continue;", "")))
    assert any(r[0] == 7 for r in recs[0][1])                   # the stale slot leaks: the filter test above must fail


def test_negative_control_wrong_offset(tmp_path):
    recs = parse(run(tmp_path, src_of().replace("*(unsigned int *)(s + 0x24)", "*(unsigned int *)(s + 0x20)")))
    assert recs[0][1][0][4] != 2                                # a wrong state offset changes the rows


def test_wired_into_the_runtime():
    ctl = CTL.read_text()
    assert ctl.count("rec_sound(tick);") == 1 and "if (tick < g_rec_max) { rec_telemetry(tick); rec_sound(tick); }" in ctl
    assert "sndlog.bin" in ctl and "fclose(g_rec_snd)" in ctl
    assert ctl.count("if (g_rec_snd) { fclose(g_rec_snd); g_rec_snd = NULL; }") == 2    # rec_finish + restart
    cmd = ctl.split('!strcmp(c, "sndrec")')[1][:700]
    assert "SNDREC_AVAILABLE" in cmd and "not available on this build" in cmd and "g_snd_rec = 1" in cmd and "g_snd_rec = 0" in cmd
    guard = ctl.split("static int g_snd_rec;")[1].split("#else")[0]
    assert "#if defined(D5_BUILD_9460A6411699)" in guard and "VA_SND_SE_MGR" in guard
    assert "#define SNDREC_AVAILABLE 0" in ctl.split("#else")[1]            # another build: not available
    assert "g_snd_rec && SNDREC_AVAILABLE" in ctl                           # the file opens only when on and available


def test_core_builds_with_it():
    pytest.importorskip("ziglang")
    from d5lib import runtime
    assert runtime.build_core(log=lambda _m: None)[:2] == b"MZ"
