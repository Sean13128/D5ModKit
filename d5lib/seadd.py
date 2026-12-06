"""New sound effects: clips of your own under new numbers, next to the game's (not instead of one).

How the game plays a sound effect by number (Disgaea 5 PC 1.0, Sorrow's names; decomp /d5/functions):

* `sound_se_mount_and_index` 0x1403f6590 walks every member of Data/Sound_SE/Sound_SE_0.dat (a `DSARC FL`
  archive; `dsarc_parse_index` 0x140870b50 reads the count from the header and sorts the names) and files each clip
  under the integer in its name ("2012.vag" -> 2012).  Nothing limits the count.
* `sound_se_play` 0x1403f6c20 first calls `sound_se_table_lookup` 0x1400ae6a0: a binary search of a table of 16-byte
  rows by id.  **No row, no sound** (it returns before it touches the clip).  The row gives the pitch rate (+8, 48000)
  and the volume (+0xc, a signed 16-bit percent that scales the 0-255 master x channel level).
* The table is the database member Sound_SE_0.dat of Database_0.dat.  `db_sound_se_0_load_fixed` 0x1400c0820 reads the
  record count as a u16 at the start of the member, points straight into the loaded bytes after the 4-byte header and
  `qsort`s them by id, so there is no table capacity and the rows need not be written in order.
* **Looping is decided by the id, not the row:** both callers (`sound_se_play`, `se_update` 0x1403f68d0) pass
  `(0x3b5 < id - 0x426) - 1` (unsigned) as the loop argument to `sound_player_create`, which is -1 (loop) for ids
  1062..2011 and 0 for every other id.  A new sound must be 2012 or above (NEW_FIRST) so that it plays once.

So a new sound effect is a member `NNNN.vag` of the SE archive plus one row in the SE table, and the kit already
carries both: a mod file under Sound_SE/Sound_SE_0.dat/ (`modsys._append_patch_psfs`) and a database patch
(`patches/db/Sound_SE_0.dat.json`, "added").
"""
import os

from . import sfx, sound

ARCHIVE = "Sound_SE/Sound_SE_0.dat"
TABLE = "Sound_SE_0.dat"
NEW_FIRST = 2012                # the game's ids end at 2011; 1062..2011 loop (see above)
LOOP_FIRST, LOOP_LAST = 1062, 2011
RATE = 48000
VOLUME = 25                     # the volume of 372 of the game's 381 rows


def loops(sid):
    """whether the game plays this SE id in a loop (the unsigned test of sound_se_play)"""
    return ((int(sid) - LOOP_FIRST) & 0xffffffff) <= LOOP_LAST - LOOP_FIRST


def clip_vpath(sid):
    return f"{ARCHIVE}/{int(sid):04d}.vag"


def encode(pcm, rate):
    """mono float samples -> the .vag member (28-byte header + MS-ADPCM WAV at 48 kHz).  Level and timing are kept:
    no peak normalising and no trimming, so the clip lasts as long as its source and is as loud"""
    return sfx.make_vag(pcm, rate, normalize=False, trim=False)


def row(sid, volume=VOLUME):
    return {"id": int(sid), "flag_004": 1, "loop": 0, "pad_006": 0, "rate": RATE, "volume": int(volume)}


def mod_ids(mod):
    """[id] of the clips the mod's own Sound_SE members add"""
    d = os.path.join(mod.files_dir, *ARCHIVE.split("/"))
    out = []
    if os.path.isdir(d):
        for f in os.listdir(d):
            n = f[:-4]
            if f.lower().endswith(".vag") and n.isdigit() and int(n) >= NEW_FIRST:
                out.append(int(n))
    return sorted(out)


def add_clips(mod, clips, volume=VOLUME):
    """clips: {id: (mono float samples, rate)} -> writes the members and one database patch with their rows.
    Ids must be NEW_FIRST or above (a lower id would replace a game sound or loop)."""
    bad = [i for i in clips if int(i) < NEW_FIRST]
    if bad:
        raise ValueError(f"sound effect ids below {NEW_FIRST} are the game's own (or loop): {sorted(bad)[:5]}")
    for sid, (pcm, rate) in sorted(clips.items()):
        mod.write_file(clip_vpath(sid), encode(pcm, rate))
    mod.save_patch("db", TABLE + ".json", {"table": TABLE, "added": [row(i, volume) for i in sorted(clips)]})


def lookup(table_bytes, sid):
    """sound_se_table_lookup as the game runs it on the loaded member: u16 count, rows after the 4-byte header,
    qsort by id, binary search -> the 16-byte row (bytes) or None"""
    import struct
    n = struct.unpack_from("<H", table_bytes, 0)[0]
    rows = sorted((table_bytes[4 + 16 * i:20 + 16 * i] for i in range(n)), key=lambda r: struct.unpack_from("<I", r)[0])
    sid = int(sid)
    if sid == 0:
        return None
    lo, hi = 0, n - 1
    while lo <= hi:
        mid = (hi + lo) // 2
        v = struct.unpack_from("<I", rows[mid])[0]
        if v == sid:
            return rows[mid]
        if sid <= v:
            hi = mid - 1
        else:
            lo = mid + 1
    return None
