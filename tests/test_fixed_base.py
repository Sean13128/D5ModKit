"""A game program with kit code in it must load at the base its code was assembled for.

The kit's sections hold game addresses as plain numbers (the learned-evility store's save-folder and key-array
pointers, absolute operands) that the exe's .reloc table does not cover.  Proton loads the game at its preferred
base; Windows relocates an image marked DYNAMIC_BASE, and the first save or load then crashed (1.6.3 reports).
Synthetic PEs only."""
import struct

import pefile

from d5lib import exepatch
from tests.test_section_capacity import build_hook, fixture

OH = 0x98                        # the fixture's optional header


def with_aslr(exe):
    raw = bytearray(exe)
    struct.pack_into('<H', raw, OH + 70, 0x8160)        # the game's own flags: NX, DYNAMIC_BASE, HIGH_ENTROPY_VA, TS
    return bytes(raw)


def flags(exe):
    return pefile.PE(data=exe, fast_load=True).OPTIONAL_HEADER.DllCharacteristics


def test_kit_code_turns_off_the_random_base_and_keeps_the_other_flags():
    exe = with_aslr(fixture())
    assert flags(exe) & exepatch.DYNAMIC_BASE
    out = build_hook(exe, b'.d5aa')
    assert flags(out) == 0x8100                          # NX and terminal-server aware stay
    again = build_hook(out, b'.d5ab', site=exepatch.IMAGE_BASE + 0x1030)   # a second feature grows the section
    assert flags(again) == 0x8100
