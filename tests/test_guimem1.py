"""GUIMEM1: the window sets MallocLargeCache=0 for itself on macOS, however it is started.

The real D5ModKit.pyw is copied next to stub d5lib/d5gui packages, so the test runs the shipped start-up code
without opening a window: the stub main() reports the process's environment and arguments."""
import json
import os
import shutil
import subprocess
import sys

import pytest

KIT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
STUB_MAIN = (
    "import json, os, sys\n"
    "def main():\n"
    "    print(json.dumps({'cache': os.environ.get('MallocLargeCache'), 'argv': sys.argv[1:],\n"
    "                      'pending': os.environ.get('STUB_PENDING_RAN'), 'pid': os.getpid()}))\n")
STUB_UPDATER = (
    "import os\n"
    "def apply_pending(kit):\n"
    "    os.environ['STUB_PENDING_RAN'] = str(int(os.environ.get('STUB_PENDING_RAN', '0')) + 1)\n")


def _start(tmp_path, extra_env=None, args=()):
    home = tmp_path / "kit"
    (home / "d5lib").mkdir(parents=True)
    (home / "d5gui").mkdir()
    shutil.copy(os.path.join(KIT, "D5ModKit.pyw"), home / "D5ModKit.pyw")
    (home / "d5lib" / "__init__.py").write_text("")
    (home / "d5lib" / "updater.py").write_text(STUB_UPDATER)
    (home / "d5gui" / "__init__.py").write_text("")
    (home / "d5gui" / "app.py").write_text(STUB_MAIN)
    env = {k: v for k, v in os.environ.items()
           if k not in ("MallocLargeCache", "D5_NO_REEXEC", "STUB_PENDING_RAN", "PYTHONPATH")}
    env.update(extra_env or {})
    r = subprocess.run([sys.executable, str(home / "D5ModKit.pyw"), *args], env=env, capture_output=True, text=True,
                       timeout=60, cwd=str(tmp_path))
    assert r.returncode == 0, r.stderr
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("{")]
    assert len(lines) == 1, r.stdout          # main() ran once: the restart replaces the process, it does not add one
    return json.loads(lines[0])


mac = pytest.mark.skipif(sys.platform != "darwin", reason="the allocator setting exists on macOS only")


@mac
def test_window_restarts_once_with_the_large_cache_off(tmp_path):
    out = _start(tmp_path, args=("--flag", "a b"))
    assert out["cache"] == "0"
    assert out["argv"] == ["--flag", "a b"]   # arguments survive the restart
    assert out["pending"] == "1"              # the pending-update step runs once, after the restart


@mac
def test_a_value_that_is_already_set_is_kept(tmp_path):
    assert _start(tmp_path, {"MallocLargeCache": "1"})["cache"] == "1"


@mac
def test_no_reexec_switch(tmp_path):
    assert _start(tmp_path, {"D5_NO_REEXEC": "1"})["cache"] is None


def test_other_platforms_are_left_alone(tmp_path):
    if sys.platform == "darwin":
        pytest.skip("covered by the macOS tests")
    assert _start(tmp_path)["cache"] is None


def test_the_restart_comes_before_any_kit_import():
    src = open(os.path.join(KIT, "D5ModKit.pyw"), encoding="utf-8").read()
    assert src.index("_large_cache_off()\n\nKIT") < src.index("from d5lib") < src.index("from d5gui")
