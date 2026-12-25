"""Install the enabled mods into the game (the same as the kit's Install button).   python tools/install_mods.py"""
import os
import sys


def _large_cache_off():
    """macOS keeps a freed large buffer inside the process, still counted in its memory footprint, and gives it back
    only when the system is already short.  An install frees hundreds of them (the 400-530 MB resident sprite pack
    is decoded and rebuilt several times, every sprite is read and encoded), so the process looked 5 GB bigger than
    what it held: 7.4 GB after the finalizers with 38 MB of outputs in memory (INSTALLMEM1, 2026-12-19).  The
    setting is read when the process starts, hence one restart, before anything is imported or printed.
    D5_NO_REEXEC=1 turns it off."""
    if sys.platform != "darwin" or "MallocLargeCache" in os.environ or os.environ.get("D5_NO_REEXEC"):
        return
    argv = getattr(sys, "orig_argv", None)
    if not argv:
        return
    os.environ["MallocLargeCache"] = "0"
    os.execv(sys.executable, [sys.executable] + argv[1:])


if __name__ == "__main__":
    _large_cache_off()

KIT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, KIT)
from d5lib import modsys, paths            # noqa: E402
from d5lib.gamefs import GameFS            # noqa: E402

game = paths.require_game_dir()
mods = modsys.ModManager(KIT)
inst = modsys.Installer(game, KIT, log=print)
fs = GameFS(game, backup_resolver=inst.backup_resolver)
en = mods.enabled_mods()
ctx = modsys.build(fs, en, log=print)
inst.install(fs, ctx)
print("done")
