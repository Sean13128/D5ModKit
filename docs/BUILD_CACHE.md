# Build cache

`d5lib/buildcache.py` keeps the results of three slow, pure build steps on disk so a build that changed one pack does
not redo the rest:

| step | where | key |
|---|---|---|
| zlib compression of large inputs (effect models, 64 KiB and up) | `ykcmp.compress` | bytes, level, the function's source, zlib version |
| LZS encoding of large members (64 KiB and up) | `gamefs.lzs_compress` | bytes, tag, source of the Python and C encoders |
| script text to event | `scriptpatch.parse_event_text` | text, source of `script.py` |

Entries are `MAGIC + sha1(value) + value`; a short, damaged or foreign entry is deleted and recomputed, never used.
Writes are temporary file + rename. The folder is `cache/build/` (ignored by git); `D5_BUILD_CACHE=<folder>` moves it,
`D5_BUILD_CACHE=off` switches the cache off, `D5_BUILD_CACHE_MAX_MB` (default 6144) caps it; the oldest entries by last
use are deleted first. The cache never changes what a build produces: the same inputs give the same bytes with the
cache on, cold or off (INSTALLFAST1 checked all 6,615 build outputs and 3,054 encoded members of a 282-pack profile).

Not cached (still computed on every build): script.dat merging, shared tables, the outfit face layout, grips, exe hooks.
