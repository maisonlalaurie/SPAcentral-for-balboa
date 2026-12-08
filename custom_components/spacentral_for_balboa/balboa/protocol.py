"""Identify the controller from validated broadcasts without writing to the spa."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from enum import StrEnum

from .transport.base import Transport
from .framing import FrameReader
from .jacuzzi import JacuzziTemperatures, decode_j235_lights, decode_j235_status
from .messages import StatusUpdate, parse_frame


class Protocol(StrEnum):
    AUTO = "auto"
    BALBOA = "balboa"
    JACUZZI = "encrypted_j235"


async def read_protocol(
    transport: Transport, requested: Protocol
) -> tuple[Protocol, JacuzziTemperatures | None]:
    """Wait for two valid status reports of the same supported type."""
    reader = FrameReader()
    counts = {Protocol.BALBOA: 0, Protocol.JACUZZI: 0}
    confirmed = None
    lights = None
    light_report_hex = None
    try:
        async with asyncio.timeout(15) as deadline:
            await transport.connect()
            while chunk := await transport.read():
                for frame in reader.feed(chunk):
                    light_report = decode_j235_lights(frame)
                    if light_report is not None:
                        lights = light_report
                        light_report_hex = frame.hex()
                        continue
                    reading = decode_j235_status(frame)
                    if reading is not None:
                        protocol = Protocol.JACUZZI
                    elif frame[3:5] == b"\xaf\x13" and isinstance(
                        parse_frame(frame), StatusUpdate
                    ):
                        protocol = Protocol.BALBOA
                    else:
                        continue
                    if requested not in (Protocol.AUTO, protocol):
                        continue
                    counts[protocol] += 1
                    if counts[protocol] >= 2:
                        if protocol == Protocol.BALBOA:
                            return protocol, None
                        if confirmed is None:
                            # Allow a slower CA broadcast to follow the C4 pair.
                            deadline.reschedule(asyncio.get_running_loop().time() + 3)
                        confirmed = reading
                if confirmed is not None and lights is not None:
                    return Protocol.JACUZZI, replace(
                        confirmed, lights=lights, light_report_hex=light_report_hex
                    )
            if confirmed is not None:
                return Protocol.JACUZZI, confirmed
            raise ConnectionError("spa closed the connection")
    except TimeoutError:
        if confirmed is None:
            raise
        return Protocol.JACUZZI, confirmed
    finally:
        await transport.close()
