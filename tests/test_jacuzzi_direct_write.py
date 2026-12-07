"""Exercise the direct test against recorded C4 data with known target values."""

from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from balboa.framing import checksum
from balboa.jacuzzi_test_write import test_direct_setpoint as direct_write
from balboa.transport.base import Transport


def report(target):
    frame = bytearray.fromhex(
        "7e26ffafc4a2 aba6a7 a8ad0251 abadc8ad 90b122b6 d3b5b7a0 "
        "b8bc92bb 14bdbede e6818283 84 f07e"
    )
    frame[21] ^= 103 ^ target
    frame[-2] = checksum(frame[1:-2])
    return bytes(frame)


class DirectWriteTests(IsolatedAsyncioTestCase):
    async def test_one_command_and_fresh_confirmation(self):
        tub = AsyncMock(spec=Transport)
        tub.read.side_effect = [report(78), report(78), report(77)]
        result = await direct_write(tub)
        self.assertEqual(result.target_raw, 77)
        tub.write.assert_awaited_once_with(bytes.fromhex("7e060abf204df67e"))
        tub.close.assert_awaited_once()

    async def test_incorrect_starting_point(self):
        tub = AsyncMock(spec=Transport)
        tub.read.side_effect = [report(76)]
        with self.assertRaises(ValueError):
            await direct_write(tub)
        tub.write.assert_not_awaited()
        tub.close.assert_awaited_once()

    async def test_old_confirmation_in_same_chunk_ignored(self):
        tub = AsyncMock(spec=Transport)
        tub.read.side_effect = [report(78) + report(77), b""]
        with self.assertRaises(ConnectionError):
            await direct_write(tub)
        tub.write.assert_awaited_once()
        tub.close.assert_awaited_once()
