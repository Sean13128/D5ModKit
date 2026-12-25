"""TECDRPG10: idle layers of tight-packed wait atlases, and layers the clip never shows.  No game data."""
import json
import struct
from pathlib import Path

import pytest
from PIL import Image

from d5lib import rpgclips

BODY, BACK, ACTIVE, SPRITE = 2, 1, 2086281974, 2015549526


def words(*frames):
    raw = b"".join(struct.pack("<fI", t, len(k)) + b"".join(struct.pack("<I4f", i, 0, 0, 0, v) for i, v in k) for t, k in frames)
    return list(struct.unpack(f"<{len(raw) // 4}I", raw))


def clip(values, kind):
    """two nodes' m_IsActive curves (body on; back_parts = values over time), stored streamed, dense or constant"""
    binds = [dict(path=p, attribute=ACTIVE, typeID=1, isPPtrCurve=0) for p in (BODY, BACK)]
    s, d, c = dict(data=[]), dict(m_CurveCount=0, m_SampleArray=[]), dict(data=[])
    if kind == "streamed":
        s["data"] = words(*[(float(i), [(0, 1.0), (1, v)]) for i, v in enumerate(values)])
    elif kind == "dense":
        d = dict(m_CurveCount=2, m_SampleArray=[x for v in values for x in (1.0, v)])
    else:
        c["data"] = [1.0, values[0]]
    return dict(m_ClipBindingConstant=dict(genericBindings=binds),
                m_MuscleClip=dict(m_Clip=dict(data=dict(m_StreamedClip=s, m_DenseClip=d, m_ConstantClip=c))))


@pytest.mark.parametrize("kind", ["streamed", "dense", "constant"])
def test_nodes_the_clip_never_shows(kind):
    assert rpgclips._hidden_layers(clip([0.0, 0.0], kind)) == ({BACK}, set())
    assert rpgclips._hidden_layers(clip([1.0, 1.0], kind)) == (set(), set())


@pytest.mark.parametrize("kind", ["streamed", "dense"])
def test_a_node_switched_on_and_off_is_told_apart(kind):
    assert rpgclips._hidden_layers(clip([0.0, 1.0], kind)) == (set(), {BACK})


def sprite(x, y, w=10, h=12):
    return dict(m_Rect=dict(width=w, height=h), m_RD=dict(textureRectOffset=dict(x=x, y=y)))


def test_tight_picture_stands_at_its_padding_from_the_bottom_left():
    im = Image.new("RGBA", (4, 5), (255, 0, 0, 255))
    out = rpgclips._full_rect(im, sprite(3.08, 2.05))
    assert out.size == (10, 12) and out.getbbox() == (3, 5, 7, 10)
    full = Image.new("RGBA", (10, 12))
    assert rpgclips._full_rect(full, sprite(0, 0)) is full
    with pytest.raises(ValueError, match="its own rect"):
        rpgclips._full_rect(im, sprite(8, 2))


def tl(path, name):
    return {"binding": {"path": path}, "switches": [{"time": 0.0, "sprite_name": name}]}


def test_hidden_layer_is_left_out_and_a_blinking_one_refused():
    images = {"a": Image.new("RGBA", (4, 4), (0, 255, 0, 255)), "b": Image.new("RGBA", (4, 4), (255, 0, 0, 255))}
    nodes = [("chara_img", BODY, ("r",)), ("back_parts", BACK, ("r",))]
    args = (tl(BODY, "a"), [tl(BACK, "b")], nodes, images)
    assert rpgclips.composite_layers(*args)[0]["image"].getpixel((0, 0)) == (255, 0, 0, 255)
    assert rpgclips.composite_layers(*args, hidden={BACK}) is None
    with pytest.raises(ValueError, match="on and off"):
        rpgclips.composite_layers(*args, blinking={BACK})


@pytest.mark.parametrize("uid", [257, 316])
def test_both_looks_are_measured_and_repaired(uid):
    d = json.loads((Path(rpgclips.__file__).parent / "data" / "humanoid_timeline_src" / f"{uid}.json").read_text())
    motions = {k for k in d["offsets_source_true"] if k != "_about"}
    assert len(motions) == 26 and d["hand_from_body"] == [1, 1061, 2011, 2017, 2051]
    assert 0 < d["drop_faint"] <= 127                       # more would remove pixels the source draws more than half solid
