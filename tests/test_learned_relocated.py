"""The learned-evility section works when Windows loads the game away from 0x140000000.

The section's guard pointers (the live Skill key array 0x140A04E48 and its max index 0x140A04E38) are plain
64-bit addresses for the preferred base, and the exe's .reloc table does not cover them.  1.6.4 kept Windows
at that base by clearing DYNAMIC_BASE, but Exploit protection's "Force randomization for images" (mandatory
ASLR) relocates the image anyway, and the first save or load then read unmapped memory (docs/WINDOWS.md 2).

Here the real assembled section runs in Unicorn at a relocated base, with *no* memory mapped at the
preferred-base addresses: an unrebased read faults.  The C side (lc_va in d5learn.inc.c) is covered by the
host harness in test_evcap3.py, whose synthetic image never sits at the preferred base.
Synthetic memory only; no game file is needed.
"""
import struct
import unittest

from d5lib import learned
from d5lib.exepatch import IMAGE_BASE

try:
    from unicorn import Uc, UC_ARCH_X86, UC_MODE_64
    from unicorn.x86_const import (UC_X86_REG_EAX, UC_X86_REG_EDX, UC_X86_REG_RSP)
    HAVE_UNICORN = True
except ImportError:                                    # pragma: no cover - optional analysis dependency
    HAVE_UNICORN = False

TABLE = list(range(1, 1001)) + [21000, 21001]
LINKED = IMAGE_BASE + 0xF00000           # where the section is assembled (an RVA past the game's sections)
RANDOM_BASE = 0x7FF6A1230000             # a typical high-entropy ASLR image base
KEYS = 0x20000000                        # the live key array itself (heap memory, never relocated)
STACK = 0x30000000
RETURN = 0x40000000                      # a mapped page the routines return into; emulation stops there
PAGE = 0x1000


def up(n):
    return (n + PAGE - 1) // PAGE * PAGE


def section():
    man = learned.manifest(TABLE)
    code, labels = learned._assemble(learned.section_source(man), LINKED)
    data = learned.data_symbols({"base": LINKED, "data": code})
    return code, labels, data


@unittest.skipUnless(HAVE_UNICORN, "unicorn-engine is required to run the section")
class RelocatedSectionTest(unittest.TestCase):
    def game(self, image_base, keys=TABLE):
        """a process with the game at `image_base`: the section, the two guard globals and the key array"""
        code, labels, data = section()
        shift = image_base - IMAGE_BASE
        uc = Uc(UC_ARCH_X86, UC_MODE_64)
        here = LINKED + shift
        uc.mem_map(here, up(len(code)))
        uc.mem_write(here, code)
        globals_page = (learned.KEY_MAXI + shift) & ~(PAGE - 1)    # 0x140A04E38 and 0x140A04E48 share a page
        uc.mem_map(globals_page, PAGE)
        uc.mem_write(learned.KEY_ARRAY + shift, struct.pack("<Q", KEYS))
        uc.mem_write(learned.KEY_MAXI + shift, struct.pack("<H", len(keys) - 1))
        uc.mem_map(KEYS, up(4 * len(keys)))
        uc.mem_write(KEYS, b"".join(struct.pack("<I", k) for k in keys))
        uc.mem_map(STACK, 0x10000)
        uc.mem_map(RETURN, PAGE)
        return uc, {k: v + shift for k, v in labels.items()}, {k: v + shift for k, v in data.items()
                                                               if k != "store_size"}

    def call(self, uc, entry, edx=0):
        sp = STACK + 0x8000
        uc.mem_write(sp, struct.pack("<Q", RETURN))
        uc.reg_write(UC_X86_REG_RSP, sp)
        uc.reg_write(UC_X86_REG_EDX, edx)
        uc.emu_start(entry, RETURN, count=200000)
        return struct.unpack("<i", struct.pack("<I", uc.reg_read(UC_X86_REG_EAX)))[0]

    def test_the_preferred_base_holds_nothing_for_a_relocated_game(self):
        # the negative control: at RANDOM_BASE nothing is mapped where the stored pointers point
        uc, _, _ = self.game(RANDOM_BASE)
        with self.assertRaises(Exception):
            uc.mem_read(learned.KEY_ARRAY, 8)

    def test_position_search_finds_ids_at_a_random_base(self):
        for image_base in (IMAGE_BASE, RANDOM_BASE):
            uc, labels, _ = self.game(image_base)
            self.assertEqual(self.call(uc, labels["lc_position"], 5), 4, hex(image_base))
            self.assertEqual(self.call(uc, labels["lc_position"], 21001), 1001, hex(image_base))
            self.assertEqual(self.call(uc, labels["lc_position"], 999999), -1, hex(image_base))

    def test_guard_verifies_the_live_table_at_a_random_base(self):
        for image_base in (IMAGE_BASE, RANDOM_BASE):
            uc, labels, data = self.game(image_base)
            self.assertEqual(self.call(uc, labels["lc_verify"]), 1, hex(image_base))
            self.assertEqual(struct.unpack("<I", uc.mem_read(data["state"], 4))[0], 1)

    def test_guard_still_refuses_a_shifted_table_at_a_random_base(self):
        shifted = [0] + TABLE[:-1]                       # a row inserted below the others
        uc, labels, data = self.game(RANDOM_BASE, shifted)
        self.assertEqual(self.call(uc, labels["lc_verify"]), 2)
        self.assertEqual(struct.unpack("<I", uc.mem_read(data["state"], 4))[0], 2)

    def test_the_published_entry_points_rebase_to_the_routines(self):
        # lc_fn_put / lc_fn_clear hold preferred-base addresses; the runtime adds the same delta (lc_va)
        uc, labels, data = self.game(RANDOM_BASE)
        shift = RANDOM_BASE - IMAGE_BASE
        put = struct.unpack("<Q", uc.mem_read(data["fn_put"], 8))[0]
        clear = struct.unpack("<Q", uc.mem_read(data["fn_clear"], 8))[0]
        self.assertEqual(put + shift, labels["lc_put"])
        self.assertEqual(clear + shift, labels["lc_clear"])


if __name__ == "__main__":
    unittest.main()
