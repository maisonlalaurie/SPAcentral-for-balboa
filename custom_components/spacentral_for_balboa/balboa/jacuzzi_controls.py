"""Momentary panel inputs for encrypted Jacuzzi controllers."""

import asyncio

from .framing import FrameReader, build_frame
from .jacuzzi import decode_j235_lights
from .transport.base import Transport


async def press_pump(transport: Transport, pump: int) -> None:
    code = {1: 0xE4, 2: 0xE5}[pump]
    try:
        async with asyncio.timeout(10):
            await transport.connect()
            await transport.write(build_frame(0x0A, b"\xbf\xcc", bytes((0, code))))
    finally:
        await transport.close()


async def set_light(transport: Transport, on: bool) -> None:
    """Send one toggle only if required, then wait for the requested state."""
    reader = FrameReader()
    pressed = False
    try:
        async with asyncio.timeout(12):
            await transport.connect()
            while chunk := await transport.read():
                reported = None
                for frame in reader.feed(chunk):
                    light = decode_j235_lights(frame)
                    if light is not None:
                        reported = light
                if reported is None:
                    continue
                if (reported == "on") == on:
                    return
                if not pressed:
                    await transport.write(build_frame(0x0A, b"\xbf\xcc", b"\x00\xf1"))
                    pressed = True
            raise ConnectionError("Spa disconnected during light control.")
    except TimeoutError as err:
        if pressed:
            raise TimeoutError("Spa did not confirm the light change.") from err
        raise TimeoutError("No light status received before the command.") from err
    finally:
        await transport.close()
