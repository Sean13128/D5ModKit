# Testing the viewer, Recruiter and Character Bank

The main branch of this fork tests changes on top of 1.6.13. The release download and updater follow the stable channel. Windows ZIP users can run the examples from the kit folder with `runtime\python.exe` in place of `python` and skip the pip install step. Supply your own Disgaea 5 Complete files and, for the Recruiter, compatible imported character packs. This update contains no new characters or converted attack packs.

## Start with the offline viewer

Use a fresh Python 3.10+ virtual environment. From the checkout, run the commands below with the path to your clean game folder.

```sh
python -m pip install -r requirements.txt
python tools/d5view.py inspect 10533 --game "/path/to/Disgaea 5 Complete" --no-mods
python tools/d5view.py skill 10533 out/sample --game "/path/to/Disgaea 5 Complete" --no-mods --no-mp4
```

The second command prints the skill's instructions. The third renders a contact sheet and writes a manifest. Rendering requires OpenGL 4.1. Install FFmpeg and omit `--no-mp4` to create video. [Viewer options](docs/D5VIEW.md) include local pack overlays.

For a skill with several screen-layer targets, check facing, scale, rotation and which target appears in front when sprites cross. Look for unwanted portrait bars and missing frames. Equal-depth ordering and some look scales remain approximate. A preview cannot verify native damage, hit detection or evilities.

## Test the Recruiter

**Back up the save and its learned-ability companion first.** Keep the game closed while changing the kit. Keep one installer history per game. Preserve existing settings, state and backups.

1. Use an isolated test installation with the full kit from this checkout and a supported Steam executable. Start the editor with `python D5ModKit.pyw`. Install compatible packs using this kit to build the matching runtime.
2. Run `python tools/imported_recruiter.py check` in that kit. Verify the catalogue. With the game closed, `python tools/imported_recruiter.py preview` publishes the list and portraits beside the game. **Despite its name, this enables recruitment in normal play.** Refresh after every pack or profile change.
3. Load a disposable save. At the Recruiter, choose **Imported Characters** or press F9. Test the D-pad, left stick, name and outfit search, game and status filters, and cancel. Check the original menu still works.
4. Check the selected character ID and quest. Recruit once, save and reload. Verify the unit, level, skills and quest state. A second recruitment through either route should be unavailable.

See [Recruiter controls and rollback](docs/IMPORTED_RECRUITER.md). The feature stays inactive without the published catalogue.

## Check the Bank separately

Use the Character Bank page on disposable copies. Verify that a trained unit retains its level and learned abilities after a transfer. Confirm a consumed entry cannot be used twice. Keep the original save, companion and Bank folder together for recovery.

In-game Bank requests are experimental. They require POSIX file locks, a disposable trial slot and a separate step after exiting the game. Windows testers should use the ordinary Character Bank page. Keep managed trials off production saves.

## Report a problem

Include the commit hash, operating system, game build, controller type, pack versions, skill or character ID, steps and observed behavior. For a viewer issue, include the tick and whether it occurs in the game too. Remove personal paths from logs. Keep game files, saves, extracted art, portrait sheets and Bank entries private.
