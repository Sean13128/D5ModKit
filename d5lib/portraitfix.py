"""Status / cut-in portraits (anm 10000 + id: one 336 x 1080 ARGB picture) and their background.

A portrait is made from a picture with a plain white background (a Disgaea RPG cut-in, or the user's own), whose
background is made transparent (imgtools.background_mask) and which is then fitted to the texture.  Telling the white
background from white clothes is a guess; the portrait fixer (d5gui/portraitfix.py) lets the user mark what is
background, starting from that guess, and builds the portrait again from the original picture.

Kept in the mod, next to the portrait:
    patches/characters/portrait_<anm>.json   {"source": "<file name>" or "drpg:<Disgaea RPG cut-in>", "fit": "frame",
                                             "framing": {"zoom": 1.0, "dx": 0.0, "dy": 0.0}}
        fit "frame": imgtools.portrait_placement (fills the texture when the proportions match, else scaled to the
        texture's width, top kept) moved by the user's framing; "cover": the old rule (scaled to cover); "stretch".
    patches/characters/portrait_<anm>.png    the user's own original picture (Disgaea RPG cut-ins are found again)
    patches/characters/portrait_mask_<anm>.png   the background the user marked (white = transparent), source size
"""
import json
import os

import numpy as np
from PIL import Image

from . import anm, imgtools

THUMB = (20, 64)                                    # cut-in thumbnails for finding a portrait's source


def _dir(mod):
    return os.path.join(mod.patches_dir, "characters")


def _vp(anm_id):
    return f"Anime/ANM_HI_JP.dat/anm{int(anm_id):05d}.lzs"


def info_path(mod, anm_id):
    return os.path.join(_dir(mod), f"portrait_{int(anm_id)}.json")


def mask_path(mod, anm_id):
    return os.path.join(_dir(mod), f"portrait_mask_{int(anm_id)}.png")


def load_info(mod, anm_id):
    try:
        with open(info_path(mod, anm_id), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def remember_source(mod, anm_id, image, fit="cover", framing=None):
    """note where portrait anm_id came from: a Disgaea RPG cut-in by name, anything else copied into the mod.
    framing: the user's zoom / position (kept only when it isn't the default, so the fixer rebuilds it the same)"""
    os.makedirs(_dir(mod), exist_ok=True)
    src = None
    if isinstance(image, str) and os.path.exists(image):
        p = os.path.normpath(image)
        parts = p.replace("\\", "/").split("/")
        from . import drpgcutin
        if len(parts) >= 2 and parts[-2] in ("Cut-Ins", "Cutins") and not drpgcutin.is_own(p):   # made-from-illustration files are copied into the mod
            src = "drpg:" + parts[-1]
    if src is None:
        img = Image.open(image) if isinstance(image, str) else image
        name = f"portrait_{int(anm_id)}.png"
        img.convert("RGBA").save(os.path.join(_dir(mod), name))
        src = name
    info = {"source": src, "fit": fit}
    if framing is not None and not imgtools.is_default_framing(framing):
        info["framing"] = imgtools.portrait_framing(framing)
    with open(info_path(mod, anm_id), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    try:
        os.remove(mask_path(mod, anm_id))                 # a new picture: the old marks don't fit it
    except OSError:
        pass


def _drpg_cutins(roots=None):
    from . import drpg
    out = {}
    for root in roots or drpg.ROOTS:
        for sub in (("Characters", "Cut-Ins"), ("Cutins",)):
            d = os.path.join(root, *sub)
            if os.path.isdir(d):
                for f in os.listdir(d):
                    if f.lower().endswith(".png") and f not in out:
                        out[f] = os.path.join(d, f)
    return out


def source_path(mod, anm_id, roots=None, fallback=None):
    """the original picture of portrait anm_id when it is known (remember_source), else None"""
    info = load_info(mod, state_anm(mod, anm_id, fallback))
    s = info.get("source")
    if not s:
        return None
    if s.startswith("drpg:"):
        return _drpg_cutins(roots).get(s[5:])
    p = os.path.join(_dir(mod), s)
    return p if os.path.exists(p) else None


def _thumbs(cache_dir, roots=None):
    """(names, paths, thumbs N x 64 x 20 x 3) of every Disgaea RPG cut-in, cached"""
    files = _drpg_cutins(roots)
    names = sorted(files)
    path = os.path.join(cache_dir, "drpg_cutin_thumbs.npz")
    try:
        z = np.load(path, allow_pickle=False)
        if list(z["names"]) == names:
            return names, [files[n] for n in names], z["thumbs"]
    except (OSError, ValueError, KeyError):
        pass
    th = np.zeros((len(names), THUMB[1], THUMB[0], 3), np.uint8)
    for i, n in enumerate(names):
        try:
            th[i] = np.asarray(Image.open(files[n]).convert("RGB").resize(THUMB, Image.BILINEAR))
        except OSError:
            pass
    os.makedirs(cache_dir, exist_ok=True)
    np.savez_compressed(path, names=np.array(names), thumbs=th)
    return names, [files[n] for n in names], th


def find_drpg_source(portrait, cache_dir, roots=None, limit=14.0):
    """the Disgaea RPG cut-in a portrait (RGBA picture) was made from: the closest one over its drawn pixels ->
    path, or None when none is close"""
    names, paths, th = _thumbs(cache_dir, roots)
    if not len(names):
        return None
    p = np.asarray(portrait.convert("RGBA").resize(THUMB, Image.BILINEAR)).astype(np.float32)
    drawn = p[:, :, 3] > 250
    if drawn.sum() < 50:
        return None
    d = np.abs(th[:, drawn, :].astype(np.float32) - p[drawn, :3][None]).mean(axis=(1, 2))
    i = int(np.argmin(d))
    return paths[i] if d[i] <= limit else None


def load_portrait(mod, anm_id):
    """(AnmFile, RGBA picture) of the mod's portrait anm_id"""
    a = anm.load(mod.read_file(_vp(anm_id)))
    return a, anm.texture_to_image(a, 0).convert("RGBA")


def state_anm(mod, anm_id, fallback=None):
    """the anm whose remembered state (original picture, fit, framing, background marks) applies to anm_id: anm_id
    when it has a remembered picture, else `fallback` when that one has (an older save kept all of it on the slot
    block).  Reads only; nothing is written until the fixer saves."""
    anm_id = int(anm_id)
    if fallback is not None and int(fallback) != anm_id:
        fallback = int(fallback)
        if not load_info(mod, anm_id).get("source") and load_info(mod, fallback).get("source"):
            return fallback
    return anm_id


def load_framing(mod, anm_id, fallback=None):
    """the framing the user gave portrait anm_id (the default one when there is none)"""
    return imgtools.portrait_framing(load_info(mod, state_anm(mod, anm_id, fallback)).get("framing"))


# What the game shows of the 336 x 1080 portrait texture, as fractions (left, top, right, bottom) of it.
#   cut-in strip: the whole texture.  Source: the Status screen / unit-card windows draw the full-bleed strip
#   (LIVE1127LOOK-REPORT: FUN_14021BEF0 gives the picture's block, the windows draw it as is; DD2CUTIN1: the game's
#   own strips fill all 336 x 1080), and the exe scales it by 0.67 (scalepatch).  Disgaea 5 shows no cut-in during
#   a skill.
#   status window: the Status screen clips the portrait to a window (docs/OUTFITS.md).  Measured live in OUTFITPORTLIVE1
#   (coordinate-chart trial): texture x 4..327, y 12..~1008.  The lower-right corner is rounded below y ~820 and the
#   Lv / EXP overlay covers y 940..1008 (STATUS_OVERLAY).
CUTIN_STRIP = (0.0, 0.0, 1.0, 1.0)
STATUS_OVERLAY = (0.012, 0.870, 0.973, 0.933)   # the Lv / EXP strip over the window's bottom (y 940..1008)
STATUS_WINDOW = (0.012, 0.011, 0.973, 0.933)    # texture x 4..327, y 12..1008 of 336 x 1080


def preview_image(src, tex_size=(336, 1080), framing=None, scale=0.5, background=None, legacy=False):
    """what the portrait texture will hold for picture `src` (PIL RGBA, background already handled) with `framing`,
    drawn on `background` (RGB tuple, or None for a checkerboard) with the guides of what the game shows ->
    RGB PIL image of tex_size * scale.  Cut-in strip: the whole image's border; status window: STATUS_WINDOW
    when it is known."""
    from PIL import ImageDraw
    tex = imgtools.fit_portrait_image(src, tex_size, framing, legacy)
    w, h = tex.size
    if background is None:
        yy, xx = np.indices((h, w))
        back = Image.fromarray((150 + (((yy // 16) + (xx // 16)) % 2) * 60).astype(np.uint8)).convert("RGBA")
    else:
        back = Image.new("RGBA", (w, h), tuple(background) + (255,))
    back.alpha_composite(tex)
    out = back.convert("RGB")
    d = ImageDraw.Draw(out)
    d.rectangle([0, 0, w - 1, h - 1], outline=(255, 230, 0), width=3)                      # the cut-in strip
    if STATUS_WINDOW:
        l, t, r, b = STATUS_WINDOW
        d.rounded_rectangle([l * w, t * h, r * w - 1, b * h - 1], radius=(b - 820 / 1080) * h, outline=(0, 220, 255),
                            width=3, corners=(False, False, True, False))       # lower-right corner rounded below y~820
        ol, ot, orr, ob = STATUS_OVERLAY
        d.rectangle([ol * w, ot * h, orr * w - 1, ob * h - 1], outline=(0, 220, 255), width=1)   # Lv / EXP covers this
    return out.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)


def is_drpg_cutin(src):
    """a Disgaea RPG cut-in (260 x 836: a close-up on pure white, cut off at the sides and bottom)"""
    if src.size == (260, 836):
        return True
    rgb = np.asarray(src.convert("RGB"))
    return abs(src.size[0] / src.size[1] - 260 / 836) < 0.01 and (rgb[0].min(1) >= 246).mean() > 0.6


def auto_mask(src):
    """the background as the kit guesses it (with the Disgaea RPG settings for their cut-ins)"""
    m = imgtools.background_mask(src, **imgtools.DRPG) if is_drpg_cutin(src) else imgtools.background_mask(src)
    return np.zeros(src.size[::-1], bool) if m is None else m


def current_mask(mod, anm_id, src, portrait=None, fit="cover", framing=None, fallback=None):
    """the background of the portrait as it is now, in the source picture's pixels: the user's marks when there are
    any, else read back from the portrait's transparency (the picture was placed by `fit` / `framing`)"""
    p = mask_path(mod, state_anm(mod, anm_id, fallback))
    if os.path.exists(p):
        m = np.asarray(Image.open(p).convert("L").resize(src.size, Image.NEAREST)) >= 128
        return m
    if portrait is None:
        portrait = load_portrait(mod, anm_id)[1]
    al = np.asarray(portrait)[:, :, 3]
    tw, th = portrait.size
    if fit in ("cover", "frame"):
        w, h, x0, y0 = imgtools.portrait_placement(src.size, (tw, th), framing if fit == "frame" else None,
                                                   legacy=fit == "cover")
        canvas = np.full((h, w), 255, np.uint8)             # what the texture doesn't show counts as kept
        cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(tw, x0 + w), min(th, y0 + h)
        if cx1 > cx0 and cy1 > cy0:
            canvas[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0] = al[cy0:cy1, cx0:cx1]
        back = np.asarray(Image.fromarray(canvas).resize(src.size, Image.NEAREST))
    else:
        back = np.asarray(Image.fromarray(al).resize(src.size, Image.NEAREST))
    return back < 128


def build(src, mask, tex_size, fit="cover", framing=None):
    """the portrait texture picture: `src` with `mask` transparent, fitted like the kit fits portraits"""
    img = imgtools.apply_background(src, mask)
    if fit == "cover":
        return imgtools.fit_portrait_image(img, tex_size, legacy=True)
    if fit == "frame":
        return imgtools.fit_portrait_image(img, tex_size, framing)
    return img.resize(tex_size, Image.LANCZOS)


def save(mod, anm_id, src, mask, source=None, fit="cover", keep_marks=True, framing=None):
    """write portrait anm_id built from `src` with `mask` (and keep the marks, the framing, and where the picture
    came from).  A framing makes the fit "frame" (an old "cover" portrait is rebuilt by the new rule)."""
    if fit == "cover" and framing is not None:
        fit = "frame"
    a, _ = load_portrait(mod, anm_id)
    t = a.textures[0]
    img = build(src, mask, (t.width, t.height), fit, framing)
    if t.indexed:
        raise ValueError("this portrait is a paletted picture; only full-colour portraits can be fixed")
    old = bytes(t.data)
    data = anm._rgba_to_argb(np.asarray(img)).tobytes()
    t.data = data
    mod.write_file(_vp(anm_id), a.to_bytes())
    # its copies (an outfit's portrait by slot and by sprite number, set_cutin) get the same picture
    for other in twins(mod, anm_id, old):
        b = anm.load(mod.read_file(_vp(other)))
        b.textures[0].data = data
        mod.write_file(_vp(other), b.to_bytes())
    os.makedirs(_dir(mod), exist_ok=True)
    if keep_marks:
        Image.fromarray((np.asarray(mask, bool) * 255).astype(np.uint8)).save(mask_path(mod, anm_id))
    info = load_info(mod, anm_id)
    want = None if framing is None or imgtools.is_default_framing(framing) else imgtools.portrait_framing(framing)
    if info.get("source") and (info.get("fit") != fit or info.get("framing") != want):
        info["fit"] = fit                                 # what the portrait was just built with
        info.pop("framing", None)
        if want:
            info["framing"] = want
        with open(info_path(mod, anm_id), "w", encoding="utf-8") as f:
            json.dump(info, f, indent=1)
    if source is not None and not info.get("source"):
        info = {"fit": fit}
        if want:
            info["framing"] = want
        parts = os.path.normpath(source).replace("\\", "/").split("/")
        from . import drpgcutin
        if len(parts) >= 2 and parts[-2] in ("Cut-Ins", "Cutins") and not drpgcutin.is_own(source):   # made-from-illustration files are copied into the mod
            info["source"] = "drpg:" + parts[-1]
        else:
            name = f"portrait_{int(anm_id)}.png"
            src.convert("RGBA").save(os.path.join(_dir(mod), name))
            info["source"] = name
        with open(info_path(mod, anm_id), "w", encoding="utf-8") as f:
            json.dump(info, f, indent=1)
    return img


def inherit_state(mod, dst, src, force=False):
    """a portrait saved before the drawn copy kept its own state: when anm `dst` has no remembered picture, give it
    anm `src`'s (picture, framing, fit, marks); force: even when it has its own.  Returns True when something was copied."""
    if (load_info(mod, dst).get("source") and not force) or not load_info(mod, src).get("source"):
        return False
    import shutil
    info = dict(load_info(mod, src))
    name = info["source"]
    if not name.startswith("drpg:"):
        new = f"portrait_{int(dst)}.png"
        try:
            shutil.copyfile(os.path.join(_dir(mod), name), os.path.join(_dir(mod), new))
        except OSError:
            return False
        info["source"] = new
    with open(info_path(mod, dst), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=1)
    if os.path.exists(mask_path(mod, src)):
        shutil.copyfile(mask_path(mod, src), mask_path(mod, dst))
    return True


def twins(mod, anm_id, data=None):
    """other portraits of the mod holding the same picture as anm_id (or as texture bytes `data`)"""
    if data is None:
        data = bytes(anm.load(mod.read_file(_vp(anm_id))).textures[0].data)
    out = []
    for n in portraits_of(mod):
        if n == int(anm_id):
            continue
        try:
            t = anm.load(mod.read_file(_vp(n))).textures[0]
        except Exception:
            continue
        if len(t.data) == len(data) and bytes(t.data) == data:
            out.append(n)
    return out


def portraits_of(mod):
    """the full-colour portraits (anm 10000 .. 29999, 336 x 1080) a mod has -> sorted anm ids"""
    out = []
    for f in mod.list_files():
        base = f.rsplit("/", 1)[-1]
        if not (base.startswith("anm") and base.endswith(".lzs")):
            continue
        n = base[3:-4]
        if n.isdigit() and 10000 <= int(n) < 30000:
            out.append(int(n))
    return sorted(out)
