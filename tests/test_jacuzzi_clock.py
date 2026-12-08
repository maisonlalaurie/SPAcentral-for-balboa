"""Exercise the encrypted clock menu with a simulated panel."""

import asyncio

import pytest
from balboa.jacuzzi_clock import ClockSession, Panel, MENU, UP, DOWN, SELECT


class SimulatedClock(ClockSession):
    def __init__(self, start, wrong_menu=False):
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
            screens = [0, 7, 11, 14, 17, 20, 23, 26]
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
    with pytest.raises(ValueError, match="Unexpected panel"):
        asyncio.run(panel.set(11, 30))
    assert panel.buttons == [MENU]
