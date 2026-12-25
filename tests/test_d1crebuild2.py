"""D1CREBUILD1 (round 2): the fall stopped at the ground (6600 after a non-zero gravity), op 64 (= 65), ops 74 / cf
(attached bounded spawn) and the current-place reference of a move. Synthetic scripts, no private source needed.
Each test names the source relation; the floor tests fail on the round-1 kit (no 6600 anywhere)."""
import struct

from d5lib import d1cscene as C
from tests.test_d1cscene_backdrop import make_script, wait, end, helper, H0

CASTER = 0x65
FX = {7: dict(d5=9000, frames=20)}


def gravity(actor, v):
    return (0x2D, struct.pack("<Hh", actor, v))


def move(op, actor, rel, x, y, z, ticks, mode=0):
    return (op, struct.pack("<HHhhhHB", actor, rel, x, y, z, ticks, mode))


def spawn74(anchor, layer=3, start=2, stop=9, size=100, speed=100, op=0x74, ext=None):
    a = struct.pack("<HHhhhHHBHH", 7, anchor, 10, -20, 30, size, speed, layer, start, stop)
    return (op, (struct.pack("<H", ext) + a) if ext is not None else a)


def lower(events, **kw):
    sc = C.Script(make_script({2000005: events}))
    run = C.Run(sc, 2000005, quadrant=0)
    kw.setdefault("open_cmds", True)
    kw.setdefault("effects", FX)
    return C.Lowering({}, {}, **kw).run(run)


def cmds(low, cid):
    return [(t, a) for t, c, a, _w in low.out if c == cid]


# ------------------------------------------------------------ the fall
def test_gravity_is_followed_by_enrol():
    low = lower([gravity(CASTER, -100), wait(4), end()], body_cmds=True)
    assert cmds(low, 0x6610)[0] == (0, [C.D5_CASTER, -100])
    assert (0, [C.D5_CASTER, 1]) in cmds(low, 0x6600)      # at the tick of the gravity: the ground stops the fall


def test_end_of_scene_restore_is_enrolled_too():
    low = lower([gravity(CASTER, 0), wait(4), end()], body_cmds=True)
    restore = [x for x in cmds(low, 0x6610) if x[1] == [C.D5_CASTER, -100]]
    assert restore and (restore[-1][0], [C.D5_CASTER, 1]) in cmds(low, 0x6600)


def test_zero_gravity_alone_is_not_enrolled():
    low = lower([gravity(CASTER, 0), wait(4), end()], body_cmds=True)
    assert (0, [C.D5_CASTER, 1]) not in cmds(low, 0x6600)


def test_every_non_zero_gravity_has_an_enrol_on_the_same_actor():
    low = lower([gravity(CASTER, -100), wait(3), gravity(0xCA, 50), wait(2), end()], body_cmds=True)
    enrolled = {tuple(a) for _t, a in cmds(low, 0x6600)}
    for _t, a in cmds(low, 0x6610):
        if a[1] != 0:
            assert (a[0], 1) in enrolled


def test_body_cmds_off_is_unchanged():
    low = lower([gravity(CASTER, -100), end()], body_cmds=False)
    assert not cmds(low, 0x6610) and not cmds(low, 0x6600)


# ------------------------------------------------------------ 64
def test_64_is_lowered_like_65():
    a = lower([move(0x65, CASTER, C.TARGET, 10, 20, 30, 8), end()], new_cmds=True)
    b = lower([move(0x64, CASTER, C.TARGET, 10, 20, 30, 8), end()], new_cmds=True)
    assert cmds(a, 0x6642) == cmds(b, 0x6642) and cmds(b, 0x6642)


def test_64_jump_mode_one_lands_on_the_map():
    low = lower([move(0x64, CASTER, C.TARGET, 10, 20, 30, 8, 1), end()], new_cmds=True, body_cmds=True)
    assert cmds(low, 0x6642)[0][1][-1] == 1


def test_64_not_carried_without_the_option():
    low = lower([move(0x64, CASTER, C.TARGET, 10, 20, 30, 8), end()])
    assert not cmds(low, 0x6642)
    assert any(r["op"].startswith("64") for r in low.ledger())


# ------------------------------------------------------------ current place
BODY = [helper(0x40), move(0x65, 0x40, CASTER, 0, 100, 0, 5), wait(6), move(0x65, CASTER, 0x40, 0, 0, 0, 5), end()]


def test_current_place_off_keeps_the_base_place():
    assert cmds(lower(BODY, new_cmds=False, body_cmds=True), 0x6642)[1][1][1] == H0


# ------------------------------------------------------------ 74 / cf
def test_74_is_an_attached_bounded_spawn():
    s = cmds(lower([spawn74(CASTER), end()], new_cmds=True), 0x3C22)
    assert len(s) == 1
    slot, anchor, x, y, z, size, rate, once, start, stop = s[0][1][:10]
    assert (anchor, x, y, z, size, rate, once, start, stop) == (C.D5_CASTER, 10, 20, 30, 1000, 1000, 1, 2, 9)


def test_cf_has_the_extra_leading_word():
    a = lower([spawn74(CASTER), end()], new_cmds=True)
    b = lower([spawn74(CASTER, op=0xCF, ext=3), end()], new_cmds=True)
    assert cmds(a, 0x3C22) == cmds(b, 0x3C22) and cmds(a, 0x3C22)


def test_74_layer_is_one_byte():
    # layer byte 3 then start 2: read as a u16 the layer would be 0x0203 and start / end would shift by a byte
    assert cmds(lower([spawn74(CASTER, layer=3, start=2)], new_cmds=True), 0x3C22)[0][1][8] == 2


def test_74_aimed_form_is_listed_not_guessed():
    low = lower([spawn74(10000 + CASTER), end()], new_cmds=True)
    assert not cmds(low, 0x3C22)
    assert any("aimed" in r["why"] for r in low.ledger())


def test_74_off_by_default():
    assert not cmds(lower([spawn74(CASTER), end()]), 0x3C22)


# ------------------------------------------------------------ round 3: places read as a place (camera aim, placed effect)
def aim(actor, y=0):
    return (0x2C, struct.pack("<HhhhH", actor, 0, y, 0, 0))


def test_camera_aim_at_an_unmoved_unit_is_unchanged():
    body = [helper(0x40), wait(2), aim(0x40), end()]
    assert cmds(lower(body, new_cmds=True, body_cmds=True), 0x3210)[0][1][0] == H0


# ------------------------------------------------------------ round 4: HOME place (+0x178 / +0x1d0 / +0x180), not the current one
def c8(sub, value):
    return (0xC8, struct.pack("<H", sub) + int(value).to_bytes(3, "little"))


def aimed(body):
    return cmds(lower(body, new_cmds=True, body_cmds=True), 0x3210)


def test_helper_moved_in_0_ticks_has_its_home_there():
    # shared end of 64 / 65: a scene helper moved in 0 ticks takes home = destination; 2c then aims at the destination
    a = aimed([helper(0x40), move(0x65, 0x40, CASTER, 0, 100, 0, 0), wait(2), aim(0x40), end()])
    assert a[0][1][:4] == [C.D5_CASTER, 0, -100, 0]        # the caster's start place + the move's offset (y up)


def test_helper_moved_over_time_keeps_its_home_at_the_start():
    a = aimed([helper(0x40), move(0x65, 0x40, CASTER, 0, 100, 0, 5), wait(9), aim(0x40), end()])
    assert a[0][1][:4] == [H0, 0, 0, 0]                   # a move that takes ticks does not change HOME


def test_real_unit_moved_keeps_its_home():
    a = aimed([move(0x65, CASTER, C.TARGET, 40, 0, 0, 0), wait(2), aim(CASTER), end()])
    assert a[0][1][:4] == [C.D5_CASTER, 0, 0, 0]          # the caster and the target are not scene helpers


def test_move_relative_to_a_home_moved_helper_uses_its_home():
    body = [helper(0x40), move(0x65, 0x40, CASTER, 10, 100, 20, 0), wait(2), move(0x65, CASTER, 0x40, 1, 2, 3, 6), end()]
    m = cmds(lower(body, new_cmds=True, body_cmds=True), 0x6642)
    assert m[1][1][:5] == [C.D5_CASTER, C.D5_CASTER, 11, -100 - 2, 23]    # the helper's home + the offset, anchor = start place


def test_sub_0x21_makes_the_current_place_the_home():
    body = [helper(0x40), move(0x65, 0x40, CASTER, 0, 100, 0, 5), wait(9), c8(0x21, 0x40), aim(0x40), end()]
    a = aimed(body)
    assert a[0][1][:4] == [C.D5_CASTER, 0, -100, 0]


def test_sub_0x21_mid_move_changes_nothing():
    body = [helper(0x40), move(0x65, 0x40, CASTER, 0, 100, 0, 50), wait(2), c8(0x21, 0x40), aim(0x40), end()]
    assert aimed(body)[0][1][:4] == [H0, 0, 0, 0]


def test_reference_0xcc_is_listed_not_guessed():
    low = lower([move(0x65, CASTER, 0xCC, 1, 2, 3, 4), end()], new_cmds=True, body_cmds=True)
    assert any("0xcc" in r["why"] for r in low.ledger())


def test_round_4_rule_is_off_without_new_cmds():
    body = [helper(0x40), move(0x65, 0x40, CASTER, 0, 100, 0, 0), wait(2), aim(0x40), end()]
    assert cmds(lower(body, new_cmds=False, body_cmds=True), 0x3210)[0][1][0] == H0


def test_placed_effect_below_layer_100_uses_home_and_above_uses_the_current_place():
    def spawn6f(anchor, layer):
        return (0x6F, struct.pack("<HHhhhHHH", 7, anchor, 10, -20, 30, 100, 100, layer))
    body = [helper(0x40), move(0x65, 0x40, CASTER, 0, 100, 0, 0), wait(2), spawn6f(0x40, 3), spawn6f(0x40, 103), end()]
    s = cmds(lower(body, new_cmds=True, body_cmds=True), 0x3C10)
    assert s[0][1][1] == C.D5_CASTER and s[0][1][3] == 20 - 100        # HOME: caster start + (0, -100, 0) + spawn offset
    assert s[1][1][1] == 10000 + H0                                      # layer >= 100: where the helper stands now


# ------------------------------------------------------------ round 4: a spawn starts its slot over (turn, billboard)
def group24(group, ticks, x, y, z):
    return (0x24, struct.pack("<HHBBBBhhh", group, ticks, 100, 100, 100, 100, x, y, z))


def spawn6f(layer, anchor=CASTER):
    return (0x6F, struct.pack("<HHhhhHHH", 7, anchor, 0, 0, 0, 100, 100, layer))


def test_group_turn_is_written_again_when_a_slot_is_reused():
    body = [group24(1, 0, 180, 0, 0), spawn6f(1), wait(40), spawn6f(1), wait(40), end()]
    on = [a for _t, a in cmds(lower(body, new_cmds=True, body_cmds=True), 0x3C64)]
    off = [a for _t, a in cmds(lower(body, new_cmds=False, body_cmds=True), 0x3C64)]
    assert len(on) == 2 and on[0] == on[1] and on[0][2:] == [-180, 0, 0]
    assert len(off) == 1                                   # round 3 left the reused slot unturned


def test_no_blanket_upright_billboard_with_new_cmds():
    body = [spawn6f(1), end()]
    assert not cmds(lower(body, new_cmds=True, body_cmds=True), 0x3CD8)
    assert cmds(lower(body, new_cmds=False, body_cmds=True), 0x3CD8)


def test_upright_meshes_only_where_every_part_is_flagged():
    from d5lib import d1ceffects as E
    P = lambda mesh, flags: E.Part(-1, 0, 0, mesh, flags, 0, 0, 0)
    eff = E.Effect(parts=[P(-1, 0), P(0, 1), P(1, 3), P(1, 3), P(2, 3), P(2, 1)], tracks=None, keys=[], meshes=[], max_frame=1)
    assert E.upright_meshes(eff) == ({1}, 1)               # mesh 1: all flagged; mesh 2 is shared with an unflagged part


# ------------------------------------------------------------ round 5: a group turn is mirrored like the model, flagged pieces face fully
def test_group_turn_x_and_z_are_mirrored_with_the_model():
    body = [group24(1, 0, 30, 40, 50), spawn6f(1), end()]
    on = [a for _t, a in cmds(lower(body, new_cmds=True, body_cmds=True), 0x3C64)]
    off = [a for _t, a in cmds(lower(body, new_cmds=False, body_cmds=True), 0x3C64)]
    assert on[0][2:] == [-30, 40, -50]                      # the builder negates x and z of every node: the instance turn needs the same
    assert off[0][2:] == [30, 40, 50]                       # options off: as before


def test_flagged_piece_faces_the_camera_fully_not_upright():
    import inspect
    from d5lib import d1ceffects as E
    assert "full_facing" in inspect.signature(E.to_d5).parameters
    assert inspect.signature(E.to_d5).parameters["full_facing"].default is False      # off = round 4's upright piece


# ------------------------------------------------------------ round 4: op 77 = a circle (case 'w', walker 0x7100047924)
def op77(a, ticks, centre, x, z, radius, sweep):
    return (0x77, struct.pack("<HHHhhhh", a, ticks, centre, x, z, radius, sweep))


def circle_moves(body):
    return [m for m in cmds(lower(body, new_cmds=True, body_cmds=True), 0x6642)]


def test_77_runs_round_its_own_place_plus_offset():
    import math
    m = circle_moves([helper(0x40), op77(0x40, 40, 0xC8, 0, 100, 100, 360), wait(50), end()])
    assert len(m) >= 24 and all(a[0] == H0 and a[1] == H0 for _t, a in m)       # centre (0, 100) from the start place, anchor = itself
    # every corner is on the circle round (0, 100): the start radius is 100, the end radius 100 (first-tick rule: radius (T-m+1)/T)
    for _t, a in m:
        assert abs(math.hypot(a[2] - 0, a[4] - 100) - 100) < 3
    t, a = m[-1]
    assert abs(a[2]) < 3 and abs(a[4]) < 3                    # a full turn ends where it began
    assert sum(a[5] for _t, a in m) == 40                      # the steps add up to the 40 ticks of the command


def test_77_sweep_zero_ticks_snaps_to_start_angle_plus_sweep_at_the_end_radius():
    m = circle_moves([helper(0x40), op77(0x40, 0, 0xC8, 0, 100, 200, 180), end()])
    assert len(m) == 1 and m[0][1][5] == 0
    # A starts 100 below the centre in z (offset (0, 100) -> A - C = (0, -100)); +180 degrees turns it to the far side, radius 200
    assert abs(m[0][1][2]) < 3 and abs(m[0][1][4] - 300) < 3


def test_77_centre_unit_with_another_start_place_is_listed():
    low = lower([helper(0x40), op77(0x40, 10, CASTER, 0, 0, 100, 90), end()], new_cmds=True, body_cmds=True)
    assert not cmds(low, 0x6642) and any("not related" in r["why"] for r in low.ledger())


def test_77_off_without_new_cmds():
    low = lower([helper(0x40), op77(0x40, 10, 0xC8, 0, 100, 100, 90), end()], new_cmds=False, body_cmds=True)
    assert not cmds(low, 0x6642)


# ------------------------------------------------------------ round 6: effect groups belong to one task (task + 0x88 + n)
def call(eid):
    return (0x12, int(eid).to_bytes(3, "little"))


def lower_tasks(events, **kw):
    sc = C.Script(make_script(events))
    run = C.Run(sc, 2000005, quadrant=0)
    kw.setdefault("open_cmds", True)
    kw.setdefault("effects", FX)
    kw.setdefault("body_cmds", True)
    return C.Lowering({}, {}, **kw).run(run)


def two_tasks(**kw):
    # task A (event 2000006): group 1 turned 180, colour 100; spawns twice.  task B (2000007): its own group 1, colour 60 / 60 / 199, turn 0
    a = [group24(1, 0, 180, 0, 0), spawn6f(1), wait(5), spawn6f(1), wait(5), end()]
    b = [wait(2), (0x24, struct.pack("<HHBBBBhhh", 1, 0, 60, 60, 199, 100, 0, 0, 0)), spawn6f(1), wait(3), end()]
    return lower_tasks({2000005: [call(2000006), call(2000007), wait(40), end()], 2000006: a, 2000007: b}, **kw)


def test_groups_do_not_cross_tasks_with_round6():
    low = two_tasks(new_cmds=True, round6=True)
    turns = [a for _t, a in cmds(low, 0x3C64) if a[2:] != [0, 0, 0]]
    zero = [a for _t, a in cmds(low, 0x3C64) if a[2:] == [0, 0, 0]]
    assert len(turns) == 2 and all(t[2:] == [-180, 0, 0] for t in turns)      # both of A's spawns keep A's turn
    assert not zero                                                           # B's spawn is never turned back by A or the other way


def test_groups_cross_tasks_without_round6():
    low = two_tasks(new_cmds=True, round6=False)
    # round 5: the second task's 24 overwrote the scene's one group 1: its spawn is shown with the turn set back, after A's
    assert [a[2:] for _t, a in cmds(low, 0x3C64)][-1] == [0, 0, 0]


def test_tint_of_a_spawn_is_its_tasks():
    low = C.Lowering({}, {}, open_cmds=True, effects=FX, body_cmds=True, new_cmds=True, round6=True)
    sc = C.Script(make_script({2000005: [call(2000006), call(2000007), wait(40), end()],
                               2000006: [group24(1, 0, 0, 0, 0), wait(10), end()],
                               2000007: [wait(3), spawn6f(1), end()]}))
    run = C.Run(sc, 2000005, quadrant=0)
    low.run(run)
    spawn = next(e for e in run.ops() if e.op == 0x6F)
    assert low.tint_for(spawn, 1) is None                       # task B never ran a 24 for group 1: defaults, not task A's


# ------------------------------------------------------------ round 6: camera 2e / 2b / c8 0f, the separate stage (step A)
def op2e(ticks, x, y, z):
    return (0x2E, struct.pack("<Hhhh", ticks, x, y, z))


def op2b(ticks, value):
    return (0x2B, struct.pack("<HH", ticks, value))


def c8(sub, value=0):
    return (0xC8, struct.pack("<H", sub) + int(value).to_bytes(3, "little"))


def test_2e_is_a_turn_to_in_d5_angles():
    low = lower_tasks({2000005: [op2e(0, -35, 44, 0), end()]}, new_cmds=True, round6=True)
    # D1C looks along (cos x sin y, -sin x, cos x cos y) = D5's (cos p sin(-yaw), sin p, cos p cos(-yaw)) for p = 35, yaw = -44
    assert cmds(low, 0x3268) == [(0, [0, -5, -1, 0])]                       # 30 - 35, view yaw -45 - (-44), roll 0
    assert not cmds(lower_tasks({2000005: [op2e(0, -35, 44, 0), end()]}, new_cmds=True), 0x3268)   # round 5: not carried


def test_2e_follows_the_facing_quarter_turns():
    from d5lib.d1cscene import Script, Run, Lowering
    sc = Script(make_script({2000005: [op2e(0, -30, 45, 0), end()]}))
    out = {}
    for q in range(4):
        run = Run(sc, 2000005, quadrant=q)
        out[q] = cmds(Lowering({}, {}, open_cmds=True, effects=FX, body_cmds=True, new_cmds=True, round6=True).run(run), 0x3268)[0][1][2]
    assert out == {0: 0, 1: -90, 2: -180, 3: -270}                           # the battle view (yaw -45) turned by 90 q


def test_2b_lens_and_default():
    low = lower_tasks({2000005: [op2b(0, 400), op2b(5, 0), end()]}, new_cmds=True, round6=True)
    c = cmds(low, 0x3250)
    assert c[0][1][0] == 0 and 400 < c[0][1][1] < 470                        # v = 25: scale 1.70, field of view 61.9 degrees
    assert c[1] == (0, [5, 0]) or c[1][1] == [5, 0]                           # value 0 = D5's battle lens


def test_c8_0f_is_the_battle_view_again():
    low = lower_tasks({2000005: [c8(0x0F, 12), end()]}, new_cmds=True, round6=True)
    assert cmds(low, 0x3290) == [(0, [12])]


def test_separate_stage_hides_and_restores_everything():
    ev = [c8(0x0A, 151), c8(0x0C, 5), c8(0x19), wait(10), c8(0x0B, 151), c8(0x0C, 0), c8(0x1A), end()]
    low = lower_tasks({2000005: ev}, new_cmds=True, round6=True)
    assert cmds(low, 0x2820) == [(0, [100, 100, 100, 0, 0]), (11, [100, 100, 100, 100, 0])]
    units = [(t, a) for t, a in cmds(low, 0x6488)]
    assert units[0] == (0, [10000, 0]) and (0, [C.D5_CASTER, 1]) in units and (0, [C.D5_ALL, 1]) in units
    assert (11, [10000, 1]) in units


def test_separate_stage_is_undone_when_the_scene_ends_inside_it():
    ev = [c8(0x0A, 151), c8(0x19), wait(10), end()]                # no 0b, no 1a: the scene ends with the stage on
    low = lower_tasks({2000005: ev}, new_cmds=True, round6=True)
    assert cmds(low, 0x2820)[-1][1] == [100, 100, 100, 100, 0] and cmds(low, 0x6488)[-1][1] == [10000, 1]


def test_separate_stage_off_without_round6():
    ev = [c8(0x0A, 151), c8(0x19), end()]
    low = lower_tasks({2000005: ev}, new_cmds=True)
    assert not cmds(low, 0x2820) and not cmds(low, 0x6488)


# ------------------------------------------------------------ round 7
def test_stage_hides_the_map_like_the_stock_scenes_with_round7():
    ev = [c8(0x0A, 151), c8(0x19), wait(10), c8(0x0B, 151), c8(0x1A), end()]
    low = lower_tasks({2000005: ev}, new_cmds=True, round6=True, round7=True)
    calls = [(t, a[0]) for t, a in cmds(low, 0x0104)]
    assert calls == [(0, C.STOCK_STAGE_HIDE), (11, C.STOCK_STAGE_BACK1), (11, C.STOCK_STAGE_BACK2)]
    assert not cmds(low, 0x2820)                          # no command that no stock scene uses for this


def test_stage_is_undone_by_the_stock_events_when_the_scene_ends_inside_it():
    low = lower_tasks({2000005: [c8(0x0A, 151), wait(10), end()]}, new_cmds=True, round6=True, round7=True)
    assert [a[0] for _t, a in cmds(low, 0x0104)][-2:] == [C.STOCK_STAGE_BACK1, C.STOCK_STAGE_BACK2]


def test_stage_models_are_shown_and_ended_with_the_stage():
    fx = {C.STAGE_FIELD: dict(d5=9100, frames=900), C.STAGE_BACKDROP: dict(d5=9101, frames=900)}
    ev = [c8(0x09, 1), c8(0x0A, 151), c8(0x0C, 5), wait(10), c8(0x0B, 151), c8(0x0C, 0), end()]
    low = lower_tasks({2000005: ev}, new_cmds=True, round6=True, round7=True, effects=fx)
    loads = [(t, a[1]) for t, a in cmds(low, 0x3C00)]
    assert loads == [(0, 9100), (0, 9101)]
    ends = cmds(low, 0x3C02)
    assert len(ends) == 2 and all(t == 11 for t, _ in ends)


def test_stage_backdrop_picture_only_inside_the_stone_field_stage():
    fx = {C.STAGE_FIELD: dict(d5=9100, frames=900), C.STAGE_BACKDROP: dict(d5=9101, frames=900)}
    low = lower_tasks({2000005: [c8(0x0C, 5), end()]}, new_cmds=True, round6=True, round7=True, effects=fx)
    assert not cmds(low, 0x3C00) and cmds(low, 0x2834)


def test_block_height_comes_from_the_header_and_never_exceeds_8():
    from d5lib import d1ceffects as fx
    raw = bytearray(64); raw[52] = 3
    assert fx.block_height(bytes(raw), 128) == 8 and fx.block_height(bytes(raw), 270) == 8
    assert fx.block_height(bytes(raw), 128, legacy=True) == 16          # the rule of rounds 1 to 6
    raw[52] = 2
    assert fx.block_height(bytes(raw), 32) == 4 and fx.block_height(bytes(raw), 32, legacy=True) == 4
    assert fx.block_height(b"", 128) == 8                               # no header byte: the old rule capped at 8


def test_stage_field_geometry():
    import numpy as np
    from PIL import Image
    from d5lib import d1cstage
    eff = d1cstage.field_effect(Image.new("RGB", (128, 128)), Image.new("RGB", (256, 256)))
    top, side = eff.meshes
    p = top.positions
    assert p[:, 0].min() == -66 and p[:, 0].max() == 66 and set(p[:, 1]) == {0.0}      # 11 panels of 12 units, the top at the ground
    assert side.positions[:, 1].max() == d1cstage.DEPTH and len(top.positions) == 121 * 12
    assert top.uvs.min() >= 0 and top.uvs.max() <= 1
