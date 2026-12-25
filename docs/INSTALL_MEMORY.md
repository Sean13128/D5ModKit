# Memory use of a build and install

A build (`modsys._build`) merges every enabled mod into a set of outputs, one per changed archive member, and the
installer writes them into the game's archives. With a few hundred character packs the mods hold several GiB of
sprite files (3.8 GiB in a 282-mod profile, almost all of it `Anime/ANM_HI_JP.dat` members). The kit used to read
all of that into memory and keep it until the install had finished. Since INSTALLMEM1 it does not.

## What is kept where

| thing | before | now |
|---|---|---|
| a mod file no other mod edits (`files/...`) | read into `ctx.outputs` and held | `ctx.outputs` records the file's path; the bytes are read when the installer writes that member |
| content the build makes (`ctx.put`, serialised tables and scripts) | held | held up to 128 MiB in total (`D5_BUILD_OUTPUT_MEMORY_MB`), then the oldest values of 64 KiB and more move to one unnamed temporary file |
| parsed tables and scripts (`ctx._objs`) | held to the end of the install | dropped when the build has serialised them (after the last finalizer) |
| the outputs of one archive during install | all assembled members in one dict | one member at a time: assembled, compressed, written, released |
| voice packs in `fafs.append_patch` | every pack's bytes kept to spot duplicates | a SHA-256 and length per pack |
| a resident sprite pack being relaid (`facepatch`) | the decoded pack (about 530 MiB) four to five times | twice (the old pack and the new one) |

`ctx.outputs` is a `modsys.BuildOutputs`: a mapping with the same keys, order and `(virtual path, bytes)` values as
the dict it replaced, so handlers, finalizers and tools that read or write it directly keep working. A value is read
again on every access, so take it once (`vpath, data = ctx.outputs[key]`) instead of indexing twice. Use
`ctx.outputs.size(key)` or `.vpath(key)` when only the size or the path is needed. `ctx.put_file(vpath, path)` records
a file without reading it; the file must stay unchanged until the install has finished (mod folders do).
`modsys._group_outputs(ctx)` returns, per archive, a mapping that reads each change on demand.

A mod object that overrides `read_file` (a test double, a generated mod) is still read through `read_file` and held
as before. If the temporary file cannot be created or written, everything stays in memory as before.

## macOS: freed buffers that stay counted

The system allocator on macOS keeps freed blocks of a few hundred kB to a few MiB in a per-process cache, and they
stay in the process's memory footprint (the number Activity Monitor and memory watchers read). During a build that
cache reached 0.7 to 3 GiB. `MallocLargeCache=0` in the environment switches it off; it is read when the process
starts, so `tools/install_mods.py` and the window (`D5ModKit.pyw`) each restart themselves once with it set (set
`D5_NO_REEXEC=1` to prevent that), and `Start D5 Mod Kit.command` exports it. The restart in `D5ModKit.pyw` covers
the ways of starting the window that do not go through the command file: a Finder launcher that runs Python on
`D5ModKit.pyw`, `python D5ModKit.pyw`, and the restart after an update. A value that is already set is kept. It has
no effect on what is built.

## Measured (INSTALLMEM1, 2026-12-19, macOS, 16 GB)

Profile of 282 enabled mods, 2,742 mod files, 3.80 GiB; scratch copy of the game.

| | before | now |
|---|---|---|
| 60 mods, build peak | above 6.4 GiB (run stopped itself) | — |
| 40 mods, build peak / install peak | 5,702 MiB / 4,290 MiB | 2,244 MiB / 737 MiB |
| 282 mods, build peak | not reachable under an 8 GB limit | 3,850 MiB |
| 282 mods, footprint while archives are written | — | 0.65 to 1.2 GiB |
| 282 mods, `tools/install_mods.py` under `/usr/bin/time -l` | stopped at 6.7 and 10.2 GB | 4,038,233,736 bytes peak footprint (3,851 MiB), 118 s |

The outputs are the same bytes: with 40 mods, all 2,451 outputs, the 11 per-archive fingerprints and the 12 installed
archives match between the old and the new code.

## What the peak is now

The remaining peak is in the three finalizers that relay the resident sprite packs (`outfits`, `newclasses`,
`overloads`): the decoded old pack plus the new one (about 1.1 GiB), on top of the parsed `Script/script.dat`
(1.2 GiB as Python objects for a 35 MiB file once a few hundred packs have added events) and the pristine script
copy `newclasses.vanilla_script` keeps (about 0.3 GiB). Storing script events packed until a handler asks for one
would take about 1.2 GiB more off the peak; it is not done.
