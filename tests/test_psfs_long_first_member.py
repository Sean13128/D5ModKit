"""1.6.8: adding music tracks when the archive's first track is longer than the backup prefix.

The sound-archive writer takes a displaced leading member from the backup prefix (INSTALL1128B).  The music archive's
first track is longer than the 1 MiB prefix, so the writer refused to add tracks.  It now takes the start of the member
from the prefix and the rest from the game's file, which the directory never reaches.  Synthetic archive, no game files.
"""
import os
import tempfile
import unittest

from d5lib import modsys, sound


def archive(members):
    """a PS_FS_V1 archive: directory, then the members in order, aligned"""
    A = sound.ALIGN
    off = (16 + len(members) * sound.TOC_ENTRY + A - 1) // A * A
    entries, body = [], bytearray()
    for name, data in members:
        entries.append(sound.Entry(name, off + len(body), len(data)))
        body += data + bytes(-len(data) % A)
    head = sound.write_toc(entries)
    return head + bytes(off - len(head)) + bytes(body)


class Stub(modsys.Installer):
    def __init__(self, tmp, path, prefix):
        self.backup_dir, self._path = tmp, path
        self.index = {"BGM/bgm.dat": {"mode": "psfs", "vanilla_size": os.path.getsize(path)}}
        with open(path, "rb") as f, open(self._bfile("BGM/bgm.dat", ".hdr"), "wb") as h:
            h.write(f.read(prefix))

    def apath(self, archive):
        return self._path

    def stale_prefix(self, archive):
        return False, 0


class LongFirstMember(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="psfs168-")
        self.path = os.path.join(self.tmp, "bgm.dat")
        self.first = os.urandom(5000)                       # longer than the 2048-byte prefix used below
        self.second = os.urandom(900)
        with open(self.path, "wb") as f:
            f.write(archive([("1.ogg", self.first), ("2.ogg", self.second)]))

    def members(self):
        p = sound.PsfsPack(self.path)
        try:
            return {e.name: p.read(e.name) for e in p.entries}
        finally:
            p.close()

    def add(self, inst, n):
        inst._append_patch_psfs("BGM/bgm.dat", {f"{100 + i}.ogg": bytes([i]) * 64 for i in range(n)})

    def test_added_tracks_keep_the_long_first_track(self):
        inst = Stub(self.tmp, self.path, 2048)
        self.add(inst, 10)                                  # 12 rows: the directory now covers the first track's start
        got = self.members()
        self.assertEqual(got["1.ogg"], self.first)
        self.assertEqual(got["2.ogg"], self.second)
        self.assertEqual(got["105.ogg"], bytes([5]) * 64)

    def test_second_install_reads_the_same_bytes(self):
        inst = Stub(self.tmp, self.path, 2048)
        self.add(inst, 10)
        self.add(inst, 12)                                  # the live copy of 1.ogg is now under the directory
        got = self.members()
        self.assertEqual(got["1.ogg"], self.first)
        self.assertEqual(got["2.ogg"], self.second)

    def test_directory_longer_than_the_prefix_is_still_refused(self):
        inst = Stub(self.tmp, self.path, 512)
        with self.assertRaises(ValueError):
            self.add(inst, 10)


if __name__ == "__main__":
    unittest.main()
