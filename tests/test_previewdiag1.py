"""PREVIEWDIAG1: two skill-preview faults found by comparing D5's own Flonnezilla (skill 10533, event 15016500) frame by
frame with a recording of the game.

1. Effect model node tracks: two curve points at one frame are a switch.  Effect 2538 (the city's ground block, shown
   held at frame 61) has scale keys `0 @0, 0 @90, 1 @90` on its pillar node; the kit kept only the second point at 90
   and eased 0 -> 1 over 0..90, so a giant brown pillar (part 2) covered most of the city scenes.  The game shows the
   pillar only from frame 90.
2. Sprite animations: a sprite's own animation wins over the bound humanoid motion of the same id.  Scene sprites
   anm03000-09999 have < 20 animations, so sprites.needs_motion_set binds the shared humanoid motions, but they carry
   their own 1 / 11 / 21 / 31...; the giant Flonnezilla (9105 anim 11) and the jets (9105 anim 21) drew as scraps."""
from types import SimpleNamespace

from d5lib import fxanim
from d5gui.skilledit import glrender


def _anim(points):
    """one node, one channel (sx) with the given (frame, value) points; other channels constant"""
    pts = [fxanim.Point(1.0, fxanim.HOLD, 0)]                     # 0: constant 1 for the other channels
    keys = []
    for f, v in points:
        pts.append(fxanim.Point(v, fxanim.SMOOTH, f))
        k = [0] * 10
        k[6] = len(pts) - 1
        keys.append(k)
    a = fxanim.Anim(length=120, loop=0, nodes=[fxanim.Node(part=0, parent=-1, key_ids=list(range(len(keys))))],
                    keys=keys, points=pts)
    a.prepare()
    return a


def test_two_points_at_one_frame_switch():
    a = _anim([(0, 0.0), (90, 0.0), (90, 1.0)])              # effect 2538 node 2
    assert a.values(0, 30)[6] == 0.0                          # was 0.26 (eased towards the switch value)
    assert a.values(0, 61)[6] == 0.0                          # the frame Flonnezilla holds the model at
    assert a.values(0, 89)[6] == 0.0
    assert a.values(0, 90)[6] == 1.0
    assert a.values(0, 110)[6] == 1.0


def test_switch_on_and_off():
    a = _anim([(0, 0.0), (60, 0.0), (60, 1.0), (90, 1.0), (90, 0.0), (120, 0.0)])   # effect 2538 node 1
    assert [round(a.values(0, t)[6], 3) for t in (30, 59, 60, 61, 89, 90, 100)] == [0, 0, 1, 1, 1, 0, 0]


def test_plain_curve_unchanged():
    a = _anim([(0, 0.0), (10, 1.0)])
    assert a.values(0, 0)[6] == 0.0 and a.values(0, 10)[6] == 1.0
    assert 0.0 < a.values(0, 5)[6] < 1.0


def test_own_animation_wins_over_bound_motion():
    raw, bound = object(), object()
    assets = SimpleNamespace(_sprite=lambda num: (bound, {1, 11, 21, 1001}, raw, {0, 11, 21}, {1, 11, 1001}),
                             mod_sprites={1540})
    file_of = glrender.Assets.file_of
    assert file_of(assets, 9105, 11) is raw                   # own and shared: the sprite's own (was bound)
    assert file_of(assets, 9105, 1001) is bound               # shared only
    assert file_of(assets, 9105, 21) is raw                   # own only
    assert file_of(assets, 1540, 11) is bound                 # a mod's sprite: unchanged (shared first)
