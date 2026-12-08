"""Panel command regression tests with a simulated encrypted spa transport."""

import asyncio

from balboa.framing import build_frame
from balboa.jacuzzi_controls import press_pump, set_light


class FakeSpa:
    def __init__(self, *chunks: bytes):
        self.chunks = iter(chunks)
        self.writes = []
        self.closed = False

    async def connect(self):
        pass

    async def read(self):
        return next(self.chunks, b"")

    async def write(self, data):
        self.writes.append(data)

    async def close(self):
        self.closed = True


def light_frame(on: bool) -> bytes:
    payload = bytearray(29)
    # Keep the old indicator high even when the output brightness is zero.
    payload[1] = 255 ^ 0x59 ^ (34 - 8)
    payload[3] = (100 if on else 0) ^ 1
    return build_frame(255, b"\xaf\xca", payload)


def test_pump_keys():
    for pump, code in ((1, 0xe4), (2, 0xe5)):
        spa = FakeSpa()
        asyncio.run(press_pump(spa, pump))
        assert spa.writes == [build_frame(10, b"\xbf\xcc", bytes((0, code)))]
        assert spa.closed


def test_light_commands():
    for target in (False, True):
        matching = light_frame(target)
        opposite = light_frame(not target)
        spa = FakeSpa(matching)
        asyncio.run(set_light(spa, target))
        assert spa.closed and not spa.writes

        spa = FakeSpa(opposite, opposite, matching)
        asyncio.run(set_light(spa, target))
        assert spa.writes == [build_frame(10, b"\xbf\xcc", b"\x00\xf1")]
        assert spa.closed


def test_unconfirmed_light():
    for chunks, expected_writes in (([], 0), ([light_frame(False)] * 3, 1)):
        spa = FakeSpa(*chunks)
        try:
            asyncio.run(set_light(spa, True))
        except ConnectionError:
            pass
        else:
            raise AssertionError("An unconfirmed change must fail")
        assert len(spa.writes) == expected_writes
        assert spa.closed
