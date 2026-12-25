"""Double-click to start the D5 Mod Kit."""
import os, sys


def _large_cache_off():
    """macOS keeps a freed large buffer inside the process, still counted in its memory footprint, so an install
    started from the window looked several GB bigger than what it held (7.4 GB against under 4 GB; INSTALLMEM1,
    docs/INSTALL_MEMORY.md).  MallocLargeCache=0 switches that off, but it is read when the process starts, hence
    one restart here, before anything else is imported.  This covers every way of starting the window (the Finder
    app, `python D5ModKit.pyw`, the restart after an update), not only Start D5 Mod Kit.command, which exports it.
    A value that is already set is kept; D5_NO_REEXEC=1 turns the restart off.  If the restart cannot be made the
    kit starts as it is."""
    if sys.platform != "darwin" or "MallocLargeCache" in os.environ or os.environ.get("D5_NO_REEXEC"):
        return
    argv = getattr(sys, "orig_argv", None)
    if not argv:
        return
    os.environ["MallocLargeCache"] = "0"
    try:
        os.execv(sys.executable, [sys.executable] + argv[1:])
    except OSError:
        pass


if __name__ == "__main__":
    _large_cache_off()

KIT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, KIT)
try:                                  # an update's files that were in use last time are swapped in first
    from d5lib.updater import apply_pending
    apply_pending(KIT)
except Exception:
    pass
from d5gui.app import main
main()
