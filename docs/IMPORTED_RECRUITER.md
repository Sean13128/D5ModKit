# Imported characters at the Recruiter

**Testing build.** The `preview` command enables real recruitment on supported builds. Start with a disposable save and read the [testing guide](../TESTING.md).

This is a staged Steam prototype. The ordinary quest route remains available. The overlay is compiled for Steam executable map 9460a6411699 only, is inactive without a published catalogue and enables recruitment in normal play. Character Bank deposit and withdrawal requests remain restricted to a matched trial token and disposable test slot; use the kit's Character Bank page for ordinary saves. Do not use real saves for trials.

## Finding a special character

The Recruiter's main menu has an **Imported Characters** entry; select it with the D-pad or left stick (F9 also opens the window as a keyboard fallback). The window shows a portrait of the selected character when the published art file matches the catalogue, or a text-only fallback otherwise. Type a name, an outfit name or a numeric character ID. Words can appear in any order. The publisher normalizes names to ASCII. Press Y to open the controller letter grid and A to enter a letter. Use Backspace or the controller Back button to erase.

* Left and right cycle game sources. Tab or X cycles All, Available, Owned, Bank and Unavailable.
* Up and down select (D-pad or left stick, with repeat when held). Page Up and Page Down or the shoulder buttons move nine rows at a time. Delete or R3 resets the filters. Escape or B backs out.
* Check the selected ID and quest for identical names. Outfits share a single entry and count toward ownership, including in reserve.
* Enter or A selects an available row and a second press confirms Recruit. New recruits require a clear of stage 101, a free roster place, no existing form, no managed deposit and no completed or accepted recruit quest. The constructor appends the expected character at level 100 before the three quest flags are set. If the result is unexpected, exit without saving and reload the save copy.
* On a row already owned or in the managed Bank, Enter/A in an armed trial starts a trial Bank request; in normal play it says to use the kit's Character Bank page. Remote harness sessions require `[recruiter] remote_trial=1` in `d5auto.ini` for recruitment actions, while camera/keyboard preview remains available.

## Rollout and rollback

1. Use the Character Bank GUI and tools/unit_bank.py from the same checkout. Confirm serial selection, companion validation, repeat import and gear handling on copies first.
2. Run `python tools/imported_recruiter.py check --kit PATH` to compare active packs with installed tables. This reads no player saves. With the checked runtime deployed and the game closed, `preview` publishes d5recruit.tsv and its portrait sheet d5recruit.art beside the game. Rebuild after a profile or pack change. A preview disables any previous trial. Test controller and keyboard focus, full roster, tutorial, cancellation and the original menu after enabling.
3. For Character Bank trials, use an isolated kit and disposable save. Set test_slot in the [recruiter] section of d5auto.ini to the chosen slot from 10 through 19. Run `python tools/imported_recruiter.py trial --save PATH` from that kit with the game closed. The trial binds the save bytes, published list and installed database. Loading another slot, mismatching bytes or a remote testing session will prevent Bank requests unless the tester also sets remote_trial=1 in the same [recruiter] section for a harness-driven disposable-slot check. Repeat the check after saving and reloading. Validate the quest board, native skill grants and save/reload before wider use.
4. Bank testing uses a private managed collection in state/recruiter. It never infers ownership from existing exports or copies. One confirmed request is held in memory. Delete cancels before saving. Save in the selected slot and exit. Run `python tools/imported_recruiter.py finish --save PATH` on that exact save with the game closed. Reload the same slot after success. Deposits return gear to the bag. Restores assign a fresh serial and reset group and squad membership. No live Bank move occurs.
5. When retiring the preview, keep the game closed, preserve the private collection, backups and any pending request, and move the published TSV, portrait sheet and trial token out of the game folder. Restore runtime files through the kit installer. Keep quests and acquired units.

## Failure handling

The transfer requires a matching request, catalogue revision, completed quest, ownership, learned companion count and save fingerprint. The kit backs up the save and companion and stages changes on copies. The transaction records before and after images for the save, companion, immutable Bank entry, ownership index and request. A consumed entry remains archived. Do not import those files through another tool.

On interruption keep the game closed. Preserve state/recruiter including its authentication key and payloads. Run `python tools/imported_recruiter.py recover` then refresh the preview. Recovery finishes pending changes only if the current files match recorded endpoints. A conflict needs manual reconciliation. Never overwrite a newer save to retry a transfer. A stale ticket blocks new requests. Preserve it for review before retiring it.

The transaction layer uses POSIX locks and requires private directories. It currently pins a single save path. It cannot establish ancestry after an external restore of a whole save and Bank directory, or prevent copying a save outside the kit. Avoid concurrent editors, cloud restores and alternate saves. Journal payloads retain save data and need private storage. No automatic pruning, general legacy Bank migration or real-time transfers are included.
