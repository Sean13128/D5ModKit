"""VIEWMEM1: mod events are parsed when asked for, and the table reads like the plain dict it replaced."""
from d5lib import scriptpatch, skills


def _text(eid, n):
    return f"event {eid}\n    wait {n}\n"


def _eager(base, texts):
    out = dict(base)
    for eid, t in texts:
        try:
            out[int(eid)] = scriptpatch.parse_event_text(t)
        except Exception:
            pass
    return out


BASE = {1: "vanilla 1", 2: "vanilla 2"}
TEXTS = [("2", _text(2, 5)), ("7", _text(7, 1)), ("7", _text(7, 9)), ("8", "not an event"), ("1", "broken"), ("9", _text(9, 3)), ("9", "broken")]


def _lazy():
    ev = skills.ModEvents(BASE)
    for eid, t in TEXTS:
        ev.add_text(eid, t)
    return ev


def _show(ev):
    return {k: v if isinstance(v, str) else scriptpatch.event_text(v) if hasattr(scriptpatch, "event_text") else [repr(i) for i in v.ins] for k, v in ev.items()}


def test_same_as_parsing_everything_at_once():
    want = _show(_eager(BASE, TEXTS))
    assert _show(_lazy()) == want
    ev = _lazy()
    assert {k: _show({k: ev[k]})[k] for k in want} == want and 8 not in ev and ev.get(8) is None and ev[1] == "vanilla 1"
    assert sorted(_lazy()) == sorted(want) and len(_lazy()) == len(want) and set(_lazy().keys()) == set(want)
    assert _show(dict(_lazy())) == want and _show({**_lazy()}) == want
    assert set(dict(_lazy().items())) == set(want) == set(_lazy().copy())


def test_only_what_is_asked_for_is_parsed(monkeypatch):
    ev, seen, real = _lazy(), [], scriptpatch.parse_event_text
    monkeypatch.setattr(scriptpatch, "parse_event_text", lambda t: seen.append(t) or real(t))
    assert 1 in ev and 5 not in ev
    seen.clear()
    ev[7]
    ev[7]
    assert seen == [_text(7, 9)]


def test_an_event_set_by_hand_wins():
    ev = _lazy()
    ev[7] = "mine"
    assert ev[7] == "mine" and ev.pop(7) == "mine" and 7 not in ev
