"""Test-suite bootstrap.

The only job here is to defuse a Unicorn/Darwin crash that happens before any
test body runs: unicorn 2.1.4 reads CTR_EL0 when its
``sysctlbyname("hw.cachelinesize")`` probe fails, and Darwin raises SIGILL for
that instruction, killing the process inside ``Uc().mem_map()``.  See
tests/unicorn_darwin_shim.py and Subprojects/Engine-Extensions/SIGILL-REPORT.md.
"""
import os
import sys


def _restart_with_large_cache_off(config):
    """TESTMEM1: restart the run once with ``MallocLargeCache=0`` on macOS.

    macOS keeps a freed large buffer inside the process, still counted in its memory footprint, and hands it back
    only when the system is already short.  The suite frees many such buffers (an 800 MB resident pack decoded
    several times, an emulator image per rig), so one run climbed to 9.9 GB on a 16 GB machine and was stopped by the
    memory guard.  With the cache off a freed buffer returns at once: tests/test_outfitown2.py peaks at 2.8 GB instead
    of 5.1 GB and ends at 0.4 GB instead of 4.4 GB, in the same time.  The setting is read when the process starts,
    hence the restart (before collection; pytest's output capture is undone first so the new process writes to the
    real terminal).  ``D5_TEST_NO_REEXEC=1`` turns it off.  ``python -m unittest`` runs are not covered: set
    ``MallocLargeCache=0`` in the environment for those."""
    if sys.platform != "darwin" or "MallocLargeCache" in os.environ or os.environ.get("D5_TEST_NO_REEXEC"):
        return
    argv = getattr(sys, "orig_argv", None)
    if not argv or hasattr(config, "workerinput"):               # an xdist worker inherits its controller's setting
        return
    capman = config.pluginmanager.getplugin("capturemanager")
    if capman is not None:
        capman.stop_global_capturing()
    os.environ["MallocLargeCache"] = "0"
    sys.stdout.flush()
    sys.stderr.flush()
    os.execv(sys.executable, [sys.executable] + argv[1:])


sys.path.insert(0, os.path.dirname(__file__))

pytest_plugins = ('drpg_text_stub',)    # TEXTHASH-DRPG: DRPG data text is hashes; tests resolve them against a stub pool

import unicorn_darwin_shim  # noqa: E402

SHIM_ACTIVE = unicorn_darwin_shim.install()


def pytest_sessionstart(session):
    """Re-take SIGILL: pytest enables faulthandler, which installs its own."""
    global SHIM_ACTIVE
    SHIM_ACTIVE = unicorn_darwin_shim.install(force=True)


import pytest  # noqa: E402

# ---------------------------------------------------------------------------------------- focused groups (SCOPECHECK1)
# tests/groups.txt maps each importer area to its test files; the group names become pytest markers so a lane runs
# only what changed:  python tools/run_tests.py --group drpg   (full suite stays at merge: python tools/run_tests.py,
# which runs tests/ a batch of files per process; TESTMEM2).
from pathlib import Path  # noqa: E402

GROUPS_FILE = Path(__file__).resolve().parent / "groups.txt"


def _load_groups():
    """group name -> [test file Path] from tests/groups.txt (glob patterns relative to the kit root)."""
    groups = {}
    if not GROUPS_FILE.is_file():
        return groups
    kit = GROUPS_FILE.parent.parent
    for raw in GROUPS_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" not in line:
            raise pytest.UsageError(f"{GROUPS_FILE.name}: expected 'group: files...', got {raw!r}")
        name, rest = line.split(":", 1)
        name = name.strip()
        files = []
        for pattern in rest.split():
            matched = sorted(p for p in kit.glob(pattern) if p.is_file())
            if not matched:
                raise pytest.UsageError(f"{GROUPS_FILE.name}: group {name!r} pattern {pattern!r} matches no test file")
            files.extend(matched)
        groups[name] = files
    return groups


def pytest_configure(config):
    _restart_with_large_cache_off(config)       # TESTMEM1, first: it replaces this process (one hook: a second
    for name in _load_groups():                 # pytest_configure in this file would silently replace this one)
        config.addinivalue_line("markers", f"{name}: focused importer test group from tests/groups.txt")


def pytest_collection_modifyitems(config, items):
    by_file = {}
    for name, files in _load_groups().items():
        for f in files:
            by_file.setdefault(f.resolve(), []).append(name)
    if not by_file:
        return
    for item in items:
        p = Path(str(getattr(item, "path", item.fspath))).resolve()
        for name in by_file.get(p, ()):
            item.add_marker(getattr(pytest.mark, name))


def _footprint():
    """this process's memory footprint in bytes (macOS; 0 elsewhere)"""
    if sys.platform != "darwin":
        return 0
    import ctypes
    global _PROC
    try:
        if _PROC is None:
            _PROC = ctypes.CDLL("/usr/lib/libproc.dylib")
        info = (ctypes.c_uint64 * 64)()                              # rusage_info_v2: 16-byte uuid, then u64 fields
        if _PROC.proc_pid_rusage(os.getpid(), 2, ctypes.byref(info)):
            return 0
        return info[9]                                               # ri_phys_footprint
    except Exception:                                                # noqa: BLE001
        return 0


_PROC = None
_COLLECT_OVER = 128 << 20


def _thaw_and_collect():
    import gc
    gc.unfreeze()
    gc.collect()


@pytest.fixture(autouse=True)
def _collect_after_heavy_test():
    """TESTMEM1: an emulator rig is a reference cycle (~340 MB) that only a full collector pass frees, and those
    passes are rare once the kit has frozen and thawed millions of script objects.  Collect after a test that left
    the process more than 128 MB larger; the check itself costs microseconds."""
    before = _footprint()
    yield
    if before and _footprint() - before > _COLLECT_OVER:
        _thaw_and_collect()


@pytest.fixture(autouse=True, scope="class")
def _drop_class_fixtures(request):
    """TESTMEM1: what ``setUpClass`` stores on a test class (a parsed source game, an open pack: up to 1 GB) stayed
    for the rest of the run, because the class does.  Remove it when the class is done."""
    cls = request.cls
    before = set(vars(cls)) if cls is not None else ()
    yield
    if cls is not None:
        for name in set(vars(cls)) - before:
            try:
                delattr(cls, name)
            except Exception:                                        # noqa: BLE001
                pass


@pytest.fixture(autouse=True, scope="module")
def _collect_after_module():
    """TESTMEM1: the kit freezes the collector's generations when it parses the vanilla scripts
    (d5lib.skills.vanilla_scripts), which also froze every dead reference cycle of the tests run so far, so no later
    pass freed them.  Thaw and collect once per test module."""
    yield
    _thaw_and_collect()


_D4_DIAGNOSTIC = ("/Volumes/Data/Projects/D5/Disgaea Source/Disgaea 4 Complete+ (Steam 1233880)/"
                  "Disgaea 4 Complete+")
_STATE = {"real_resolver": False}


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    """``test_d4sourceprep`` tests the prepared-folder resolver itself and never gets the diagnostic fallback."""
    _STATE["real_resolver"] = item.module.__name__.endswith("test_d4sourceprep")


def _install_d4_fallback():
    """The D4 importer reads the verified prepared source folder (SOURCEPREP4-D4).  Tests that predate it and only
    need *a* D4 table set get this machine's own D4 copy through the explicit diagnostic route when no prepared
    folder resolves (module-scoped fixtures included); without that copy they fail as the resolver says."""
    from pathlib import Path
    from d5lib import sourcefolder
    from d5lib.importers import _d4_source
    real = _d4_source._prepared

    def prepared():
        if not _STATE["real_resolver"] and Path(_D4_DIAGNOSTIC).is_dir():
            try:
                present = (sourcefolder.source_dir() / "manifest.json").is_file()
            except Exception:                                     # noqa: BLE001
                present = False
            if not present:
                return _d4_source._explicit(Path(_D4_DIAGNOSTIC))
        return real()
    _d4_source._prepared = prepared


_install_d4_fallback()
