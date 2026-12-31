"""File format shared with the in-game Recruiter, independent of player saves."""

import hashlib
import json
import os
from pathlib import Path
import re
import struct
import tempfile
import unicodedata

from . import recruitcatalog

SOURCES = ("D1C", "D4", "DD2", "DRPG", "Other")
FILE = "d5recruit.tsv"
ART = "d5recruit.art"
ART_MAGIC = b"D5RA1\0\0\0"
ART_TILE = 192
ART_BG = (26, 21, 48)
TICKET = "d5bank.request"


def plain(s):
    text = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def version(rows, profile, fs):
    """Invalidate staged requests if a relevant installed data table changes."""
    h = hashlib.sha256(json.dumps([profile, rows], sort_keys=True).encode())
    for table in (
        recruitcatalog.CHAR,
        recruitcatalog.QUEST,
        "Database/Database_0.dat/Skill.dat",
        "Database/Database_0.dat/magic.dat",
    ):
        h.update(hashlib.sha256(fs.read(table)).digest())
    return h.hexdigest()


def encode(rows, revision, available):
    if not re.fullmatch("[a-f0-9]{64}", revision) or not 0 < len(rows) <= 1024:
        raise ValueError("Missing, invalid or oversized Recruiter catalogue")
    seen, slots, quests = set(), set(), set()
    lines = ["D5RC1\t" + revision]
    for r in rows:
        cid = r["id"]
        forms = [cid, *r["outfits"]]
        if (
            len(set(forms)) != len(forms)
            or len(forms) > 65
            or seen.intersection(forms)
            or not all(1 <= n <= 32767 for n in forms)
            or r["quest"] in quests
            or not 6 <= r["quest"] <= 65535
            or r["slot"] in slots
            or not 0 <= r["slot"] < 1024
            or r["level"] != 100
        ):
            raise ValueError(f"Unsafe Recruiter mapping for {r['pack']}")
        seen.update(forms)
        slots.add(r["slot"])
        quests.add(r["quest"])
        name = plain(r["name"])
        terms = plain(" ".join([name, *r["aliases"], str(cid)])).lower()
        bank = available.get(cid, "")
        if (
            not name
            or len(name) >= 96
            or len(terms) >= 1536
            or bank
            and not re.fullmatch("[a-f0-9]{32}", bank)
        ):
            raise ValueError(f"Invalid Recruiter details for {cid}")
        lines.append(
            "\t".join(
                map(
                    str,
                    [
                        cid,
                        r["quest"],
                        r["slot"],
                        SOURCES.index(r["source"]) + 1,
                        r["level"],
                        name,
                        terms,
                        ",".join(map(str, forms[1:])),
                        bank,
                    ],
                )
            )
        )
    if set(available) - {r["id"] for r in rows}:
        raise ValueError("Bank contains characters missing from this installation")
    return ("\n".join(lines) + "\n").encode("ascii")


def publish(path, data):
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _art_placeholder():
    """A dark panel-coloured tile with a question mark for a character without a face picture."""
    from PIL import Image, ImageDraw

    tile = Image.new("RGBA", (ART_TILE, ART_TILE), ART_BG + (255,))
    draw = ImageDraw.Draw(tile)
    draw.rectangle(
        [3, 3, ART_TILE - 4, ART_TILE - 4], outline=(120, 100, 160, 255), width=3
    )
    draw.text((ART_TILE // 2 - 4, ART_TILE // 2 - 8), "?", fill=(200, 190, 230, 255))
    return tile


def _art_tile(fs, colour, faces):
    from PIL import Image
    from . import outfits

    tile = _art_placeholder()
    if colour:
        try:
            img = outfits.base_face_image(fs, colour, faces)
        except Exception:
            img = None
        if img is not None:
            img = img.convert("RGBA").resize(
                (ART_TILE, ART_TILE), Image.Resampling.LANCZOS
            )
            tile.alpha_composite(img)
    raw = bytearray(tile.tobytes("raw", "BGRA"))
    raw[3::4] = b"\xff" * (ART_TILE * ART_TILE)
    return bytes(raw)


def art_bytes(rows, fs, revision):
    """BGRA portrait tiles in catalogue order, bound to the published catalogue revision.

    The in-game window reads one tile at a time from d5recruit.art; missing or
    mismatched art is ignored and the window shows its text-only fallback.
    """
    if not re.fullmatch("[a-f0-9]{64}", revision) or not 0 < len(rows) <= 1024:
        raise ValueError("Missing, invalid or oversized Recruiter catalogue")
    from . import database, outfits

    chars = {
        int(row["id"]): row
        for row in database.load_table(
            "char.dat", fs.read(recruitcatalog.CHAR)
        ).rows
    }
    faces = outfits._face_file(fs, fresh=True)
    out = bytearray(
        ART_MAGIC
        + revision.encode("ascii")
        + struct.pack("<II", len(rows), ART_TILE)
    )
    for r in rows:
        cid = int(r["id"])
        colour = int(chars.get(cid, {}).get("color_id") or 0)
        out += _art_tile(fs, colour, faces)
    return bytes(out)


def installed(kit):
    from .gamefs import GameFS

    kit = Path(kit).resolve()
    profile = json.loads((kit / "settings.json").read_text()).get("profile", "Default")
    if Path(profile).name != profile or profile in ("", ".", ".."):
        raise ValueError("Invalid active profile")
    order = json.loads((kit / "profiles" / profile / "load_order.json").read_text())
    if not all(
        Path(name).name == name and name not in ("", ".", "..") for name in order
    ):
        raise ValueError("Invalid mod path in active profile")
    fs = GameFS(str(kit.parent))
    rows = recruitcatalog.build(fs, [kit / "mods" / name for name in order])
    return profile, fs, rows, version(rows, profile, fs)


def protect_quests(kit_dir, recruits):
    """Skip automatic resets for managed characters, including interrupted transfers."""
    root = Path(kit_dir) / "state" / "recruiter"
    if (Path(kit_dir).parent / TICKET).exists():
        return {slot for slot, *_ in recruits}
    if not root.exists():
        return set()
    try:
        from . import recruitbank

        ids = set(recruitbank.available(root))
        return {slot for slot, _, _, classes in recruits if ids.intersection(classes)}
    except Exception:
        # A repair prompt cannot safely infer absence when the index is unreadable.
        return {slot for slot, *_ in recruits}
