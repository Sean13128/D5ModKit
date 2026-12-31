"""The game's five anime archives, and finding an animation in whichever of them holds it.

The game opens ANM_HI_JP, EN, FR, CH and HN at start and searches all five in every text language: the language's own
archive first, then JP, then the others from the last to the first (docs/EXE_ANALYSIS.md).  A new member can
therefore live in any of them, which the installer uses when one archive would pass the 4 GiB its 32-bit member
offsets allow (d5lib.modsys, "room in the archives").  A number used in any of the five is used.

`fs` below is a d5lib.gamefs.GameFS (list_members, has_member, read).  An archive that is not there is skipped.
"""
ARCHIVES = ("Anime/ANM_HI_JP.dat", "Anime/ANM_HI_EN.dat", "Anime/ANM_HI_FR.dat",
            "Anime/ANM_HI_CH.dat", "Anime/ANM_HI_HN.dat")        # the game's slot order
JP = ARCHIVES[0]
LIMIT = 1 << 32                 # member offsets are 32-bit
MARGIN = 8 << 20                # the installer keeps each anime archive this far below LIMIT
_SLOTS = {"JP": 0, "EN": 1, "FR": 2, "CH": 3, "CHN": 3, "HN": 4, "KOR": 4}


def search_order(lang="JP"):
    """the archives in the order the game searches them for text language `lang`"""
    first = _SLOTS.get(str(lang).upper(), 0)
    order = [first] + ([0] if first else [])
    order += [i for i in range(len(ARCHIVES) - 1, 0, -1) if i != first]
    return tuple(ARCHIVES[i] for i in order)


def split_vpath(vpath):
    """(archive, member) for a whole anime member ('Anime/ANM_HI_JP.dat/anm00010.lzs'), else (None, None)"""
    archive, _, member = str(vpath).replace("\\", "/").strip("/").rpartition("/")
    for a in ARCHIVES:
        if member and archive.lower() == a.lower():
            return a, member
    return None, None


def _members(fs, archive):
    try:
        return list(fs.list_members(archive))
    except FileNotFoundError:
        return []


def _has(fs, archive, name):
    try:
        return fs.has_member(archive, name)
    except FileNotFoundError:
        return False


def members_map(fs):
    """{member name, lower case: [archives that hold it, in slot order]}"""
    out = {}
    for a in ARCHIVES:
        for n in _members(fs, a):
            out.setdefault(n.lower(), []).append(a)
    return out


def list_members(fs):
    """every member name of any anime archive, each once"""
    seen = {}
    for a in ARCHIVES:
        for n in _members(fs, a):
            seen.setdefault(n.lower(), n)
    return list(seen.values())


def used_numbers(fs):
    """every anm number that is a member of any anime archive"""
    out = set()
    for n in list_members(fs):
        digits = n[3:8]
        if n.lower().startswith("anm") and digits.isdigit():
            out.add(int(digits))
    return out


def holders(fs, name):
    """the archives that hold `name`, in slot order"""
    return [a for a in ARCHIVES if _has(fs, a, name)]


def find(fs, name, lang="JP"):
    """the archive the game takes `name` from in text language `lang`, or None"""
    return next((a for a in search_order(lang) if _has(fs, a, name)), None)


def read(fs, name, lang="JP"):
    """logical content of the anime member `name`, from whichever archive holds it; KeyError when none does"""
    a = find(fs, name, lang)
    if a is None:
        raise KeyError(name)
    return fs.read(f"{a}/{name}")


def read_resident(fs, lang="JP"):
    """anm_resident.lzs (JP's unless another language is asked for)"""
    return read(fs, "anm_resident.lzs", lang)
