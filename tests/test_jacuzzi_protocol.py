"""Protocol detection against recorded status frames, with no spa commands."""

from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from balboa.jacuzzi import JacuzziTemperatures
from balboa.protocol import Protocol, read_protocol
from balboa.transport.base import Transport


J235 = bytes.fromhex(
    "7e26ffafc4a2 aba6a7 a8ad0251 abadc8ad 90b122b6 d3b5b7a0 "
    "b8bc92bb 14bdbede e6818283 84 f07e"
)
BALBOA = bytes.fromhex(
    "7e20ffaf130000430e0b000003060b0c000002000000000000420000001e0000467e"
)


class ProtocolTests(IsolatedAsyncioTestCase):
    def stream(self, *chunks):
        transport = AsyncMock(spec=Transport)
        transport.read.side_effect = [*chunks, b""]
        return transport

    async def test_detects_fragmented_jacuzzi(self):
        stream = self.stream(J235[:12], J235[12:] + J235)
        self.assertEqual(await read_protocol(stream, Protocol.AUTO),
                         (Protocol.JACUZZI, JacuzziTemperatures(102, 103)))
        stream.write.assert_not_awaited()
        stream.close.assert_awaited_once()

    async def test_detects_standard(self):
        stream = self.stream(BALBOA + BALBOA)
        self.assertEqual(await read_protocol(stream, Protocol.AUTO), (Protocol.BALBOA, None))

    async def test_explicit_jacuzzi_ignores_standard_and_invalid_crc(self):
        corrupt = J235[:-2] + bytes((J235[-2] ^ 1, J235[-1]))
        stream = self.stream(BALBOA * 2 + corrupt + J235)
        with self.assertRaises(ConnectionError):
            await read_protocol(stream, Protocol.JACUZZI)
        stream.close.assert_awaited_once()
