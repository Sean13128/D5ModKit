"""D1CLIVE1 (live result 2026-12-25): Angelic Gospel (29221) showed no light effect at all.

Cause, from the engine: D5 3c80 (script_cmd_effect_color 0x14017cd20) only MULTIPLIES the model's vertex colour (slot colour x vertex colour,
x2 range). A D1C scene spawns its light while the group's alpha is still 0 and a later 24 tweens it up; the converter baked the model with
alpha 0 and wrote the later 3c80 as "199 %" of that: 0 x anything = 0, the light never appears.
Rule: a group alpha of 0 at the spawn is baked as 100 %, the slot starts at the group's real colour (3c80 [slot, 0, 100, 100, 100, 0]) and the
later 24 takes it up by ratio(want, 100). The description of an attack with its own converted scene no longer names the stand-in's animation."""
import struct

from d5lib import d1cscene as C
from tests.test_d1crebuild2 import cmds, lower, spawn6f
from tests.test_d1cscene_backdrop import end, wait

ROUND7 = dict(new_cmds=True, body_cmds=True, round6=True, round7=True, light_rule=True)   # round 13: the rule is an option (default off), the builder names the attacks


def colour24(group, ticks, r, g, b, a):
    return (0x24, struct.pack("<HHBBBBhhh", group, ticks, r, g, b, a, 0, 0, 0))


def fade_in_scene():
    """group 1 starts at alpha 0, an instance spawns into it, then a 24 fades the group to alpha 80 % over 20 ticks"""
    return [colour24(1, 0, 100, 100, 100, 0), spawn6f(1), wait(10), colour24(1, 20, 100, 100, 100, 80), wait(30), end()]


def test_a_group_alpha_of_zero_is_floored_for_the_model_and_the_tint_lookup():
    low = lower(fade_in_scene(), **ROUND7)
    assert low.floor_alpha((1.0, 1.0, 1.0, 0.0)) == (1.0, 1.0, 1.0, 1.0)
    assert low.floor_alpha((1.0, 0.0, 1.0, 0.5)) == (1.0, 0.0, 1.0, 0.5)        # only a zero alpha; other tints as before
    assert lower(fade_in_scene(), **{**ROUND7, "light_rule": False}).floor_alpha((1.0, 1.0, 1.0, 0.0)) == (1.0, 1.0, 1.0, 0.0)


def test_the_slot_starts_invisible_and_the_24_fades_it_up_from_the_100_percent_model():
    c80 = cmds(lower(fade_in_scene(), **ROUND7), 0x3C80)
    assert c80[0][1][1:] == [0, 100, 100, 100, 0]          # at the spawn: the slot carries the group's alpha 0
    assert c80[1][1][1:] == [20, 100, 100, 100, 80]        # the fade-in: 80 % of the 100 % model, not 199 % of a 0 % one
    assert all(a[5] != 199 for _t, a in c80)


def test_round_6_and_earlier_stay_as_they_were():
    c80 = cmds(lower(fade_in_scene(), **{**ROUND7, "light_rule": False}), 0x3C80)
    assert len(c80) == 1 and c80[0][1][1:] == [20, 100, 100, 100, 199]      # the dead 199 % of a model baked at 0


def test_a_group_with_alpha_never_zero_is_untouched():
    body = [colour24(1, 0, 100, 100, 100, 100), spawn6f(1), wait(10), colour24(1, 20, 100, 100, 100, 50), wait(30), end()]
    on, off = cmds(lower(body, **ROUND7), 0x3C80), cmds(lower(body, **{**ROUND7, "light_rule": False}), 0x3C80)
    assert on == off and len(on) == 1


def test_description_names_the_own_animation():
    t = "Unique:%sA Disgaea 1 special. Animation: D5's Evil Healing."
    assert C.own_animation_text(t) == "Unique:%sA Disgaea 1 special. Animation: Disgaea 1's own."
    assert C.own_animation_text("Unique:%sPlain text") == "Unique:%sPlain text"
    assert C.own_animation_text(None) is None
