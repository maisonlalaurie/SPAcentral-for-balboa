"""Exercise the encrypted clock menu with a simulated panel."""

import asyncio

import pytest
from balboa.jacuzzi_clock import ClockSession, Panel, MENU, UP, DOWN, SELECT


class SimulatedClock(ClockSession):
    def __init__(self, start, wrong_menu=False):
        self.menu_screens = [0, 7, 11, 14, 17, 20, 23, 26]
        self.clock = start
        self.screen = 0
        self.edit = 0
        self.hour = start // 60 % 12
        self.minute = start % 60
        self.pm = start >= 720
        self.buttons = []
        self.wrong_menu = wrong_menu
        self.transport = self

    async def read(self):
        return Panel(self.clock, self.screen ^ 55, self.edit)

    async def write(self, frame):
        key = frame[6]
        self.buttons.append(key)
        if key == MENU:
            screens = self.menu_screens
            self.screen = 42 if self.wrong_menu else screens[screens.index(self.screen) + 1]
        elif self.screen == 26 and key == UP:
            self.screen = 27
        elif self.screen in (27, 28) and key == UP:
            self.screen = 28
            self.hour = (self.hour + 1) % 12
            self.edit = self.hour ^ (self.clock % 60)
        elif self.screen == 28 and key == SELECT:
            self.screen = 29
            self.edit = self.minute ^ self.hour
        elif self.screen == 29 and key in (UP, DOWN):
            self.minute += 1 if key == UP else -1
            self.edit = self.minute ^ self.hour
        elif self.screen == 29 and key == SELECT:
            self.screen, self.edit = 30, int(self.pm)
        elif self.screen == 30 and key in (UP, DOWN):
            self.pm = not self.pm
            self.edit = int(self.pm)
        elif self.screen == 30 and key == SELECT:
            self.screen = 26
            self.clock = (self.hour + 12 * self.pm) * 60 + self.minute
        else:
            raise AssertionError((self.screen, key))


def test_clock_changes():
    for start, hour, minute in [(719, 12, 0), (1439, 0, 0), (0, 23, 59), (630, 10, 30)]:
        panel = SimulatedClock(start)
        asyncio.run(panel.set(hour, minute))
        assert panel.clock == hour * 60 + minute
        if start == panel.clock:
            assert not panel.buttons


def test_wrong_menu_aborts():
    panel = SimulatedClock(630, wrong_menu=True)
    with pytest.raises(ValueError, match="from 0, expected 7, got 42"):
        asyncio.run(panel.set(11, 30))
    assert panel.buttons == [MENU]


def test_edit_changes_before_menu_screen():
    panel = SimulatedClock(630)
    panel.home = 55
    reports = iter([Panel(630, 55, 1), Panel(630, 55 ^ 7, 0)])

    async def read():
        return next(reports)

    panel.read = read
    result = asyncio.run(panel.press(MENU, Panel(630, 55, 0), 7))
    assert result.display ^ panel.home == 7
    assert panel.buttons == [MENU]


def test_j245_skips_secondary_filter_menu():
    panel = SimulatedClock(21 * 60 + 57)
    panel.menu_screens.remove(11)
    asyncio.run(panel.set(8, 6))
    assert panel.clock == 8 * 60 + 6
    assert panel.buttons[:6] == [MENU] * 6


@pytest.mark.parametrize("unexpected", [0, 8, 31])
def test_no_edit_after_unexpected_navigation(unexpected):
    panel = SimulatedClock(630)
    panel.menu_screens = [0, 7, unexpected]
    with pytest.raises(ValueError, match="Unexpected panel screen"):
        asyncio.run(panel.set(8, 6))
    assert panel.buttons == [MENU, MENU]
