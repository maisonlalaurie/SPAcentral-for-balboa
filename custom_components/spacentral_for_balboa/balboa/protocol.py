"""Identify the controller from validated broadcasts without writing to the spa."""

from __future__ import annotations

import asyncio
from enum import StrEnum

from .transport.base import Transport
from .framing import FrameReader
from .jacuzzi import JacuzziTemperatures, decode_j235_status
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
    try:
        async with asyncio.timeout(15):
            await transport.connect()
            while chunk := await transport.read():
                for frame in reader.feed(chunk):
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
                    if counts[protocol] == 2:
                        return protocol, reading
            raise ConnectionError("spa closed the connection")
    finally:
        await transport.close()
