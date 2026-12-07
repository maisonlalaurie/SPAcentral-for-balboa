"""Adjust the encrypted controller's setpoint in confirmed panel steps."""

import asyncio
from collections.abc import Callable
from time import monotonic

from .framing import FrameReader, build_frame
from .jacuzzi import JacuzziTemperatures, decode_j235_status
from .transport.base import Transport

PRESS_INTERVAL = 3.2
STEP_RETRY_INTERVAL = 8.0
WARMER = build_frame(0x0A, b"\xbf\xcc", b"\x00\xe1")
COOLER = build_frame(0x0A, b"\xbf\xcc", b"\x00\xe2")


class JacuzziSetpoint:
    def __init__(self) -> None:
        self._next_press = 0.0

    async def adjust(
        self,
        transport: Transport,
        target: int,
        active: Callable[[], bool],
        update: Callable[[JacuzziTemperatures], None],
    ) -> None:
        reader = FrameReader()
        previous: int | None = None
        expected: int | None = None
        first_step = True
        repeated = False
        progress_deadline = monotonic() + 20
        try:
            async with asyncio.timeout(300):
                await transport.connect()
                while active():
                    remaining = progress_deadline - monotonic()
                    chunk = await asyncio.wait_for(transport.read(), remaining)
                    if not chunk:
                        raise ConnectionError("Spa disconnected during adjustment.")
                    latest = None
                    for frame in reader.feed(chunk):
                        reading = decode_j235_status(frame)
                        if reading is not None:
                            latest = reading
                    if latest is None or not active():
                        continue
                    update(latest)
                    current = latest.target_raw
                    if current == target:
                        return
                    if current is None:
                        raise ValueError("Spa reported an unknown setpoint.")
                    if previous is not None and current != previous:
                        if current != expected:
                            raise ValueError("Setpoint changed unexpectedly. Check the panel.")
                        previous = None
                        first_step = False
                        repeated = False
                        progress_deadline = monotonic() + 20
                    if monotonic() < self._next_press:
                        continue
                    if previous is not None:
                        if repeated:
                            continue
                        retry_at = self._next_press - PRESS_INTERVAL + STEP_RETRY_INTERVAL
                        if not first_step and monotonic() < retry_at:
                            continue
                        repeated = True
                    warmer = target > current
                    await transport.write(WARMER if warmer else COOLER)
                    self._next_press = monotonic() + PRESS_INTERVAL
                    previous = current
                    expected = current + (1 if warmer else -1)
                    reader.reset()
        finally:
            await transport.close()
