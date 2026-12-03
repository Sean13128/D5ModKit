# Windows: what differs from where the kit is developed

The kit is developed on macOS with Disgaea 5 under Proton/Wine. Most players run it on native Windows 10/11.
Two failures reached players in 1.6.0 to 1.6.3 because Windows behaves differently from Wine, and one setting
kept the second open until 1.6.6. All were fixed without access to a Windows machine: players reported them on Discord, the causes were proved offline and the
fixes were checked offline. After 1.6.4 a player reported the kit working.

When you change the installer or the kit's code inside the game program, check this list first.

## 1. Install & Play failed with "Access denied" (WinError 5) — fixed in 1.6.3

**What players saw.** Install & Play stopped with `PermissionError: [WinError 5] Access is denied` ("Acceso
denegado") on a game archive such as `Data\Anime\ANM_HI_EN.dat`. Installing failed every time.

**Cause.** Since 1.6.0 a multi-step patch is written to a working copy (`<archive>.d5-new`) and swapped in with
`os.replace` once it is finished (`Installer._swap_in`, `d5lib/modsys.py`). This means an interrupted patch can
never leave a half-written archive. Windows refuses to replace a file that any process holds open. The kit's own
archive reader (`GameFS`) keeps every archive it has read open, so the kit blocked its own swap. Wine and macOS
allow it: the open handle simply keeps reading the old file.

**Fix (1.6.3).**
- On Windows, `_swap_in` closes the reader's handle first (`GameFS.release`). The next read opens the file again.
  This happens on Windows only: elsewhere the handle must stay open.
- `_replace_retrying` retries the replace 10 times, 0.3 s apart. That covers a short lock, such as an antivirus
  scan of the file that was just written.
- If Windows still refuses (the game is running, a second kit window has the file open, or a long scan), the
  archive is patched in place, as kits before 1.6.0 did. The intent recorded before patching still lets
  `recover()` restore the file from its backup if that is cut off.
- A cut-off install or restore is never left behind. **Play** reinstalls first when `pending_recovery()` lists
  anything, and Install never skips itself as "nothing changed" while recovery is pending.

**Tests.** `tests/test_swap_in_windows.py` simulates the refusal: `os.name` is set to `nt` and `os.replace`
raises `PermissionError`. `tests/test_install_skip.py` covers the recovery rules.

## 2. The game crashed on every save, and no save would load — fixed in 1.6.4

**What players saw.** On a fresh game with a fresh kit, the install succeeded. The game then crashed the moment
it saved, and no save would load, not even a vanilla save made at the start of the game. This affected 1.6.0 to
1.6.3 with any mod that adds evilities, which includes the outfit mods the kit ships with.

**Cause.**
- The vanilla `disgaea5.exe` asks to be loaded at a random address: DllCharacteristics `0x8160`, with
  DYNAMIC_BASE `0x40` and HIGH_ENTROPY_VA `0x20`, plus a `.reloc` table.
- Windows honours that request. Proton/Wine loads the exe at its preferred base, `0x140000000`.
- The kit's code sections added to the exe (merged into `.d5mod`) are assembled for `0x140000000`. They hold game
  addresses as plain numbers that `.reloc` does not cover:
  - the learned-evility data block in `d5lib/learned.py`: `KEY_ARRAY 0x140A04E48`, `KEY_MAXI 0x140A04E38` and
    `SAVE_DIR 0x147B58F20`;
  - the `lc_put` / `lc_clear` entry points.
- `learn_tick` (`d5lib/native/d5learn.inc.c`) reads those pointers after the save relay and the load relay. On Windows they
  point into unmapped memory, so the first save or load faults. Loading a vanilla save also calls `lc_clear`, which
  is why those saves failed too.
- The runtime DLL (`d5lib/native/d5auto.c`) was never affected, because it rebases every address: `G(va) = g_base + (va -
  0x140000000)`.

**How it was proved.** A throwaway scan listed the absolute addresses in kit sections that no relocation covers.
Run offline on the release build's exe, it found 5 such pointers in `.d5mod` and no absolute code operands. No patched `.text` byte
lies under an original relocation. A Codex review confirmed the diagnosis.

**Fix (1.6.4).** `exepatch.fixed_base` clears DYNAMIC_BASE and HIGH_ENTROPY_VA in every exe that gets kit code.
`add_code_section` calls it, so every builder is covered. Windows then loads the game at `0x140000000`, as Wine
does. Restore original game puts the original flags back, because the whole exe is restored from its backup.
`tests/test_fixed_base.py` checks that the flags go from `0x8160` to `0x8100`, including after a second feature
grows the section.

**Limit (closed in 1.6.6).** Windows Security › Exploit protection › "Force randomization for images" (mandatory
ASLR, off by default) relocates the exe even without DYNAMIC_BASE. Under 1.6.4 and 1.6.5 that brought the crash
back for players who had turned it on.

## 3. Mandatory ASLR still relocated the game — fixed in 1.6.6

**Cause.** The same 5 unrelocated pointers as section 2. The fixed base only asks Windows for `0x140000000`;
mandatory ASLR ignores the request.

**Fix (1.6.6).** The kit's code is now relocatable on its own. Every reader of those pointers adds the load
delta (where the image is minus where it was assembled), which is 0 at the preferred base:
- `d5learn.inc.asm` (`lc_verify`, `lc_position`): `lea reg, [rip + lc_put]` minus the stored `lc_fn_put`.
- `d5learn.inc.c`: `lc_va()` adds `image base - 0x140000000` to `lc_pkey`, `lc_pmax`, `lc_savedir`,
  `lc_fn_put` and `lc_fn_clear`. The log says "not at its preferred base" when it rebases.

The section layout and its version (3) are unchanged, so an older exe with a newer runtime, or the reverse, still
works at the fixed base. `fixed_base` stays as a second line of defence. Install once after updating so the exe
gets the new section.

**Tests.** `tests/test_learned_relocated.py` runs the real assembled section in Unicorn with the game at a random
high base and nothing mapped at the preferred-base addresses: the key-array search and the guard work, and the
same test faults on the 1.6.5 code. The host harness in `tests/test_evcap3.py` (`evility/evcap3_host.c`) stores
the pointers as preferred-base addresses in an image that never sits there, so every C path goes through
`lc_va()`.

**Not yet proved on Windows.** The 1.6.4 scan found no other unrelocated address in kit sections. Re-run that
scan on a release build before relying on mandatory ASLR for new sections.

## Rules for new work

- **Exe code:** prefer RIP-relative addressing. An absolute game address stored in kit code must be read with the
  load delta added (`lc_va()` in C, `lea [rip + label]` minus the label's stored address in asm), or it breaks
  under mandatory ASLR. Never assume an exe built under Wine behaves the same under Windows' loader.
- **Files:** never replace, rename or delete a file the kit or the game may still hold open without releasing it
  first. Windows refuses where Wine allows it. Wrap replaces in `_replace_retrying`.
- **Testing:** no native Windows machine is available. Simulate the Windows behaviour in a test (`os.name = "nt"`,
  refused replaces, a relocated image base), and say in the release notes that the release was not run on
  Windows.
