"""d5view: view and inspect Disgaea 5 skills, sprites and effect models offline (no game, no window).

Runs the kit's own preview pipeline (d5lib.choreo + d5lib.stage + d5gui.skilledit.headless / glrender) into a
native 1280 x 720, 60 Hz picture.  This is a kit render, not a game capture; what the kit models is listed in
docs/D5VIEW.md and d5view.py audit prints what the preview still ignores.

Commands
    skill SKILL OUT          play a skill (magic.dat id) or a script event (--event) to MP4 / GIF / contact sheet
    attack WEAPON OUT        play a normal attack (weapon type 1..8 or sword/fist/spear/bow/gun/axe/staff)
    inspect SKILL            print what the skill does: motions and animations, effect slots, camera, hits, sounds
    sprite SPRITE [OUT]      list a sprite's animations / motions, or render one or more as GIF / MP4 / sheets
    effect EFFECT [OUT]      list or render an Effect.dat model's own animation
    audit                    sweep every vanilla skill and rank the commands the preview does not model

Common options: --game DIR (default: the configured game), --kit DIR (enabled mods' source; default this kit),
--mod DIR (extra mod folder, e.g. a staged pack, even when not installed), --no-mods, --profile NAME.

Examples
    python tools/d5view.py inspect 10533
    python tools/d5view.py skill 10533 out/flonnezilla --gif
    python tools/d5view.py skill 15016500 out/flonnezilla --event --game "/path/to/clean D5"
    python tools/d5view.py attack 1 out/normal-sword
    python tools/d5view.py sprite Killia out/killia --motion 201 --view both
    python tools/d5view.py effect 1418 out/fx1418 --gif
    python tools/d5view.py audit
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

KIT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
if KIT not in sys.path:
    sys.path.insert(0, KIT)

from d5lib import paths  # noqa: E402

VERSION = 1
WEAPON_GRIPS = {"sword": 11, "spear": 12, "bow": 13, "gun": 14, "axe": 15, "staff": 16}
ATTACK_TYPES = {"sword": 1, "fist": 2, "spear": 3, "bow": 4, "gun": 5, "axe": 6, "staff": 7,
                "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "8": 8}
ATTACK_GRIP = {1: 11, 2: None, 3: 12, 4: 13, 5: 14, 6: 15, 7: 16, 8: None}

# commands the preview handles outside d5lib.stage (particles.ParticleSim / sound cues / damage popups / script
# control); a command in these sets is not a missing picture
PARTICLE_OK = {0x4400, 0x4410, 0x4418, 0x4430, 0x4420, 0x4428, 0x4450, 0x4438, 0x4439, 0x4440, 0x44c0, 0x44c8,
               0x4482, 0x4480, 0x4490, 0x44b5, 0x44d0, 0x44d2, 0x44d4, 0x44d6, 0x44d8, 0x44da}
SOUND_OK = set()
HIT_OK = {0x7220}
# readable names (Sorrow research / script_names) for commands outside choreo_commands.json
EXTRA_NAMES = {
    0x3c77: "effect_rotate_local_toward", 0x3cbc: "effect_visible_all", 0x3cbd: "effect_visible_odd",
    0x3cbe: "effect_visible_even", 0x6468: "unit_draw_layer_set", 0x6478: "unit_shadow_size_set",
    0x647c: "unit_shadow_size_fade", 0x6490: "unit_depth_set_ex", 0x6494: "unit_anm_depth_set",
    0x64a0: "unit_overlay_anim_set", 0x64a2: "unit_part_visible_set", 0x6514: "unit_dir_copy_facing",
    0x6515: "unit_appearance_clone", 0x651c: "unit_turn_set_keep_frame", 0x6580: "unit_pose_default",
    0x65b2: "unit_scale2_set", 0x65c0: "unit_rotate3d_set", 0x65d0: "unit_draw_offset_set",
    0x65f1: "palette_index_set", 0x65f2: "palette_slot_set", 0x66a0: "unit_shadow_set",
    0x66ba: "marker_lerp", 0x66c0: "var_set_vector_between", 0x66c5: "var_set_distance",
    0x66ca: "var_set_angle_between", 0x66cc: "var_set_screen_angle", 0x66cf: "var_set_object_angle",
    0x6684: "object_move_path", 0x668a: "object_look_between", 0x6650: "object_orbit",
    0x6648: "object_motion_stop", 0x6730: "unit_face_tile", 0x6738: "unit_face_point",
    0x6740: "unit_face_copy", 0x6750: "unit_face_reset", 0x67f0: "mirror_67f0",
    0x6810: "unit_detach", 0x6820: "model_offset_set", 0x6830: "model_direction_set",
    0x6840: "model_scale_set", 0x6c10: "node_rotate_add_short", 0x6c14: "node_rotate_set_short",
    0x6c18: "node_rotate_add", 0x6c1c: "node_rotate_set", 0x6c20: "node_direction_set",
    0x6c40: "node_scale_set_short", 0x6c44: "node_scale_multiply_short", 0x6c48: "node_scale_set",
    0x6c4c: "node_scale_multiply", 0x6c60: "node_visible_set", 0x6e12: "anm_package_load",
    0x6e16: "anm_package_wait", 0x6e18: "anm_package_release", 0x6e76: "nop_6e76",
    0x78c9: "var_read_indexed", 0x7872: "units_visible_set", 0x7874: "scene_lighting_set",
    0x7878: "screen_filter_set", 0x7880: "ui_fade", 0x7864: "postfx_layer_state",
    0x7228: "unit_battle_action", 0x7221: "unit_hp_percent_add_at",
    0x3200: "camera_follow_target", 0x326a: "camera_rotate_script_relative_eased",
    0x2800: "fade_set_color", 0x2812: "screen_dim_enable", 0x2814: "screen_noise",
    0x283c: "screen_gradient_flip_y", 0x2840: "screen_gradient_restore", 0x2850: "screen_gradient_save",
    0x2860: "screen_frame_overlay", 0x2870: "screen_frame_overlay_color", 0x2890: "screen_radial_blur",
    0x2892: "screen_radial_blur_off", 0x2810: "fade_to",
    0x5020: "scene_tint", 0x5030: "map_visible_set", 0x5050: "map_objects_clear",
    0x5048: "map_object_place", 0x5a00: "player_visible_set", 0x5a10: "player_move",
    0x6401: "unit_appearance_copy_safe", 0x6403: "unit_effect_anim_play", 0x6404: "unit_equip_anim_play",
    0x640d: "motion_anim_preload", 0x640e: "motion_anim_wait", 0x640f: "motion_anim_release",
    0x6430: "unit_colour_group_set", 0x6420: "unit_destroy", 0x6422: "unit_destroy_script_all",
    0x64c8: "effect_anim_preload", 0x64cc: "effect_anim_wait",
    0x44dc: "particle_rotate_set", 0x44de: "particle_rotate_set_eased", 0x4419: "particle_alpha_fade",
    0x44a0: "particle_spawn_full", 0x44b0: "particle_spawn_tracked", 0x44df: "particle_pools_resize",
    0x4442: "particle_world_space_set", 0x4442: "particle_world_space_set",
    0x4180: "actor_move_curve", 0x41a0: "actor_move_abs", 0x41a1: "actor_move_abs_eased",
    0x4148: "actor_motion_reset", 0x3c24: "effect_play_attached_aimed", 0x3c6c: "effect_rotate_toward",
    0x3cf4: "nop_3cf4", 0x3cfd: "nop_3cfd", 0x32a8: "nop_32a8", 0x4644: "sound_nop_4644",
    0x4646: "sound_nop_4646", 0x4620: "message_voice_open", 0x4621: "message_voice_open_parts",
    0x4622: "message_voice_play", 0x4623: "message_voice_play_parts", 0x4626: "message_voice_volume",
    0x4636: "unit_voice_play_group",
    0x7228: "unit_battle_action",
}
NONVISUAL = {0x66c0, 0x66cc, 0x66ca, 0x66c5, 0x66cf, 0x78c9, 0x6e12, 0x6e16, 0x6e18, 0x64c8, 0x64cc, 0x640d,
             0x640e, 0x640f, 0x6580, 0x6810, 0x6820, 0x6830, 0x6840, 0x6422, 0x5050, 0x7808, 0x6e76, 0x3cfd,
             0x32a8, 0x4644, 0x4646, 0x4626, 0x4620, 0x4621, 0x4622, 0x4623, 0x4636, 0x7864, 0x3cf4, 0x7228,
             0x3c98}   # 0x3c98 stores slot+0x22a; 0x14017c640 writes it and nothing reads it

_FONT_CACHE = {}


def font(size=14):
    key = int(size)
    if key not in _FONT_CACHE:
        for p in ("/System/Library/Fonts/Menlo.ttc", "/System/Library/Fonts/Supplemental/Arial.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"):
            if os.path.exists(p):
                try:
                    _FONT_CACHE[key] = ImageFont.truetype(p, key)
                    break
                except Exception:
                    pass
        else:
            _FONT_CACHE[key] = ImageFont.load_default()
    return _FONT_CACHE[key]


def json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    if isinstance(o, Path):
        return str(o)
    return str(o)


def save_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, sort_keys=True, default=json_default)
        f.write("\n")


def cmd_name(cid):
    from d5lib import script
    try:
        n = script.cmd_name(cid)
    except Exception:
        n = f"cmd_{cid:04x}"
    return EXTRA_NAMES.get(cid) or n


def cmd_desc(cid):
    from d5lib import choreo
    try:
        d = choreo.describe(cid)
        if d:
            return d.split("\n")[0]
    except Exception:
        pass
    return ""


def shown_animation(assets, num, aid):
    """the animation an animation id really draws: a flag-5 stub continues with the own animation its key names
    (Assets.chain: 1001 -> 6001); an animation with its own picture stays itself"""
    try:
        r, _t = assets.chain(num, aid, 0)
        return r if r is not None else aid
    except Exception:
        return aid


def shown_info(assets, num, aid):
    sid = shown_animation(assets, num, aid)
    try:
        inf = dict(assets.info(num, sid) or {})
    except Exception:
        inf = {}
    inf["shown"] = sid
    return inf


# ------------------------------------------------------------------------------------------------ environment
def open_env(args):
    from d5lib import gamefs
    game = args.game or paths.require_game_dir()
    if not paths.is_game_dir(game):
        raise SystemExit(f"not a Disgaea 5 game folder: {game}")
    resolver = None
    live = paths.game_dir()
    if live and os.path.abspath(game) == os.path.abspath(live):
        try:
            from d5lib import modsys
            resolver = modsys.Installer(game, args.kit, log=lambda *a: None).backup_resolver
        except Exception:
            resolver = None
    fs = gamefs.GameFS(game, backup_resolver=resolver)
    mods = []
    if not args.no_mods:
        try:
            from d5lib import modsys
            mm = modsys.ModManager(args.kit, profile=args.profile)
            mods = list(mm.enabled_mods())
        except Exception as e:
            print(f"warning: could not read enabled mods from {args.kit}: {e}", file=sys.stderr)
    for p in args.mod or ():
        p = os.path.abspath(os.path.expanduser(p))
        if not os.path.isdir(p):
            raise SystemExit(f"mod folder not found: {p}")
        from d5lib import modsys
        mods.append(modsys.Mod(p))
    return game, fs, mods


def char_rows(fs, mods):
    from d5lib import database, dbpatch
    t = database.load_table("char.dat", fs.read(f"{dbpatch.DB_ARCHIVE}/char.dat"))
    for m in mods:
        try:
            p = m.load_patch("db", "char.dat.json")
            if p:
                dbpatch.apply_patch(t, p)
        except Exception:
            pass
    return t.rows


def resolve_sprite(fs, mods, value):
    """sprite number, or a character/class name substring from char.dat (returns (sprite, matched name))"""
    s = str(value).strip()
    if s.lstrip("-").isdigit():
        n = int(s)
        name = None
        for r in char_rows(fs, mods):
            try:
                if int(r.get("sprite_id") or 0) == n and r.get("name_EN"):
                    name = r.get("name_EN")
                    break
            except Exception:
                continue
        return n, name
    q = s.casefold()
    exact = None
    part = None
    for r in char_rows(fs, mods):
        try:
            sp = int(r.get("sprite_id") or 0)
        except Exception:
            continue
        if sp <= 0:
            continue
        nm = str(r.get("name_EN") or r.get("name_JP") or "")
        if not nm or nm in ("???", "Dummy", "Disgaea RPG"):
            continue
        if nm.casefold() == q and exact is None:
            exact = (sp, nm)
        if q in nm.casefold() and part is None:
            part = (sp, nm)
    hit = exact or part
    if hit is None:
        raise SystemExit(f"no character/class name matches {value!r}")
    return hit


def resolve_weapon(value):
    if value is None:
        return None
    s = str(value).strip().lower()
    if s in ("", "none", "fist", "0"):
        return None
    if s in WEAPON_GRIPS:
        return WEAPON_GRIPS[s]
    try:
        v = int(s)
    except ValueError:
        raise SystemExit(f"unknown weapon {value!r}: use sword, spear, bow, gun, axe, staff or a grip code 11-16")
    if 11 <= v <= 16:
        return v
    if 1 <= v <= 7:
        return ATTACK_GRIP.get(v)
    raise SystemExit(f"weapon grip code must be 11-16 (11 sword ... 16 staff): {value!r}")


def open_headless(args):
    from d5gui.skilledit import headless
    return headless


# ------------------------------------------------------------------------------------------------ timeline report
def timeline_report(view):
    """machine-readable description of a SkillView: motions, effects, camera, screen, hits, sounds, coverage"""
    from d5lib import choreo, particles, script, stage as stg
    tl, sr, sc = view.timeline, view.sr, view.sc
    own_ids = set(sc.tree(view.root)) if hasattr(sc, "tree") else {view.root}
    by_cmd = {}
    unsupported = {}
    unsupported_own = {}
    kinds = {}
    for op in tl.ops:
        c = op.cid
        by_cmd[f"0x{c:04x}"] = by_cmd.get(f"0x{c:04x}", 0) + 1
        kinds[op.kind] = kinds.get(op.kind, 0) + 1
        if c in stg.SIMULATED or c in PARTICLE_OK or c in HIT_OK or c in (0x4610, 0x4612, 0x4618, 0x4630, 0x4632) \
                or c < 0x2000 or op.kind == "control":
            continue
        key = f"0x{c:04x}"
        e = unsupported.setdefault(key, {"name": cmd_name(c), "count": 0, "first_frame": op.frame, "last_frame": op.frame})
        e["count"] += 1
        e["first_frame"] = min(e["first_frame"], op.frame)
        e["last_frame"] = max(e["last_frame"], op.frame)
        if op.eid in own_ids:
            e2 = unsupported_own.setdefault(key, {"name": cmd_name(c), "count": 0, "first_frame": op.frame,
                                                   "last_frame": op.frame, "example_event": op.eid})
            e2["count"] += 1
            e2["first_frame"] = min(e2["first_frame"], op.frame)
            e2["last_frame"] = max(e2["last_frame"], op.frame)
    # actors / motions
    actors = {}
    try:
        st_end = view.sim.at(tl.length)
        actor_ids = sorted(st_end.actors.keys())
    except Exception:
        actor_ids = []
    for a in actor_ids:
        ac = st_end.actors.get(a)
        sp = ac.sprite if ac is not None else None
        entry = {"sprite": sp, "palette": getattr(ac, "palette", 0) if ac is not None else None,
                 "motions": [], "anims": [], "exists_at_end": bool(ac.exists) if ac is not None else None}
        spans = []
        for start, end, motion, op in tl.motions(a):
            if spans and spans[-1]["motion"] == motion and spans[-1]["end"] == start:
                spans[-1]["end"] = end
            else:
                spans.append({"start": start, "end": end, "motion": motion})
        for e in spans:
            motion = e["motion"]
            for label, back in (("front", False), ("back", True)):
                try:
                    aid = sr.assets.anim_for(sp, motion, back) if sp else None
                    inf = shown_info(sr.assets, sp, aid) if (sp and aid is not None) else {}
                    e[label] = {"animation": aid, "shown": inf.get("shown"), "length": inf.get("length")}
                except Exception:
                    e[label] = None
            entry["motions"].append(e)
        for op in tl.ops:
            if op.cid == 0x6500 and choreo.actor_id(op.args[0]) == a:
                entry["anims"].append({"frame": op.frame, "animation": op.args[1]})
        if entry["motions"] or entry["anims"] or a in (choreo.CASTER, choreo.TARGET):
            actors[a] = entry
    # effects
    effect_slots = {}
    slots = sorted({op.slot for op in tl.ops if op.kind == "effect" and op.slot is not None})
    for s in slots:
        clips = tl.clips(s)
        for cl in clips:
            eid = cl.get("effect")
            entry = effect_slots.setdefault(s, {"clips": []})
            cinfo = {"start": cl["start"], "end": cl.get("end"), "effect": eid}
            if eid is not None:
                try:
                    m = sr.assets.model(eid)
                    if m is not None:
                        cinfo["parts"] = len(m.parts)
                        cinfo["anim_length"] = int(m.anim.length) if m.anim else 0
                        cinfo["textures"] = len(m.textures)
                except Exception:
                    pass
            entry["clips"].append(cinfo)
    # sounds, hits, screen, camera
    sounds = []
    for op in tl.ops:
        if op.cid in (0x4610, 0x4612, 0x4618, 0x4630, 0x4632):
            sounds.append({"frame": op.frame, "command": f"0x{op.cid:04x}", "name": cmd_name(op.cid),
                           "args": [int(v) if isinstance(v, (int, np.integer)) else v for v in op.args]})
    hits = [{"frame": f, "actor": int(a) if isinstance(a, (int, np.integer)) else a, "percent": p}
            for f, a, p in getattr(st_end, "hits", [])]
    camera_ops = {}
    for op in tl.ops:
        if op.kind == "camera":
            k = f"0x{op.cid:04x}"
            camera_ops[k] = camera_ops.get(k, 0) + 1
    screen_frames = []
    for op in tl.ops:
        if op.cid in (0x2800, 0x2810, 0x2812, 0x2814, 0x2820, 0x2830, 0x2832, 0x2834, 0x2835, 0x2838, 0x283a,
                      0x283c, 0x2840, 0x2850, 0x2860, 0x2870, 0x2890, 0x2892, 0x5020, 0x5030):
            screen_frames.append({"frame": op.frame, "command": f"0x{op.cid:04x}", "name": cmd_name(op.cid),
                                  "args": [int(v) if isinstance(v, (int, np.integer)) else v for v in op.args]})
    return {
        "skill": view.skill, "name": view.name, "root": view.root, "length_ticks": tl.length,
        "length_seconds": round(tl.length / 60.0, 3), "events": sorted(own_ids),
        "ops_total": len(tl.ops), "ops_by_kind": kinds,
        "unsupported": unsupported, "unsupported_own": unsupported_own,
        "actors": actors, "effects": {str(k): v for k, v in effect_slots.items()},
        "hits": hits, "sounds": sounds, "camera_commands": camera_ops,
        "screen_commands": screen_frames,
    }


def print_report(rep, verbose=False):
    print(f"{rep['name']}  (skill {rep['skill']}  root {rep['root']})  {rep['length_ticks']} ticks = "
          f"{rep['length_seconds']:.2f} s at 60 Hz  ·  {rep['ops_total']} commands")
    print(f"events in tree: {', '.join(str(e) for e in rep['events'][:20])}"
          + (" ..." if len(rep["events"]) > 20 else ""))
    if rep["unsupported_own"]:
        print("preview ignores in this skill's own events:")
        for k, v in sorted(rep["unsupported_own"].items(), key=lambda kv: -kv[1]["count"])[:24]:
            print(f"  0x{k[2:]:>4} {v['name']:<28} {v['count']:5d} ops  frames {v['first_frame']}..{v['last_frame']}")
    else:
        print("preview ignores no command in this skill's own events")
    if rep["unsupported"]:
        n_other = sum(v["count"] for k, v in rep["unsupported"].items() if k not in rep["unsupported_own"])
        print(f"  (+{n_other} preview-ignored ops in shared helpers)")
    print("actors:")
    from d5lib.skillmotions import MOTION_BASE
    for aid, a in rep["actors"].items():
        print(f"  actor {aid}  sprite {a['sprite']}  palette {a['palette']}")
        for m in a["motions"]:
            f = (m.get("front") or {}).get("animation")
            b = (m.get("back") or {}).get("animation")
            fl = (m.get("front") or {}).get("length")
            gone = f is not None and f - 1 not in (m["motion"] * 10, MOTION_BASE.get(m["motion"]))
            print(f"    frames {m['start']:4d}-{m['end']:4d}  motion {m['motion']:3d}  front {f} ({fl} f)"
                  f"  back {b}" + ("  <- the sprite has no such motion: the game shows its first animation" if gone else ""))
        for an in a["anims"]:
            print(f"    frame {an['frame']:4d}  animation {an['animation']}")
        if not a["motions"] and not a["anims"]:
            print("    (no motion commands)")
    if rep["effects"]:
        print("effects:")
        for s, e in sorted(rep["effects"].items(), key=lambda kv: int(kv[0])):
            for c in e["clips"]:
                extra = f"  parts {c.get('parts')}  model {c.get('anim_length')} f" if "parts" in c else ""
                print(f"  slot {int(s):3d} {c['start']:4d}-{c['end']}  effect {c['effect']}{extra}")
    if rep["hits"]:
        print("hits: " + ", ".join(f"f{h['frame']} actor {h['actor']} {h['percent']}%" for h in rep["hits"][:12])
              + (" ..." if len(rep["hits"]) > 12 else ""))
    if rep["sounds"]:
        by = {}
        for s in rep["sounds"]:
            by[s["name"]] = by.get(s["name"], 0) + 1
        print("sound cues: " + ", ".join(f"{k} x{v}" for k, v in sorted(by.items())) + f"  (first at frame "
              f"{rep['sounds'][0]['frame']})")
    if verbose:
        print("commands by count:")
        for k, v in sorted(rep["unsupported"].items(), key=lambda kv: -kv[1]["count"]):
            print(f"  0x{k[2:]:>4} {v['name']:<28} {v['count']:5d} ops  frames {v['first_frame']}..{v['last_frame']}")


# ------------------------------------------------------------------------------------------------ media output
def ffmpeg_exe():
    return shutil.which("ffmpeg")


class VideoOut:
    """stream RGB frames to an ffmpeg H.264 MP4 (optionally also PNG frames, GIF, contact sheet handled by caller)"""

    def __init__(self, path, w, h, fps, ffmpeg=None):
        self.path = str(path)
        self.w, self.h, self.fps = int(w), int(h), float(fps)
        exe = ffmpeg or ffmpeg_exe()
        if not exe:
            raise RuntimeError("ffmpeg not found: cannot write MP4 (use --no-media or install ffmpeg)")
        self.exe = exe
        # H.264 yuv420p needs even output dimensions: pad odd sprite sheets by one pixel in the filter graph
        vf = ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"] if (self.w % 2 or self.h % 2) else []
        cmd = [exe, "-y", "-v", "error", "-f", "rawvideo", "-pixel_format", "rgb24",
               "-video_size", f"{self.w}x{self.h}", "-framerate", f"{self.fps:g}", "-i", "-", *vf,
               "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", self.path]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.n = 0

    def write(self, rgb):
        rgb = np.ascontiguousarray(rgb, np.uint8)
        if rgb.shape[:2] != (self.h, self.w):
            raise ValueError(f"frame shape {rgb.shape} != {(self.h, self.w)}")
        try:
            self.proc.stdin.write(rgb.tobytes())
        except BrokenPipeError:
            err = self.proc.stderr.read().decode("utf-8", "replace").strip()
            raise RuntimeError(f"ffmpeg stopped taking frames: {err or 'unknown error'}")
        self.n += 1

    def close(self):
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        err = self.proc.stderr.read().decode("utf-8", "replace")
        rc = self.proc.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg failed ({rc}): {err.strip()}")
        return self.path


def mp4_to_gif(mp4, gif, fps=30, width=640):
    exe = ffmpeg_exe()
    if not exe:
        raise RuntimeError("ffmpeg not found: cannot write GIF")
    vf = (f"fps={fps:g},scale={int(width)}:-1:flags=neighbor,split[s0][s1];"
          f"[s0]palettegen=max_colors=255:stats_mode=diff[p];[s1][p]paletteuse=dither=none")
    r = subprocess.run([exe, "-y", "-v", "error", "-i", str(mp4), "-vf", vf, "-loop", "0", str(gif)],
                       capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg gif failed: " + r.stderr.decode("utf-8", "replace").strip())
    return str(gif)


def label_image(rgb, text, height=24, fg=(240, 240, 240), bg=(18, 18, 22)):
    """PIL RGB frame with a caption bar above it"""
    im = Image.fromarray(np.ascontiguousarray(rgb, np.uint8), "RGB")
    out = Image.new("RGB", (im.width, im.height + height), bg)
    out.paste(im, (0, height))
    d = ImageDraw.Draw(out)
    d.text((6, 4), text, fill=fg, font=font(max(11, height - 10)))
    return out


def sheet_image(samples, cols, cell_w=None, label_h=22):
    """samples: [(caption, RGB np array)] -> PIL RGB contact sheet (cells scaled with nearest)"""
    cols = max(1, min(int(cols), len(samples)))
    ims = []
    for cap, rgb in samples:
        im = Image.fromarray(np.ascontiguousarray(rgb, np.uint8), "RGB")
        if cell_w and im.width != cell_w:
            hh = max(1, int(round(im.height * cell_w / im.width)))
            im = im.resize((cell_w, hh), Image.NEAREST)
        ims.append(im)
    cw = max(im.width for im in ims)
    ch = max(im.height for im in ims) + label_h
    rows = (len(ims) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cw, rows * ch), (14, 14, 18))
    d = ImageDraw.Draw(sheet)
    for k, (im, (cap, _)) in enumerate(zip(ims, samples)):
        x, y = (k % cols) * cw, (k // cols) * ch
        sheet.paste(im, (x + (cw - im.width) // 2, y + label_h))
        d.text((x + 4, y + 3), cap, fill=(235, 235, 235), font=font(14))
    return sheet


def tick_caption(tick, extra=""):
    return f"{extra}tick {tick}  ·  {tick / 60.0:.2f} s"


def sample_evenly(ticks, n):
    if n <= 0 or not ticks:
        return []
    if n >= len(ticks):
        return list(ticks)
    idx = sorted({int(round(i * (len(ticks) - 1) / (n - 1))) for i in range(n)})
    return [ticks[i] for i in idx]


# ------------------------------------------------------------------------------------------------ skill
def make_view_for(args, skill=None, event=None, gl=None):
    game, fs, mods = open_env(args)
    from d5gui.skilledit import headless
    caster, cname = resolve_sprite(fs, mods, args.caster)
    target, tname = resolve_sprite(fs, mods, args.target)
    weapon = resolve_weapon(getattr(args, "weapon", None))
    map_id = 0 if getattr(args, "flat", False) else (getattr(args, "map", None) if getattr(args, "map", None) is not None else 101)
    v = headless.SkillView(gl, fs, mods, skill=skill, event=event, caster=caster, target=target, facing=args.facing,
                           distance=args.dist, map_id=map_id, panel=getattr(args, "panel", None),
                           show_area=bool(getattr(args, "area", False)), show_grid=False,
                           enemies=getattr(args, "enemies", None) or None, weapon=weapon, width=args.width,
                           height=args.height)
    v.caster_name, v.target_name = cname, tname
    v.weapon_type = weapon
    v.game, v.fs, v.mods = game, fs, mods
    return v


def add_view_args(p):
    p.add_argument("--caster", default="10", help="caster sprite number or character/class name (default Killia)")
    p.add_argument("--target", default="2010", help="target sprite number or name (default Prinny)")
    p.add_argument("--facing", type=int, default=0, choices=(0, 1, 2, 3), help="skill facing ($60201)")
    p.add_argument("--dist", type=float, default=1.0, help="panels to the cursor (skills with a range) / target")
    p.add_argument("--map", type=int, default=None, help="battle map id (default 101; 0 = flat stage)")
    p.add_argument("--flat", action="store_true", help="flat stage without a battle map")
    p.add_argument("--panel", default=None, help="caster panel on the map: I,J")
    p.add_argument("--enemies", default=None, help="enemy panels: all, or x,y;x,y (sideways,forward from the caster)")
    p.add_argument("--area", action="store_true", help="draw the editor's hit-panel overlay (off: the game hides it)")
    p.add_argument("--weapon", default=None, help="weapon in the caster's hand: sword/spear/bow/gun/axe/staff")
    p.add_argument("--size", default="1280x720", help="picture size WxH (default 1280x720 = the game's 720p)")


def do_skill(args, skill=None, event=None, out=None, default_weapon=None):
    out = Path(out or args.out)
    out.mkdir(parents=True, exist_ok=True)
    w, h = (int(v) for v in args.size.lower().split("x"))
    args.width, args.height = w, h
    if default_weapon is not None and not getattr(args, "weapon", None):
        args.weapon = default_weapon
    from d5gui.skilledit import headless
    gl = headless.GL()
    v = make_view_for(args, skill=skill, event=event, gl=gl)
    if event is not None and 12000100 <= int(event) <= 12000800 and int(event) % 100 == 0:
        wt = (int(event) - 12000000) // 100
        wt_name = next((k.capitalize() for k, vv in ATTACK_TYPES.items() if vv == wt and not k.isdigit()), str(wt))
        v.name = f"Normal attack · {wt_name}"
    tl = v.timeline
    start = max(0, int(args.start))
    end = min(tl.length, int(args.end if args.end is not None else tl.length))
    every = max(1, int(args.every))
    ticks = list(range(start, end + 1, every))
    if not ticks:
        raise SystemExit("empty tick range")
    fps = 60.0 / every
    # output flags
    want_mp4 = not args.no_mp4
    want_gif = bool(args.gif)
    ff = ffmpeg_exe()
    if (want_mp4 or want_gif) and not ff:
        print("warning: ffmpeg not found; writing the contact sheet only", file=sys.stderr)
        want_mp4 = want_gif = False
    frames_dir = Path(args.frames_dir) if args.frames_dir else None
    if frames_dir:
        frames_dir.mkdir(parents=True, exist_ok=True)
    mp4_path = out / "preview.mp4"
    tmp_mp4 = None
    video = None
    if want_mp4:
        video = VideoOut(mp4_path, w, h, fps, ff)
    elif want_gif:
        tmp_mp4 = out / ".preview_tmp.mp4"
        video = VideoOut(tmp_mp4, w, h, fps, ff)
    sheet_ticks = set(sample_evenly(ticks, int(args.sheet_n))) if int(args.sheet_n) > 0 else set()
    sheet_frames = {}
    t0 = time.time()
    for i, t in enumerate(ticks):
        rgb = v.paint(t)
        if video is not None:
            video.write(rgb)
        if frames_dir is not None:
            Image.fromarray(rgb, "RGB").save(frames_dir / f"f{t:05d}.png")
        if t in sheet_ticks:
            sheet_frames[t] = rgb.copy()
        if args.progress and (i + 1) % max(1, len(ticks) // 10) == 0:
            print(f"  {i + 1}/{len(ticks)} ticks", file=sys.stderr)
    elapsed = time.time() - t0
    outputs = {}
    if video is not None:
        video.close()
        if want_mp4:
            outputs["mp4"] = str(mp4_path)
        else:
            mp4_for_gif = tmp_mp4
    if want_gif:
        gif_path = out / "preview.gif"
        src = mp4_path if want_mp4 else tmp_mp4
        mp4_to_gif(src, gif_path, fps=min(args.gif_fps, fps), width=args.gif_width)
        outputs["gif"] = str(gif_path)
        if not want_mp4 and tmp_mp4 and tmp_mp4.exists():
            tmp_mp4.unlink()
    if sheet_ticks and not args.no_sheet:
        samples = [(tick_caption(t, f"{v.name} · "), sheet_frames[t]) for t in sample_evenly(ticks, int(args.sheet_n))
                   if t in sheet_frames]
        cell_w = int(round(w * args.sheet_scale))
        sh = sheet_image(samples, int(args.sheet_cols), cell_w=cell_w)
        sp = out / "sheet.png"
        sh.save(sp)
        outputs["sheet"] = str(sp)
    if frames_dir:
        outputs["frames"] = str(frames_dir)
    rep = timeline_report(v)
    manifest = {
        "tool": "d5view", "version": VERSION, "kind": "skill", "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "skill": v.skill, "name": v.name, "root": v.root, "game": v.game,
        "mods": [os.path.basename(getattr(m, "folder", str(m))) for m in v.mods],
        "caster": v.sr.caster_sprite, "caster_name": v.caster_name, "target": v.sr.target_sprite,
        "target_name": v.target_name, "weapon": v.weapon_type, "facing": v.sr.facing, "map": v.map_id,
        "area_overlay": bool(v.sr.show_area), "targets": [list(p) for p in v.target_panels],
        "rendered": {"start": start, "end": end, "step": every, "fps": fps, "ticks": len(ticks),
                     "size": [w, h], "seconds": round(elapsed, 2)},
        "outputs": outputs, "report": rep,
    }
    save_json(out / "manifest.json", manifest)
    print(f"{v.name} ({v.skill or ('event ' + str(v.root))}) · {tl.length} ticks · rendered {len(ticks)} frames "
          f"({w}x{h}, {fps:g} fps) in {elapsed:.1f} s")
    if v.target_panels:
        print(f"targets {v.target_panels}  area: {v.area_desc or 'none'}")
    for k, p in outputs.items():
        print(f"  {k}: {p}")
    print(f"  manifest: {out / 'manifest.json'}")
    return manifest


def cmd_skill(args):
    if args.event:
        return do_skill(args, skill=None, event=int(args.skill), out=args.out)
    sid = int(args.skill) if str(args.skill).isdigit() else None
    if sid is None:
        raise SystemExit("SKILL must be a magic.dat skill id (use --event for a script event id)")
    return do_skill(args, skill=sid, event=None, out=args.out)


def cmd_attack(args):
    wt = ATTACK_TYPES.get(str(args.weapon_type).strip().lower())
    if wt is None:
        raise SystemExit("WEAPON must be 1..8 or sword/fist/spear/bow/gun/axe/staff")
    ev = 12000000 + 100 * wt
    if not args.weapon:
        args.weapon = ATTACK_GRIP.get(wt)
    return do_skill(args, skill=None, event=ev, out=args.out)


def cmd_inspect(args):
    w, h = (int(v) for v in args.size.lower().split("x"))
    args.width, args.height = w, h
    if args.event:
        v = make_view_for(args, event=int(args.skill), gl=None)
    else:
        v = make_view_for(args, skill=int(args.skill), gl=None)
    rep = timeline_report(v)
    if args.json:
        print(json.dumps(rep, indent=2, sort_keys=True, default=json_default))
    else:
        print_report(rep, verbose=args.verbose)
    if args.save:
        save_json(args.save, rep)


# ------------------------------------------------------------------------------------------------ sprite viewer
def motion_anim(assets, num, motion, back=False):
    return assets.anim_for(num, motion, back)


def do_sprite(args):
    game, fs, mods = open_env(args)
    from d5gui.skilledit import glrender
    num, cname = resolve_sprite(fs, mods, args.sprite)
    mods_list = mods
    from d5gui.skilledit import headless
    owner_read = headless.owner_read_for(mods_list)
    assets = glrender.Assets(fs, mods_list, owner_read)
    a, ids = assets.sprite(num)
    if a is None or not ids:
        raise SystemExit(f"sprite {num} not found")
    ids = sorted(ids)
    watch = resolve_weapon(args.weapon)

    def info_row(aid):
        inf = assets.info(num, aid) or {}
        shown = shown_animation(assets, num, aid)
        sinf = assets.info(num, shown) or inf
        try:
            assets.chain(num, aid, 0)
            ch = assets.anim_info.get(("chain", num, aid), (None, None))
        except Exception:
            ch = (None, None)
        loop = sinf.get("loop")
        return {"id": aid, "shown": shown, "length": sinf.get("length"), "own_length": inf.get("length"),
                "loop": list(loop) if loop else None, "layers": sinf.get("layers"),
                "chain_to": ch[1], "chain_at": ch[0]}

    rows = [info_row(aid) for aid in ids]
    listing = {"sprite": num, "name": cname, "animations": rows}
    if args.motions:
        mot = []
        for m in range(0, 301):
            f = motion_anim(assets, num, m, False)
            b = motion_anim(assets, num, m, True)
            # only list motions with an animation of their own / shared-map numbered one
            ids0 = assets.sprite(num)[1]
            own = any(x in ids0 for x in (m * 10 + 1, m * 10 + 7)) or m in (109, 151)
            if own:
                mot.append({"motion": m, "front": f, "back": b,
                            "front_length": shown_info(assets, num, f).get("length") if f else None})
        listing["motions"] = mot
    if args.json:
        print(json.dumps(listing, indent=2, sort_keys=True, default=json_default))
    elif args.list or not (args.anim or args.motion or args.all):
        print(f"sprite {num} {cname or ''}  ·  {len(ids)} animations  ·  {len(a.textures)} textures, "
              f"{len(a.palettes)} palettes")
        print(f"{'anim':>6} {'shown':>6} {'frames':>6} {'loop':>10} {'layers':>6} {'chain':>16}")
        for r in rows:
            loop = f"{r['loop'][0]}-{r['loop'][1]}" if r["loop"] else "-"
            ch = f"{r['chain_to']}@{r['chain_at']}" if r["chain_to"] is not None else "-"
            print(f"{r['id']:>6} {r['shown']:>6} {str(r['length'] or 0):>6} {loop:>10} {str(r['layers'] or 0):>6} {ch:>16}")
        if args.motions:
            print("\nmotions:")
            for m in listing.get("motions", []):
                print(f"  motion {m['motion']:>3}: front {m['front']} ({m['front_length']} f)  back {m['back']}")
    if args.save_listing:
        save_json(args.save_listing, listing)
    if not args.out or not (args.anim or args.motion or args.all):
        if args.motions and not args.list and not args.json and (args.anim or args.motion or args.all):
            for m in listing.get("motions", []):
                print(f"  motion {m['motion']:>3}: front {m['front']} ({m['front_length']} f)  back {m['back']}")
        return listing
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    # build jobs: each job = list of panels [(aid, view_label)]
    jobs = []
    if args.anim:
        for s in str(args.anim).split(","):
            s = s.strip()
            if not s:
                continue
            aid = int(s)
            if aid not in ids:
                raise SystemExit(f"sprite {num} has no animation {aid} (has: {', '.join(map(str, ids))})")
            jobs.append((f"anim{aid}", [(aid, "anim")]))
    if args.motion is not None:
        m = int(args.motion)
        f = motion_anim(assets, num, m, False)
        b = motion_anim(assets, num, m, True)
        if args.view == "front":
            jobs.append((f"motion{m}_front", [(f, "front")]))
        elif args.view == "back":
            jobs.append((f"motion{m}_back", [(b, "back")]))
        else:
            jobs.append((f"motion{m}", [(f, "front"), (b, "back")]))
    if args.all:
        for aid in ids:
            jobs.append((f"anim{aid}", [(aid, "anim")]))
    if not jobs:
        return listing
    gl = headless.GL()
    zoom = args.zoom
    manifest_jobs = []
    n_sheet_total = max(1, int(args.sheet_n))
    for jobname, panels in jobs:
        # pre-compute items per frame
        from d5lib import grips
        ranges = []
        shown = []
        for aid, view in panels:
            sid = shown_animation(assets, num, aid)
            shown.append(sid)
            if jobname.startswith("anim") and len(panels) == 1:
                inf = assets.info(num, aid) or {}
            else:
                inf = assets.info(num, sid) or {}
            loop = inf.get("loop")
            end = int(loop[1]) if loop and loop[1] else int(inf.get("length") or 1)
            ranges.append(max(1, end))
        n = max(ranges)
        frames_items = []
        all_for_bounds = []
        wfile = assets.weapon(watch) if watch else None
        for t in range(n):
            panel_items = []
            for (aid, view), sid, rng in zip(panels, shown, ranges):
                tt = t % rng if rng < n and rng > 0 else min(t, rng - 1)
                if jobname.startswith("anim") and len(panels) == 1:
                    # an explicit animation id: draw that animation as authored (no clock chain, no fallback)
                    try:
                        items = grips.evaluate(assets.file_of(num, aid), aid, tt, wfile, watch or 16, nested=True)
                    except Exception:
                        items = []
                else:
                    items = assets.sprite_items(num, aid, tt, watch)
                    if not items:
                        for fb in (6001, 1001, 1, 11):
                            if fb != aid and fb in ids:
                                items = assets.sprite_items(num, fb, tt, watch)
                                if items:
                                    break
                panel_items.append(items)
                all_for_bounds.append(items)
            frames_items.append(panel_items)
        bounds = headless.sprite_bounds(all_for_bounds)
        if zoom is None:
            span = max(bounds[2] - bounds[0], bounds[3] - bounds[1])
            zoom = 2 if span <= 260 else 1
        # compose panels to natural frames (raw for the sheet; with per-panel caption bars for the video)
        raw_frames = []
        comp_frames = []
        for t, panel_items in enumerate(frames_items):
            ims = []
            for (aid, view), items in zip(panels, panel_items):
                # weapon items always use palette 0, body items use the chosen colour variant (as glrender does)
                wfile = assets.weapon(watch) if watch else None
                im = headless.compose_items(items, bounds, scale=zoom, palette=args.palette, resample="nearest",
                                            zero_palette_for=wfile)
                # neutral background + foot line at sprite y=0
                bg = Image.new("RGBA", im.size, (32, 38, 44, 255))
                d = ImageDraw.Draw(bg)
                y0 = (0 - bounds[1]) * zoom
                x0 = (0 - bounds[0]) * zoom
                d.line((0, int(round(y0)), bg.width, int(round(y0))), fill=(180, 60, 60, 255), width=1)
                d.line((int(round(x0)), 0, int(round(x0)), bg.height), fill=(90, 90, 110, 255), width=1)
                bg.alpha_composite(im)
                ims.append(bg.convert("RGB"))
            ph = max(p.height for p in ims)
            pw = sum(p.width for p in ims)
            raw = Image.new("RGB", (pw, ph), (32, 38, 44))
            x = 0
            for p in ims:
                raw.paste(p, (x, 0))
                x += p.width
            raw_frames.append(raw)
            panes = []
            for (aid, view), im in zip(panels, ims):
                cap = f"sprite {num} {cname or ''} · {jobname} · {view} · f{t} ({t / 60.0:.2f}s)"
                panes.append(label_image(np.asarray(im), cap, height=22))
            ph2 = max(p.height for p in panes)
            row = Image.new("RGB", (pw, ph2), (18, 18, 22))
            x = 0
            for p in panes:
                row.paste(p, (x, 0))
                x += p.width
            comp_frames.append(row)
        # sheet (raw panels, one caption per cell; side by side = front | back)
        idxs = sample_evenly(list(range(n)), min(n_sheet_total, n))
        cols = min(int(args.sheet_cols or 4), max(1, len(idxs)))
        suffix = " · front | back" if len(panels) > 1 else ""
        sh = sheet_image([(f"{jobname} · f{t} ({t / 60.0:.2f}s){suffix}", np.asarray(raw_frames[t]))
                          for t in idxs], cols)
        sp = out / f"sprite{num:05d}_{jobname}_sheet.png"
        sh.save(sp)
        # video + gif
        w0, h0 = comp_frames[0].size
        outputs = {"sheet": str(sp)}
        fps = float(args.fps)
        step = max(1, int(round(60.0 / fps)))
        # use ffmpeg to encode the composed PIL frames as raw RGB; simple direct pipe
        exe = ffmpeg_exe()
        if exe and not args.no_mp4:
            mp4 = out / f"sprite{num:05d}_{jobname}.mp4"
            vo = VideoOut(mp4, w0, h0, 60.0 / step, exe)
            for t in range(0, n, step):
                vo.write(np.asarray(comp_frames[t]))
            vo.close()
            outputs["mp4"] = str(mp4)
            if args.gif:
                g = out / f"sprite{num:05d}_{jobname}.gif"
                gifw = min(args.gif_width, max(160, w0))
                mp4_to_gif(mp4, g, fps=min(30, 60.0 / step), width=gifw)
                outputs["gif"] = str(g)
        elif args.gif:
            print("warning: ffmpeg not found; no GIF/MP4 written", file=sys.stderr)
        manifest_jobs.append({"job": jobname, "panels": [{"animation": aid, "shown": sid, "view": view}
                                                           for (aid, view), sid in zip(panels, shown)],
                              "frames": n, "size": [w0, h0], "outputs": outputs})
        print(f"sprite {num} {cname or ''} · {jobname}: {n} frames @ 60 Hz -> {', '.join(outputs.values())}")
    manifest = {"tool": "d5view", "version": VERSION, "kind": "sprite", "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "sprite": num, "name": cname, "game": game, "mods": [os.path.basename(getattr(m, "folder", str(m))) for m in mods],
                "listing": listing, "jobs": manifest_jobs}
    save_json(out / "manifest.json", manifest)
    return manifest


# ------------------------------------------------------------------------------------------------ effect viewer
def effect_bounds(m):
    from d5lib import fxmodel
    pts = []
    length = int(m.anim.length) if m.anim else 0
    steps = range(0, max(1, length + 1), max(1, length // 12 or 1))
    for t in steps:
        try:
            poses = m.pose(t)
        except Exception:
            poses = []
        for pi, nm, alpha in poses:
            if pi >= len(m.parts):
                continue
            if nm is None:
                nm = np.eye(4)
            N3, T = nm[:3, :3], nm[:3, 3]
            for g in m.parts[pi]:
                pts.append((g.pos @ N3.T + T) * fxmodel.MODEL_TO_SCRIPT)
    if not pts:
        return np.zeros(3), 1.0
    p = np.concatenate(pts)
    lo, hi = p.min(0), p.max(0)
    c = (lo + hi) / 2.0
    r = float(np.linalg.norm(hi - lo) / 2.0)
    return c, max(r, 1.0)


def effect_frames(eid, fs, mods, owner_read, gl, w, h, ticks, every):
    """yield (tick, rgb) for an Effect.dat model's own animation on a neutral dark stage"""
    from d5lib import battlemap
    from d5lib import stage as stg
    from d5lib import skills
    from d5gui.skilledit import glrender
    members = skills.effect_members(fs.read)
    assets = glrender.Assets(fs, mods, owner_read, members)
    m = assets.model(eid)
    if m is None:
        raise SystemExit(f"effect {eid} could not be loaded")
    c, r = effect_bounds(m)
    setup = stg.Setup(caster_sprite=None, target_sprite=None, facing=0, distance=1.0, targets=[(120.0, 0.0, 0.0)],
                      heights={})
    st = stg.Stage(setup)
    st.actors = {}
    st.screen.back.to(np.array([[0.055, 0.06, 0.085]] * 4))
    st.screen.map_color.to([1.0, 1.0, 1.0, 0.0])
    sl = st.slot(0)
    sl.effect = int(eid)
    sl.shown = True
    sl.drawn = True
    sl.frame = 0.0
    sl.step = 1.0
    sl.size = 1.0
    sl.pos.to([0.0, 0.0, 0.0], 0)
    sl.scale.to([1.0, 1.0, 1.0], 0)
    sl.rot.to([0.0, 0.0, 0.0], 0)
    sl.rot2.to([0.0, 0.0, 0.0], 0)
    sl.nscale.to([1.0, 1.0, 1.0], 0)
    sl.color.to([1.0, 1.0, 1.0, 1.0], 0)
    sl.attached = None
    # fit the camera around the model (GameView expects the target in script units and the distance in map units;
    # model coords are map units, script units = model units * 10)
    from d5lib import stage as s2
    lens = 1500.0
    p11 = s2.lens_p11(lens)
    aspect = w / float(h)
    st.cam.target.to([float(c[0]), float(c[1]), float(c[2])], 0)
    st.cam.lens.to([lens], 0)
    dist = max(1.0, (r / 10.0) * p11 * 1.12)   # r is in script units; the camera distance is in map units
    st.cam.dist.to([dist], 0)
    st.cam.rot.to([math.radians(30.0), math.radians(-45.0), 0.0], 0)
    rnd = glrender.GLRenderer(assets)
    rnd.show_grid = False
    rnd.show_area = False
    rnd.map = None
    fbo = gl.target(w, h)
    for t in ticks:
        sl.frame = float(t)
        fbo.bind()
        rnd.paint(gl.fns, w, h, st, stg.GameView(st, aspect))
        rgb = gl.read(fbo, w, h)
        fbo.release()
        yield t, rgb


def do_effect(args):
    game, fs, mods = open_env(args)
    eid = int(args.effect)
    from d5lib import skills
    from d5gui.skilledit import headless, glrender
    owner_read = headless.owner_read_for(mods)
    members = skills.effect_members(fs.read)
    o = None
    try:
        o = skills.effect_model(fs.read, eid, members, mods)
    except Exception as e:
        raise SystemExit(f"effect {eid}: {e}")
    if o is None:
        raise SystemExit(f"effect {eid} is not in Effect.dat")
    m = glrender.ModelGPU(eid, o)
    meta = {"id": eid, "textures": [], "parts": len(m.parts), "meshes": sum(len(p) for p in m.parts),
            "anim": None}
    for i, t in enumerate(o.textures):
        meta["textures"].append({"index": i, "format": "indexed" if getattr(t, "indexed", lambda: False)() else "argb",
                                 "width": getattr(t, "width", None), "height": getattr(t, "height", None),
                                 "layers": m.tex_layers[i] if i < len(m.tex_layers) else 1})
    if m.anim is not None:
        meta["anim"] = {"length": int(m.anim.length), "loop": getattr(m.anim, "loop", None),
                        "nodes": len(getattr(m.anim, "nodes", []))}
    listing = {"effect": eid, "model": meta}
    if args.json:
        print(json.dumps(listing, indent=2, sort_keys=True, default=json_default))
    if not args.out:
        if not args.json:
            print(f"effect {eid}: {meta['parts']} parts / {meta['meshes']} meshes, {len(meta['textures'])} textures, "
                  f"animation {meta['anim']}")
            for t in meta["textures"]:
                print("  texture {index}: {format} {width}x{height} ({layers} layer(s))".format(**t))
        if args.save_listing:
            save_json(args.save_listing, listing)
        return listing
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    w, h = (int(v) for v in args.size.lower().split("x"))
    total = int(m.anim.length) if m.anim is not None else 0
    every = max(1, int(args.every))
    start, end = max(0, int(args.start)), min(total, int(args.end if args.end is not None else total))
    ticks = list(range(start, end + 1, every)) or [0]
    gl = headless.GL()
    fps = 60.0 / every
    want_mp4 = not args.no_mp4
    want_gif = bool(args.gif)
    ff = ffmpeg_exe()
    if (want_mp4 or want_gif) and not ff:
        print("warning: ffmpeg not found; writing the contact sheet only", file=sys.stderr)
        want_mp4 = want_gif = False
    video = None
    tmp = None
    mp4 = out / "preview.mp4"
    if want_mp4:
        video = VideoOut(mp4, w, h, fps, ff)
    elif want_gif:
        tmp = out / ".preview_tmp.mp4"
        video = VideoOut(tmp, w, h, fps, ff)
    sheet_ticks = set(sample_evenly(ticks, int(args.sheet_n))) if int(args.sheet_n) > 0 else set()
    sheet_frames = {}
    t0 = time.time()
    for t, rgb in effect_frames(eid, fs, mods, owner_read, gl, w, h, ticks, every):
        if video is not None:
            video.write(rgb)
        if t in sheet_ticks:
            sheet_frames[t] = rgb.copy()
    elapsed = time.time() - t0
    outputs = {}
    if video is not None:
        video.close()
        if want_mp4:
            outputs["mp4"] = str(mp4)
    if want_gif:
        g = out / "preview.gif"
        mp4_to_gif(mp4 if want_mp4 else tmp, g, fps=min(args.gif_fps, fps), width=args.gif_width)
        outputs["gif"] = str(g)
        if not want_mp4 and tmp and tmp.exists():
            tmp.unlink()
    if sheet_ticks and not args.no_sheet:
        samples = [(tick_caption(t, f"effect {eid} · "), sheet_frames[t])
                   for t in sample_evenly(ticks, int(args.sheet_n)) if t in sheet_frames]
        sh = sheet_image(samples, int(args.sheet_cols), cell_w=int(round(w * args.sheet_scale)))
        sp = out / "sheet.png"
        sh.save(sp)
        outputs["sheet"] = str(sp)
    manifest = {"tool": "d5view", "version": VERSION, "kind": "effect",
                "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "game": game,
                "mods": [os.path.basename(getattr(mm, "folder", str(mm))) for mm in mods], "listing": listing,
                "rendered": {"start": ticks[0], "end": ticks[-1], "step": every, "fps": fps, "ticks": len(ticks),
                             "size": [w, h], "seconds": round(elapsed, 2)}, "outputs": outputs}
    save_json(out / "manifest.json", manifest)
    print(f"effect {eid} · {len(ticks)} frames ({w}x{h}, {fps:g} fps) in {elapsed:.1f} s")
    for k, p in outputs.items():
        print(f"  {k}: {p}")
    return manifest


# ------------------------------------------------------------------------------------------------ audit
def cmd_audit(args):
    game, fs, mods = open_env(args)
    from d5lib import choreo, database, dbpatch, skills, stage as stg
    sc = skills.with_mods(fs, mods)
    t = database.load_table("magic.dat", fs.read(f"{dbpatch.DB_ARCHIVE}/magic.dat"))
    sids = [int(r["id"]) for r in t.rows]
    names = {int(r["id"]): (r.get("name_EN") or r.get("name_JP") or "") for r in t.rows}
    tally = {}
    tally_own = {}
    rows = []
    with_root = 0
    for sid in sids:
        root = sc.root_of(sid)
        if root is None or root < 15000000:
            continue
        with_root += 1
        tree = set(sc.tree(root))
        try:
            tl = choreo.simulate(sc.ev, root, choreo.Context(loading=True, in_battle=(10, 2010)))
        except Exception as e:
            rows.append({"skill": sid, "name": names.get(sid, ""), "error": str(e)})
            continue
        miss = {}
        for op in tl.ops:
            c = op.cid
            if c in stg.SIMULATED or c in PARTICLE_OK or c in HIT_OK or c in (0x4610, 0x4612, 0x4618, 0x4630, 0x4632):
                continue
            if c < 0x2000 or op.kind == "control" or c in NONVISUAL:
                continue
            if op.eid in tree:
                miss[c] = miss.get(c, 0) + 1
                tally_own[c] = tally_own.get(c, 0) + 1
                tally.setdefault(c, set()).add(sid)
        rows.append({"skill": sid, "name": names.get(sid, ""), "root": root, "length": tl.length,
                     "ops": len(tl.ops), "unsupported": {f"0x{c:04x}": n for c, n in sorted(miss.items())}})
    ranked = []
    for c, n in sorted(tally_own.items(), key=lambda kv: -kv[1]):
        ranked.append({"command": f"0x{c:04x}", "name": cmd_name(c), "description": cmd_desc(c),
                       "own_ops": n, "skills": len(tally[c]), "skill_ids": sorted(tally[c])[:40]})
    report = {"game": game, "mods": [os.path.basename(getattr(m, "folder", str(m))) for m in mods],
              "skills": with_root, "ranked": ranked,
              "skills_fully_modelled": sum(1 for r in rows if "error" not in r and not r.get("unsupported")),
              "rows": rows}
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True, default=json_default))
    else:
        print(f"{with_root} vanilla skills with a 15xxxxxx choreography · {report['skills_fully_modelled']} have no "
              f"unmodelled visual command in their own events")
        print(f"{'cmd':>6} {'own ops':>8} {'skills':>6}  name")
        for r in ranked[:args.limit]:
            print(f"{r['command']:>6} {r['own_ops']:>8} {r['skills']:>6}  {r['name']:<30} {r['description'][:70]}")
    if args.save:
        save_json(args.save, report)
    return report


# ------------------------------------------------------------------------------------------------ CLI
def add_common(p):
    p.add_argument("--game", default=None, help="Disgaea 5 folder (default: the configured game / Steam install)")
    p.add_argument("--kit", default=KIT, help="kit folder whose enabled mods are used (default: this checkout)")
    p.add_argument("--profile", default=None, help="profile name/id for enabled mods (default: active profile)")
    p.add_argument("--mod", action="append", default=[], metavar="DIR",
                   help="extra mod folder to overlay (repeatable; works for a staged pack not installed)")
    p.add_argument("--no-mods", action="store_true", help="ignore the kit's enabled mods")
    p.add_argument("--verbose", action="store_true", help="more detail")


def build_parser():
    ap = argparse.ArgumentParser(prog="d5view", description=__doc__.split("\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    add_common(common)

    p = sub.add_parser("skill", parents=[common], help="render a skill or script event to MP4/GIF/sheet")
    p.add_argument("skill", help="magic.dat skill id, or a script event id with --event")
    p.add_argument("out", help="output folder")
    p.add_argument("--event", action="store_true", help="SKILL is a raw script event id (e.g. 15016500)")
    add_view_args(p)
    p.add_argument("--start", type=int, default=0, help="first tick (0 = start)")
    p.add_argument("--end", type=int, default=None, help="last tick (default: the skill's length)")
    p.add_argument("--every", type=int, default=1, help="render every Nth tick (default 1 = 60 fps)")
    p.add_argument("--no-mp4", action="store_true", help="do not write preview.mp4")
    p.add_argument("--gif", action="store_true", help="also write preview.gif")
    p.add_argument("--gif-fps", type=float, default=30.0)
    p.add_argument("--gif-width", type=int, default=640)
    p.add_argument("--frames-dir", default=None, help="also save every rendered frame as PNG here")
    p.add_argument("--no-sheet", action="store_true")
    p.add_argument("--sheet-n", type=int, default=16, help="frames on the contact sheet (0: none)")
    p.add_argument("--sheet-cols", type=int, default=4)
    p.add_argument("--sheet-scale", type=float, default=0.5, help="contact sheet cell size / frame size")
    p.add_argument("--progress", action="store_true")
    p.set_defaults(func=cmd_skill)

    p = sub.add_parser("attack", parents=[common], help="render a normal attack (12000x00 event) for a weapon type")
    p.add_argument("weapon_type", help="1..8 or sword/fist/spear/bow/gun/axe/staff")
    p.add_argument("out")
    add_view_args(p)
    p.add_argument("--start", type=int, default=0)
    p.add_argument("--end", type=int, default=None)
    p.add_argument("--every", type=int, default=1)
    p.add_argument("--no-mp4", action="store_true")
    p.add_argument("--gif", action="store_true")
    p.add_argument("--gif-fps", type=float, default=30.0)
    p.add_argument("--gif-width", type=int, default=640)
    p.add_argument("--frames-dir", default=None)
    p.add_argument("--no-sheet", action="store_true")
    p.add_argument("--sheet-n", type=int, default=16)
    p.add_argument("--sheet-cols", type=int, default=4)
    p.add_argument("--sheet-scale", type=float, default=0.5)
    p.add_argument("--progress", action="store_true")
    p.set_defaults(func=cmd_attack)

    p = sub.add_parser("inspect", parents=[common], help="print what a skill does (no rendering)")
    p.add_argument("skill")
    p.add_argument("--event", action="store_true", help="SKILL is a raw script event id")
    add_view_args(p)
    p.add_argument("--json", action="store_true")
    p.add_argument("--save", default=None, help="also write the report JSON to this file")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("sprite", parents=[common], help="list or render a sprite's animations/motions")
    p.add_argument("sprite", help="sprite number or character/class name")
    p.add_argument("out", nargs="?", default=None)
    p.add_argument("--list", action="store_true", help="list animations")
    p.add_argument("--motions", action="store_true", help="list motion numbers -> animations")
    p.add_argument("--anim", default=None, help="animation id, or comma separated ids")
    p.add_argument("--motion", type=int, default=None, help="motion number (front/back animation)")
    p.add_argument("--all", action="store_true", help="render every animation of the sprite")
    p.add_argument("--view", choices=("both", "front", "back"), default="both")
    p.add_argument("--weapon", default=None, help="weapon in the hand: sword/spear/bow/gun/axe/staff")
    p.add_argument("--palette", type=int, default=0, help="colour variant (0 = default)")
    p.add_argument("--zoom", type=int, default=None, help="integer pixel zoom (default 2 for small sprites)")
    p.add_argument("--fps", type=float, default=60.0)
    p.add_argument("--no-mp4", action="store_true")
    p.add_argument("--gif", action="store_true")
    p.add_argument("--gif-width", type=int, default=640)
    p.add_argument("--sheet-n", type=int, default=12)
    p.add_argument("--sheet-cols", type=int, default=4)
    p.add_argument("--json", action="store_true")
    p.add_argument("--save-listing", default=None)
    p.set_defaults(func=do_sprite)

    p = sub.add_parser("effect", parents=[common], help="list or render an Effect.dat model's own animation")
    p.add_argument("effect")
    p.add_argument("out", nargs="?", default=None)
    p.add_argument("--json", action="store_true")
    p.add_argument("--save-listing", default=None)
    p.add_argument("--start", type=int, default=0)
    p.add_argument("--end", type=int, default=None)
    p.add_argument("--every", type=int, default=1)
    p.add_argument("--size", default="1280x720")
    p.add_argument("--no-mp4", action="store_true")
    p.add_argument("--gif", action="store_true")
    p.add_argument("--gif-fps", type=float, default=30.0)
    p.add_argument("--gif-width", type=int, default=640)
    p.add_argument("--no-sheet", action="store_true")
    p.add_argument("--sheet-n", type=int, default=16)
    p.add_argument("--sheet-cols", type=int, default=4)
    p.add_argument("--sheet-scale", type=float, default=0.5)
    p.set_defaults(func=do_effect)

    p = sub.add_parser("audit", parents=[common], help="rank preview gaps over every vanilla skill")
    p.add_argument("--json", action="store_true")
    p.add_argument("--save", default=None)
    p.add_argument("--limit", type=int, default=40)
    p.set_defaults(func=cmd_audit)
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    main()
