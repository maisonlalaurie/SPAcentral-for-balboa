"""Encrypted thermostat setpoint behaviour against recorded C4 frames."""

from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from balboa.framing import checksum
from balboa.jacuzzi_setpoint import JacuzziSetpoint
from balboa.transport.base import Transport

def report(target):
    frame = bytearray.fromhex(
        "7e26ffafc4a2 aba6a7 a8ad0251 abadc8ad 90b122b6 d3b5b7a0 "
        "b8bc92bb 14bdbede e6818283 84 f07e"
    )
    frame[21] ^= 103 ^ target
    frame[-2] = checksum(frame[1:-2])
    return bytes(frame)


class SetpointTests(IsolatedAsyncioTestCase):
    async def simulate(self, reports, target, active=lambda: True):
        stream = AsyncMock(spec=Transport)
        ticks = [0.0]
        frames = iter(reports)
        async def read():
            ticks[0] += 1.0
            value = next(frames, None)
            if isinstance(value, Exception):
                raise value
            return report(value) if value is not None else b""
        stream.read.side_effect = read
        sent = []
        stream.write.side_effect = lambda frame: sent.append((ticks[0], frame.hex()))
        states = []
        with patch("balboa.jacuzzi_setpoint.monotonic", side_effect=lambda: ticks[0]):
            try:
                await JacuzziSetpoint().adjust(stream, target, active, states.append)
            finally:
                self.sent = sent
                self.connections = stream.connect.await_count
                self.assertEqual(stream.close.await_count, self.connections)
        return states

    async def test_wake_then_down_two_steps(self):
        states = await self.simulate([78]*5 + [77]*4 + [76], 76)
        self.assertEqual(self.sent, [(1, "7e070abfcc00e2cf7e"),
                                     (5, "7e070abfcc00e2cf7e"),
                                     (9, "7e070abfcc00e2cf7e")])
        self.assertEqual(states[-1].target_raw, 76)

    async def test_already_awake_up_two_steps(self):
        await self.simulate([76] + [77]*4 + [78], 78)
        self.assertEqual([t for t, _ in self.sent], [1, 5])
        self.assertTrue(all(bytes.fromhex(f)[6] == 0xe1 for _, f in self.sent))

    async def test_no_change(self):
        await self.simulate([78], 78)
        self.assertEqual(self.sent, [])

    async def test_stalled_stops_after_two(self):
        with self.assertRaises(OSError):
            await self.simulate([78]*12, 76)
        self.assertEqual(len(self.sent), 2)

    async def test_unexpected_panel_change_stops(self):
        with self.assertRaises(ValueError):
            await self.simulate([78, 79], 76)
        self.assertEqual(len(self.sent), 1)

    async def test_superseded_before_write(self):
        decisions = iter([True, False, False])
        await self.simulate([78], 76, lambda: next(decisions))
        self.assertEqual(self.sent, [])

    async def test_seven_steps_with_a_missed_middle_press(self):
        states = await self.simulate(
            [77] + [76]*4 + [75]*12 + [74]*4 + [73]*4 + [72]*4 + [71]*4 + [70],
            70,
        )
        self.assertEqual(states[-1].target_raw, 70)
        self.assertEqual(len(self.sent), 8)
        self.assertGreaterEqual(self.sent[3][0] - self.sent[2][0], 8)

    async def test_stalled_middle_step_only_retried_once(self):
        with self.assertRaises(OSError):
            await self.simulate([77] + [76]*15, 70)
        self.assertEqual(len(self.sent), 3)

    async def test_resume_after_status_gap(self):
        states = await self.simulate([77] + [76]*5 + [TimeoutError()] + [75]*5 + [74], 74)
        self.assertEqual(self.connections, 2)
        self.assertEqual(states[-1].target_raw, 74)
        self.assertEqual(len(self.sent), 3)

    async def test_reconnect_confirms_final_step_without_press(self):
        await self.simulate([77] + [76]*5 + [TimeoutError(), 75], 75)
        self.assertEqual(self.connections, 2)
        self.assertEqual(len(self.sent), 2)

    async def test_stuck_readback_stops_after_one_reconnect(self):
        with self.assertRaisesRegex(TimeoutError, "stopped advancing"):
            await self.simulate([77] + [76]*60, 70)
        self.assertEqual(self.connections, 2)
        self.assertEqual(len(self.sent), 4)

    async def test_delayed_pair_acknowledged_in_one_report(self):
        states = await self.simulate([78]*5 + [76]*4 + [75], 75)
        self.assertEqual(states[-1].target_raw, 75)
        self.assertEqual(len(self.sent), 3)

    async def test_unaccounted_jump_is_rejected(self):
        with self.assertRaises(ValueError):
            await self.simulate([78, 76], 74)
        self.assertEqual(len(self.sent), 1)

    async def test_two_separate_status_gaps_with_progress(self):
        states = await self.simulate([78] + [77]*5 + [TimeoutError()] +
                                     [76]*5 + [TimeoutError(), 75], 75)
        self.assertEqual(states[-1].target_raw, 75)
        self.assertEqual(self.connections, 3)
        self.assertEqual(len(self.sent), 3)
