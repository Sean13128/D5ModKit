import pytest

from d5lib.mapfile import ChrFile, NO_ORDER, ORDER_STARTS, RECORD_SIZE, Unit


def _record():
    raw = bytearray(b"\x7b" * RECORD_SIZE)
    for start in ORDER_STARTS:
        raw[start] = NO_ORDER
    return raw


def test_opening_order_changes_only_first_active_mode():
    raw = _record()
    first, last = ORDER_STARTS[1], ORDER_STARTS[-1]
    raw[first], raw[last] = 1, 28
    chrf = ChrFile(b"\x01\x00\x01\x00" + bytes(12) + raw)
    unit = chrf.units[0]
    assert unit.opening_order == 1

    unit.opening_order = 3

    expected = raw.copy()
    expected[first] = 3
    reloaded = ChrFile(chrf.to_bytes()).units[0]
    assert reloaded.opening_order == 3
    assert reloaded.raw == expected
    assert Unit.from_dict(reloaded.to_dict(), template=Unit(raw)).raw == expected


def test_opening_order_initializes_empty_program_with_no_conditions():
    raw = _record()
    unit = Unit(raw)
    assert unit.opening_order is None

    unit.opening_order = 28

    first, second = ORDER_STARTS[:2]
    block = bytearray(40)
    block[0] = 28
    block[9] = block[20] = block[30] = NO_ORDER
    assert unit.raw[first:second] == block
    assert unit.raw[:first] == raw[:first]
    assert unit.raw[second:] == raw[second:]
    with pytest.raises(ValueError):
        unit.opening_order = NO_ORDER
    assert unit.opening_order == 28


def test_boss_preserves_existing_value_until_toggled():
    raw = _record()
    raw[0x174] = 8
    unit = Unit(raw)
    assert unit.boss
    unit.boss = True
    assert unit.raw == raw

    unit.boss = False
    assert unit.flags == 0
    unit.boss = True
    raw[0x174] = 1
    assert unit.raw == raw


def test_old_placement_records_lack_orders_and_boss():
    unit = Unit(bytes(436))
    for field in ("opening_order", "boss"):
        with pytest.raises(AttributeError):
            getattr(unit, field)
