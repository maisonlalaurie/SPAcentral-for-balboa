"""Exercise the recorded encrypted Jacuzzi cooler button for one half-degree step."""

import asyncio
from time import monotonic

from .framing import FrameReader
from .jacuzzi import JacuzziTemperatures, decode_j235_status
from .transport.base import Transport

COOLER_PRESS = bytes.fromhex("7e070abfcc00e2cf7e")
PRESS_INTERVAL = 3.2


async def test_paced_setpoint(transport: Transport) -> JacuzziTemperatures:
    """Starting at 39 C, wake the display, then press again only if needed."""
    reader = FrameReader()
    presses = 0
    next_press = 0.0
    try:
        async with asyncio.timeout(30):
            await transport.connect()
            while chunk := await transport.read():
                # Act on the newest complete C4 status in this read.
                latest = None
                for frame in reader.feed(chunk):
                    reading = decode_j235_status(frame)
                    if reading is not None:
                        latest = reading
                if latest is None:
                    continue
                if presses and latest.target_raw == 77:
                    return latest
                if latest.target_raw != 78:
                    raise ValueError("Expected a 39 °C setpoint. Check the topside.")
                if presses < 2 and monotonic() >= next_press:
                    await transport.write(COOLER_PRESS)
                    presses += 1
                    next_press = monotonic() + PRESS_INTERVAL
                    reader.reset()
            raise ConnectionError("Spa disconnected before confirming the setpoint.")
    finally:
        await transport.close()
