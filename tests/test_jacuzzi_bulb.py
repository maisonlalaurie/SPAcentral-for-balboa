"""Resolve the bulb countdown from a home-screen byte and panel reference."""

from balboa.jacuzzi import uv_days_remaining


def test_bulb_timer():
    assert uv_days_remaining(0x5A, 90) == 90
    assert uv_days_remaining(0x5A, 346) == 346
    assert uv_days_remaining(0, 256) == 256
    assert uv_days_remaining(255, 256) == 255
    assert uv_days_remaining(0, -2) == 0
    assert uv_days_remaining(0x54, 90) is None
    assert uv_days_remaining(None, 90) is None
