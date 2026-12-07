"""One-shot compatibility test for a Celsius Jacuzzi reporting a 39 C target."""

import asyncio

from .const import TemperatureUnit
from .framing import FrameReader
from .jacuzzi import JacuzziTemperatures, decode_j235_status
from .messages import set_temperature
from .transport.base import Transport


async def test_direct_setpoint(transport: Transport) -> JacuzziTemperatures:
    """Send the standard 38.5 C command once and wait for a fresh C4 report."""
    reader = FrameReader()
    sent = False
    try:
        async with asyncio.timeout(20):
            await transport.connect()
            while chunk := await transport.read():
                for frame in reader.feed(chunk):
                    status = decode_j235_status(frame)
                    if status is None:
                        continue
                    if sent:
                        if status.target_raw == 77:
                            return status
                        continue
                    if status.target_raw != 78:
                        raise ValueError("The reported target must be 39 °C to run this test.")
                    await transport.write(set_temperature(38.5, TemperatureUnit.CELSIUS))
                    sent = True
                    # Discard everything already buffered before the write.
                    reader.reset()
                    break
            raise ConnectionError("Spa closed the connection before confirmation.")
    finally:
        await transport.close()
