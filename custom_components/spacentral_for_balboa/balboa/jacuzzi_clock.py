"""Set the encrypted panel clock by following reported TIME menu transitions.

Screen and edit-field mappings are documented in SundanceHotTub2MQTT DECODING.md
section 3.11. Advance only after the controller reports the expected change.
"""

import asyncio
from dataclasses import dataclass

from .framing import FrameReader, build_frame
from .jacuzzi import decode_j235_status
from .transport.base import Transport

MENU_SETTLE_SECONDS = 8
MENU_SCREENS = (7, 11, 14, 17, 20, 23, 26)
MENU, UP, DOWN, SELECT = 0xFE, 0xE1, 0xE2, 0xE4


@dataclass(frozen=True)
class Panel:
    clock: int
    display: int
    edit: int


class ClockSession:
    def __init__(self, transport: Transport) -> None:
        self.transport = transport
        self.reader = FrameReader()
        self.home = 0

    async def read(self) -> Panel:
        while chunk := await self.transport.read():
            latest = None
            for frame in self.reader.feed(chunk):
                if len(frame) < 39:
                    continue
                state = decode_j235_status(frame)
                if state is None or state.tub_time is None:
                    continue
                hour, minute = map(int, state.tub_time.split(":"))
                latest = Panel(hour * 60 + minute, frame[31] ^ frame[32] ^ 1,
                               frame[35] ^ frame[36] ^ 1)
            if latest is not None:
                return latest
        raise ConnectionError("Spa disconnected during clock setting.")

    async def press(self, key: int, before: Panel, screen: int, *alternatives: int) -> Panel:
        await self.transport.write(build_frame(10, b"\xbf\xcc", bytes((0, key))))
        async with asyncio.timeout(4):
            while True:
                after = await self.read()
                observed = after.display ^ self.home
                previous = before.display ^ self.home
                if observed == previous:
                    # A field can update while the old screen is still visible.
                    # For navigation, only the new screen acknowledges the key.
                    if screen != previous or after.edit == before.edit:
                        continue
                if observed != screen and observed not in alternatives:
                    expected = "/".join(str(value) for value in (screen, *alternatives))
                    raise ValueError(
                        f"Unexpected panel screen after key 0x{key:02X}: "
                        f"from {previous}, expected {expected}, got {observed} "
                        f"(home 0x{self.home:02X}, display 0x{after.display:02X}, "
                        f"edit 0x{after.edit:02X})."
                    )
                return after

    async def set(self, hour: int, minute: int) -> None:
        panel = await self.read()
        target = hour * 60 + minute
        if panel.clock == target:
            return
        self.home = panel.display
        panel = await self.press(MENU, panel, MENU_SCREENS[0])
        # Some panels omit optional menus. Only edit on the TIME screen.
        while (current_screen := panel.display ^ self.home) != 26:
            remaining = MENU_SCREENS[MENU_SCREENS.index(current_screen) + 1:]
            panel = await self.press(MENU, panel, *remaining)
        panel = await self.press(UP, panel, 27)
        opening_clock = panel.clock
        panel = await self.press(UP, panel, 28)
        hour_key = opening_clock % 60
        current = panel.edit ^ hour_key
        if current >= 12 or (current - opening_clock // 60) % 12 > 2:
            raise ValueError("Unrecognised hour field on the TIME screen.")
        while current != hour % 12:
            panel = await self.press(UP, panel, 28)
            current = (current + 1) % 12
            if panel.edit ^ hour_key != current:
                raise ValueError("Panel hour did not advance as expected.")
        panel = await self.press(SELECT, panel, 29)
        current = panel.edit ^ (hour % 12)
        if current >= 60:
            raise ValueError("Unrecognised minute field on the TIME screen.")
        while current != minute:
            step = 1 if current < minute else -1
            panel = await self.press(UP if step == 1 else DOWN, panel, 29)
            current += step
            if panel.edit ^ (hour % 12) != current:
                raise ValueError("Panel minute did not advance as expected.")
        panel = await self.press(SELECT, panel, 30)
        pm = int(hour >= 12)
        if panel.edit not in (0, 1):
            raise ValueError("Unrecognised AM/PM field.")
        if panel.edit != pm:
            panel = await self.press(UP if pm else DOWN, panel, 30)
            if panel.edit != pm:
                raise ValueError("Panel did not confirm AM/PM.")
        panel = await self.press(SELECT, panel, 26)
        async with asyncio.timeout(5):
            while (panel.clock - target) % 1440 not in (0, 1):
                panel = await self.read()


async def set_clock(transport: Transport, hour: int, minute: int) -> None:
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ValueError("Choose a valid 24-hour time.")
    try:
        async with asyncio.timeout(180):
            # Allow a previous menu to time out before sampling a fresh baseline.
            await asyncio.sleep(MENU_SETTLE_SECONDS)
            await transport.connect()
            await ClockSession(transport).set(hour, minute)
    except TimeoutError as err:
        raise TimeoutError("Clock change was not confirmed by the panel.") from err
    finally:
        await transport.close()
