"""SAVEALLOW1: the harness command `save_allow Save_0NN` (d5ctl.inc.c).  The real guard source (hkCreateFileA/W,
save_allow_ok, save_allow_name_ok) is cut out of the runtime and compiled on the host against tiny Win32 shims;
what it does with write opens is read from its output.  Every PASS has a BLOCK twin that must stay a BLOCK, so the
test fails if the guard is loosened.  What the game does with the allowed file is a live matter (SYSPROOF3)."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parent.parent
CTL = KIT / "d5lib" / "native" / "d5ctl.inc.c"
STUB = KIT / "tests" / "saveallow_stub"


def guard_source(text=None):
    text = text or CTL.read_text()
    a = text.index("typedef HANDLE(WINAPI *CreateFileA_t)")
    a2 = text.index("static int is_save_path_a")
    b = text.index("/* ---", a2)                       # the skit fast-forward block sits between the two parts
    c = text.index("static wchar_t g_save_src")
    d = text.index("static BOOL WINAPI hkDeleteFileA")
    return text[a:b] + text[c:d]


def run_driver(tmp, src):
    pytest.importorskip("ziglang")
    (tmp / "guard.inc.c").write_text(src)
    exe = tmp / "driver"
    subprocess.run([sys.executable, "-m", "ziglang", "cc", "-w", "-I", str(tmp), "-o", str(exe),
                    str(STUB / "driver.c")], check=True)
    return subprocess.run([str(exe)], capture_output=True, text=True, check=True).stdout


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    return run_driver(tmp_path_factory.mktemp("sa"), guard_source())


def verdicts(out, tag):
    return {(m.group(1), m.group(2)): m.group(3)
            for m in re.finditer(rf"^{re.escape(tag)} ([AW]) (\S+) -> (PASS|BLOCK)$", out, re.M)}


def test_default_blocks_every_save_write(out):
    v = verdicts(out, "default")
    assert v and set(v.values()) == {"BLOCK"}


def test_reads_are_never_touched(out):
    assert set(verdicts(out, "default-read").values()) == {"PASS"}


def test_allowed_slot_passes_only_that_exact_file(out):
    v = verdicts(out, "allow15")
    for api in "AW":
        assert v[(api, r"C:\Game\SaveData/Save_015.sav")] == "PASS"
        assert v[(api, r"C:\Game\SaveData/Save_016.sav")] == "BLOCK"       # another free slot: refused
        assert v[(api, r"C:\Game\SaveData/Save_002.sav")] == "BLOCK"       # the known-bad save: refused
        assert v[(api, r"C:\Game\config.ini")] == "BLOCK"                  # option files: refused
        assert v[(api, r"C:\Game\SaveData/Save_015.sav.tmp")] == "BLOCK"   # not the exact name
        assert v[(api, r"C:\Game\SaveData/x/Save_015.sav")] == "BLOCK"     # not directly in SaveData
    assert verdicts(out, "allow15-append")[("W", r"C:\Game\SaveData/Save_015.sav")] == "PASS"


def test_a_slot_outside_the_range_stays_refused_even_if_set(out):
    assert set(verdicts(out, "buffer002").values()) == {"BLOCK"}       # Save_002 refused even with it in the buffer


def test_cleared_blocks_again(out):
    assert set(verdicts(out, "cleared").values()) == {"BLOCK"}


def test_name_check(out):
    line = [ln for ln in out.splitlines() if ln.startswith("names:")][0]
    got = dict(p.split("=") for p in line[len("names:"):].split())
    yes = {"Save_010", "Save_019", "Save_015"}
    for n, r in got.items():
        assert (r == "1") == (n in yes), (n, r)
    assert len(got) >= 11


def test_loosened_guard_fails_the_test(tmp_path):
    """negative control: make the exact-name compare accept any Save_0xx and the allow15 test must fail"""
    src = guard_source().replace("return !_wcsicmp(n, want);", "return 1;")
    loose = run_driver(tmp_path, src)
    v = verdicts(loose, "allow15")
    assert v[("W", r"C:\Game\SaveData/Save_016.sav")] == "PASS"        # the loosened guard leaks ...
    assert v[("W", r"C:\Game\SaveData/Save_002.sav")] == "PASS"        # ... including the known-bad slot


def test_name_check_negative_control(tmp_path):
    src = guard_source().replace('n[7] >= \'0\' && n[7] <= \'9\' && !n[8]', "1")
    out = run_driver(tmp_path, src)
    line = [ln for ln in out.splitlines() if ln.startswith("names:")][0]
    assert "Save_020=1" in line or "Save_01x=1" in line                 # loosened: more names pass


def test_wired_into_the_runtime():
    ctl = CTL.read_text()
    assert '!strcmp(c, "save_allow")' in ctl
    cmd = ctl.split('!strcmp(c, "save_allow")')[1][:1200]
    assert "save_allow_name_ok(nm)" in cmd and "Save_010 .. Save_019" in cmd
    assert 'logf_("ctl: save allowed (%s)"' in ctl and 'logf_("ctl: save allowed (%ls)"' in ctl
    assert ctl.count("save blocked") == 2                              # the refusal and its log line stay
    assert "static wchar_t g_save_allow[16];" in ctl                   # zero at load: cleared at every boot
    assert "g_save_allow[0] = 0;" in cmd                               # `save_allow` alone clears
    assert "DeleteFile" not in guard_source().split("save_allow_ok")[1].split("hkCreateFileA")[0]


def test_core_builds_with_it():
    pytest.importorskip("ziglang")
    from d5lib import runtime
    assert runtime.build_core(log=lambda _m: None)[:2] == b"MZ"
