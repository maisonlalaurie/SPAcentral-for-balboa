"""Scheduled heating windows follow the panel clock, including across midnight."""

from balboa.jacuzzi import heat_window_offset, minutes_until_heat_window


def test_window_boundaries() -> None:
    for clock, day, eco in (
        ("00:00", 420, 0), ("06:59", 1, 0), ("07:00", 0, 600),
        ("16:59", 0, 1), ("17:00", 840, 0), ("23:59", 421, 0),
    ):
        assert minutes_until_heat_window("day", clock) == day
        assert minutes_until_heat_window("eco", clock) == eco
        assert minutes_until_heat_window("auto", clock) == 0


def test_missing_programme_or_clock() -> None:
    assert minutes_until_heat_window(None, "09:00") is None
    assert minutes_until_heat_window("day", None) is None
    assert minutes_until_heat_window("auto", None) == 0


def test_elapsed_time_in_window() -> None:
    assert heat_window_offset("day", "07:00") == 0
    assert heat_window_offset("day", "08:06") == -66
    assert heat_window_offset("day", "17:00") == 840
    assert heat_window_offset("eco", "00:30") == -450
    assert heat_window_offset("eco", "07:00") == 600
