"""The kit names what changed since the last install, and a file whose time moved with the same content is not a
change (d5lib.installcheck, d5gui.workspace.install_state)."""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from d5lib import installcheck, modsys
from d5gui import workspace
from d5gui.workspace import Workspace


def _write(path, data, mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    if mtime is not None:
        os.utime(path, ns=(mtime, mtime))


class Kit:
    """a kit folder with two mods, and a workspace stand-in that runs the real install-state code on it"""

    def __init__(self, root):
        self.root = root
        self.kit = os.path.join(root, "kit")
        self.state = os.path.join(root, "state")
        _write(os.path.join(self.kit, "d5lib", "code.py"), b"x = 1\n")
        self.mods = []
        for mid in ("A", "B"):
            folder = os.path.join(self.kit, "mods", mid)
            _write(os.path.join(folder, "mod.json"), b"{}")
            _write(os.path.join(folder, "patches", "db", "char.dat.json"), b'{"added": []}')
            self.mods.append(SimpleNamespace(id=mid, name=f"Mod {mid}", folder=folder))
        self.info = {}
        self.logs = []
        installer = SimpleNamespace(game_state=self.state, modified_archives=lambda: ["EXE/disgaea5.exe"],
                                    installed_info=lambda: dict(self.info),
                                    set_installed=lambda info: self.info.clear() or self.info.update(info or {}))
        ws = SimpleNamespace(installer=installer, _sig_cache=None, _diff_cache=None, pending_changes=None,
                             log=self.logs.append,
                             mods=SimpleNamespace(mods_dir=os.path.join(self.kit, "mods"),
                                                  profile=SimpleNamespace(id="p", name="P"),
                                                  enabled_mods=lambda: list(self.mods),
                                                  load_order=lambda: [m.id for m in self.mods]))
        for name in ("mods_signature", "_manifest", "_store_manifest", "changes_since_install", "install_state",
                     "describe_changes", "mark_installed"):
            setattr(ws, name, getattr(Workspace, name).__get__(ws))
        self.ws = ws

    def path(self, mod, rel):
        return os.path.join(self.kit, "mods", mod, *rel.split("/"))

    def state_now(self):
        self.ws._sig_cache = None                    # as after SIG_MAX_AGE: the files are read again
        return self.ws.install_state()


class InstallCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.k = Kit(self.tmp.name)
        p = patch.object(workspace, "KIT_DIR", self.k.kit)
        p.start()
        self.addCleanup(p.stop)
        self.k.ws.mark_installed()

    def test_ready_after_install(self):
        self.assertEqual(self.k.state_now(), "ready")
        self.assertTrue(os.path.exists(os.path.join(self.k.state, installcheck.FILE)))

    def test_changed_file_is_named(self):
        _write(self.k.path("B", "patches/db/char.dat.json"), b'{"added": [1]}')
        self.assertEqual(self.k.state_now(), "pending")
        self.assertEqual(self.k.ws.pending_changes, [("B/patches/db/char.dat.json", "changed")])
        self.assertEqual(self.k.ws.describe_changes(self.k.ws.pending_changes),
                         "Mod B: patches/db/char.dat.json (changed)")

    def test_added_and_removed_files_are_named(self):
        _write(self.k.path("A", "patches/skills/skills.json"), b"{}")
        os.remove(self.k.path("B", "patches/db/char.dat.json"))
        self.assertEqual(self.k.state_now(), "pending")
        self.assertEqual(sorted(self.k.ws.pending_changes),
                         [("A/patches/skills/skills.json", "added"), ("B/patches/db/char.dat.json", "removed")])

    def test_same_content_new_time_is_not_a_change(self):
        p = self.k.path("B", "patches/db/char.dat.json")
        st = os.stat(p)
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        before = self.k.info["signature"]
        self.assertEqual(self.k.state_now(), "ready")
        self.assertNotEqual(self.k.info["signature"], before)        # the install took the new time
        self.assertTrue(any("same content" in line for line in self.k.logs))
        self.k.logs.clear()
        self.assertEqual(self.k.state_now(), "ready")                # and it is not read or said again
        self.assertEqual(self.k.logs, [])

    def test_same_size_other_content_is_a_change(self):
        p = self.k.path("B", "patches/db/char.dat.json")
        st = os.stat(p)
        _write(p, b'{"added": [3]}'[:st.st_size].ljust(st.st_size, b" "), st.st_mtime_ns + 5_000_000_000)
        self.assertEqual(self.k.state_now(), "pending")
        self.assertEqual(self.k.ws.pending_changes, [("B/patches/db/char.dat.json", "changed")])

    def test_large_file_with_new_time_counts_as_changed(self):
        with patch.object(installcheck, "HASH_MAX", 4):
            self.k.ws.mark_installed()
        p = self.k.path("A", "patches/db/char.dat.json")
        st = os.stat(p)
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
        self.assertEqual(self.k.state_now(), "pending")

    def test_kit_code_change_is_named(self):
        _write(os.path.join(self.k.kit, "d5lib", "code.py"), b"x = 2\n")
        self.assertEqual(self.k.state_now(), "pending")
        self.assertEqual(self.k.ws.describe_changes(self.k.ws.pending_changes),
                         "D5 Mod Kit: d5lib/code.py (changed)")

    def test_load_order_change_is_pending(self):
        self.k.mods.reverse()
        self.assertEqual(self.k.state_now(), "pending")
        self.assertEqual(self.k.ws.pending_changes, [("the load order", "order")])

    def test_install_by_an_older_kit_is_pending_without_a_list(self):
        installcheck.save(self.k.state, None)
        _write(self.k.path("A", "mod.json"), b'{"name": "x"}')
        self.assertEqual(self.k.state_now(), "pending")
        self.assertIsNone(self.k.ws.pending_changes)

    def test_folder_listing_order_does_not_count(self):
        files = installcheck.scan(self.k.mods, self.k.kit)
        self.assertEqual(installcheck.signature(["A", "B"], files),
                         installcheck.signature(["A", "B"], dict(reversed(list(files.items())))))

    def test_file_that_vanishes_during_the_scan_is_left_out(self):
        real = os.stat

        def stat(p, *a, **kw):
            if str(p).endswith("char.dat.json.tmp"):
                raise FileNotFoundError(p)
            return real(p, *a, **kw)
        _write(self.k.path("A", "patches/db/char.dat.json.tmp"), b"half")
        with patch.object(installcheck.os, "stat", stat):
            files = installcheck.scan(self.k.mods, self.k.kit)
        self.assertNotIn("A/patches/db/char.dat.json.tmp", files)


if __name__ == "__main__":
    unittest.main()
