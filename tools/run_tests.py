#!/usr/bin/env python3
"""Run the kit's tests in separate pytest processes, a batch of test files at a time (TESTMEM2).

One pytest process over all of tests/ keeps what every test left behind: it reached 9.9 GB on a 16 GB Mac before
TESTMEM1 and still peaks near 4 GB after it.  Here each batch starts from nothing and gives everything back when it
ends, so the peak is that of the heaviest batch, and a batch that is stopped (out of memory, memory guard) costs one
batch, not the run: its files are then run one per process to name the file that is too big.

    .venv-macos/bin/python tools/run_tests.py                    every tests/test_*.py, 20 files per process
    .venv-macos/bin/python tools/run_tests.py --group drpg       one focused group from tests/groups.txt
    .venv-macos/bin/python tools/run_tests.py tests/test_a.py    named files (or folders)
    .venv-macos/bin/python tools/run_tests.py --group d4 -- -k mount -x      arguments after -- go to pytest

Run what the change touches first (a group or named files); the whole suite is the merge check.  Exit status: 0 when
every batch passed, 1 when a test failed or errored, 2 when a batch was stopped or pytest itself broke.

Where a ``heavy-job`` command is on PATH the run goes through it, so only one memory-heavy job runs on the machine at
a time (--no-lock skips that).  Each batch's full output is kept in the log folder printed at the start.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
TESTS = KIT / "tests"
GROUPS_FILE = TESTS / "groups.txt"
COUNT_RE = re.compile(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed|deselected|warnings?)\b")
NO_TESTS = 5                                                # pytest's exit status for "collected nothing"


def load_groups():
    """group name -> [test file Path], the same reading of tests/groups.txt as tests/conftest.py"""
    groups = {}
    if not GROUPS_FILE.is_file():
        return groups
    for raw in GROUPS_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        name, rest = line.split(":", 1)
        files = []
        for pattern in rest.split():
            files.extend(sorted(p for p in KIT.glob(pattern) if p.is_file()))
        groups[name.strip()] = files
    return groups


def select(args):
    """the test files to run, in pytest's own (sorted) order, each once"""
    chosen = []
    if args.group:
        groups = load_groups()
        for name in args.group:
            if name not in groups:
                sys.exit(f"run_tests: no group {name!r} in {GROUPS_FILE.name} (have: {', '.join(sorted(groups))})")
            chosen.extend(groups[name])
    for raw in args.paths:
        p = Path(raw)
        p = p if p.is_absolute() else (Path.cwd() / p)
        if p.is_dir():
            chosen.extend(sorted(p.rglob("test_*.py")))
        elif p.is_file():
            chosen.append(p)
        else:
            sys.exit(f"run_tests: no such test file or folder: {raw}")
    if not args.group and not args.paths:
        chosen = sorted(TESTS.rglob("test_*.py"))
    seen, files = set(), []
    for p in chosen:
        p = p.resolve()
        if p not in seen:
            seen.add(p)
            files.append(p)
    return files


def run_batch(files, pytest_args, log_path):
    """one pytest process over `files` -> (exit status, peak resident MB or 0, seconds, output text)"""
    cmd = [sys.executable, "-m", "pytest", *[os.path.relpath(f, KIT) for f in files],
           "-q", "-rfE", "-p", "no:cacheprovider", *pytest_args]
    env = dict(os.environ)
    if sys.platform == "darwin":
        env.setdefault("MallocLargeCache", "0")             # TESTMEM1: set here, tests/conftest.py need not restart
    started = time.time()
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(cmd, cwd=KIT, env=env, stdout=log, stderr=subprocess.STDOUT)
        peak_mb = 0
        if hasattr(os, "wait4"):
            _, status, usage = os.wait4(proc.pid, 0)
            proc.returncode = os.waitstatus_to_exitcode(status)
            peak = usage.ru_maxrss                          # bytes on macOS, kilobytes on Linux
            peak_mb = peak // (1 << 20) if sys.platform == "darwin" else peak // 1024
        else:
            proc.wait()
    text = Path(log_path).read_text(encoding="utf-8", errors="replace")
    return proc.returncode, peak_mb, time.time() - started, text


def read_counts(text):
    """pytest's last summary line -> {'passed': n, 'failed': n, ...}"""
    for line in reversed(text.splitlines()):
        found = COUNT_RE.findall(line)
        if found and " in " in line:
            return {("errors" if k.startswith("error") else "warnings" if k.startswith("warning") else k): int(n)
                    for n, k in found}
    return {}


def bad_tests(text):
    return [line.strip() for line in text.splitlines() if line.startswith(("FAILED ", "ERROR "))]


def under_heavy_job(args):
    """go through ``heavy-job`` (one memory-heavy job at a time on this machine) when there is one"""
    if args.no_lock or args.list or os.environ.get("HEAVY_JOB_HELD"):
        return
    exe = shutil.which("heavy-job")
    if exe:
        sys.stdout.flush()
        os.execv(exe, [exe, "--name", "D5 Mod Kit tests", "--", sys.executable, *sys.argv])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 epilog="Arguments after -- are passed to pytest.")
    ap.add_argument("paths", nargs="*", help="test files or folders (default: every tests/test_*.py)")
    ap.add_argument("--group", "-g", action="append", help="a group from tests/groups.txt; may be repeated")
    ap.add_argument("--batch-files", type=int, default=20, metavar="N",
                    help="test files per pytest process (default 20; 1 = a process per file)")
    ap.add_argument("--logs", metavar="DIR", help="folder for each batch's output (default: a new temporary folder)")
    ap.add_argument("--list", action="store_true", help="print the batches and stop")
    ap.add_argument("--no-lock", action="store_true", help="do not go through heavy-job")
    argv = list(sys.argv[1:] if argv is None else argv)
    pytest_args = []
    if "--" in argv:
        cut = argv.index("--")
        argv, pytest_args = argv[:cut], argv[cut + 1:]
    args = ap.parse_args(argv)
    if args.batch_files < 1:
        ap.error("--batch-files must be 1 or more")

    files = select(args)
    if not files:
        sys.exit("run_tests: no test files selected")
    batches = [files[i:i + args.batch_files] for i in range(0, len(files), args.batch_files)]
    if args.list:
        for n, batch in enumerate(batches, 1):
            print(f"batch {n}/{len(batches)}: " + " ".join(os.path.relpath(f, KIT) for f in batch))
        return 0
    under_heavy_job(args)

    logs = Path(args.logs) if args.logs else Path(tempfile.mkdtemp(prefix="d5-tests-"))
    logs.mkdir(parents=True, exist_ok=True)
    print(f"run_tests: {len(files)} test files in {len(batches)} batches of up to {args.batch_files}; logs in {logs}",
          flush=True)

    totals, bad, stopped, broken = {}, [], [], []
    peak_all, started = 0, time.time()
    stop_early = any(a == "-x" or a == "--exitfirst" or a.startswith("--maxfail") for a in pytest_args)
    queue = [(f"{n}/{len(batches)}", batch) for n, batch in enumerate(batches, 1)]
    step = 0
    while queue:
        label, batch = queue.pop(0)
        step += 1
        rc, peak_mb, secs, text = run_batch(batch, pytest_args, logs / f"batch-{step:03d}.log")
        peak_all = max(peak_all, peak_mb)
        names = os.path.relpath(batch[0], KIT) + (f" .. {batch[-1].name}" if len(batch) > 1 else "")
        counts = read_counts(text)
        if rc < 0:                                          # stopped by a signal: out of memory or the memory guard
            if len(batch) > 1 and len(stopped) < 2:
                print(f"batch {label}: STOPPED by signal {-rc} at {peak_mb} MB after {secs:.0f} s ({names}); "
                      f"running its {len(batch)} files one per process", flush=True)
                queue[0:0] = [(f"{label} file {i}/{len(batch)}", [f]) for i, f in enumerate(batch, 1)]
            else:
                stopped.append(os.path.relpath(batch[0], KIT) if len(batch) == 1 else names)
                print(f"batch {label}: STOPPED by signal {-rc} at {peak_mb} MB after {secs:.0f} s ({names})",
                      flush=True)
                if len(stopped) >= 2:                       # twice on its own: the machine is short, stop here
                    left = sum(len(b) for _, b in queue)
                    print(f"run_tests: two runs were stopped; not starting the {left} files left", flush=True)
                    queue.clear()
            continue
        for k, v in counts.items():
            totals[k] = totals.get(k, 0) + v
        found = bad_tests(text)
        bad.extend(found)
        if rc not in (0, 1, NO_TESTS):
            broken.append(f"{names} (pytest exit {rc}, see {logs / f'batch-{step:03d}.log'})")
        summary = ", ".join(f"{v} {k}" for k, v in counts.items() if k != "warnings") or (
            "no tests" if rc == NO_TESTS else f"pytest exit {rc}")
        print(f"batch {label}: {summary}; {secs:.0f} s, peak {peak_mb} MB ({names})", flush=True)
        for line in found:
            print("    " + line, flush=True)
        if stop_early and rc not in (0, NO_TESTS):
            queue.clear()

    order = ("passed", "failed", "errors", "skipped", "xfailed", "xpassed", "deselected")
    line = ", ".join(f"{totals[k]} {k}" for k in order if totals.get(k)) or "nothing ran"
    print(f"run_tests: {line}; {time.time() - started:.0f} s, peak {peak_all} MB in one process", flush=True)
    for what, rows in (("stopped before finishing (not rerun: see the memory guard log)", stopped),
                       ("pytest did not finish", broken)):
        if rows:
            print(f"run_tests: {what}:")
            for row in rows:
                print("    " + row)
    if bad:
        print(f"run_tests: {len(bad)} failed or errored:")
        for row in bad:
            print("    " + row)
    if stopped or broken:
        return 2
    return 1 if bad or totals.get("failed") or totals.get("errors") else 0


if __name__ == "__main__":
    sys.exit(main())
