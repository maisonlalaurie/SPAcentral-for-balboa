"""Adjust the encrypted controller's setpoint in confirmed panel steps."""

import asyncio
from collections import deque
from collections.abc import Callable
from dataclasses import replace
from time import monotonic

from .framing import FrameReader, build_frame
from .jacuzzi import JacuzziTemperatures, decode_j235_lights, decode_j235_status
from .transport.base import Transport

PRESS_INTERVAL = 3.2
STEP_RETRY_INTERVAL = 8.0
WARMER = build_frame(0x0A, b"\xbf\xcc", b"\x00\xe1")
COOLER = build_frame(0x0A, b"\xbf\xcc", b"\x00\xe2")


class JacuzziSetpoint:
    def __init__(self) -> None:
        self._next_press = 0.0
        self.history: deque[dict[str, object]] = deque(maxlen=128)

    async def adjust(
        self,
        transport: Transport,
        target: int,
        active: Callable[[], bool],
        update: Callable[[JacuzziTemperatures], None],
    ) -> None:
        self.history.clear()
        started = monotonic()

        def record(event: str, value: int | None = None) -> None:
            self.history.append({"seconds": round(monotonic() - started, 1),
                                 "event": event, "raw_setpoint": value})

        record("requested", target)
        reader = FrameReader()
        lights = None
        light_report_hex = None
        observed = None
        presses_at_previous = 0
        previous: int | None = None
        first_step = True
        repeated = False
        resumed = False
        made_progress = False
        last_report_at: float | None = None
        progress_deadline = monotonic() + 20
        try:
            async with asyncio.timeout(300):
                await transport.connect()
                while active():
                    remaining = progress_deadline - monotonic()
                    try:
                        if remaining <= 0:
                            raise TimeoutError
                        chunk = await asyncio.wait_for(transport.read(), remaining)
                    except TimeoutError as err:
                        if not active():
                            return
                        if made_progress and not resumed:
                            # The outstanding step may already have landed. Read
                            # from a fresh connection before deciding to press again.
                            await transport.close()
                            reader.reset()
                            record("reconnect", previous)
                            resumed = True
                            await transport.connect()
                            progress_deadline = monotonic() + 20
                            last_report_at = None
                            # Permit one additional press only on a fresh
                            # unchanged report; keep the expected-step check.
                            repeated = False
                            continue
                        if last_report_at is None:
                            reason = "No valid encrypted status received on this connection."
                        elif monotonic() - last_report_at >= 8:
                            reason = "Encrypted status reports stopped arriving."
                        else:
                            reason = "Status reports continued but the setpoint stopped advancing."
                        raise TimeoutError(reason) from err
                    if not chunk:
                        raise ConnectionError("Spa disconnected during adjustment.")
                    latest = None
                    for frame in reader.feed(chunk):
                        light_report = decode_j235_lights(frame)
                        if light_report is not None:
                            lights = light_report
                            light_report_hex = frame.hex()
                        reading = decode_j235_status(frame)
                        if reading is not None:
                            latest = reading
                    if latest is None or not active():
                        continue
                    last_report_at = monotonic()
                    update(replace(latest, lights=lights, light_report_hex=light_report_hex))
                    current = latest.target_raw
                    if current != observed:
                        record("reported", current)
                        observed = current
                    if current == target:
                        record("confirmed", current)
                        return
                    if current is None:
                        raise ValueError("Spa reported an unknown setpoint.")
                    if previous is not None and current != previous:
                        # Two delayed presses can be acknowledged in one report.
                        # Accept only movement accounted for by our actual writes.
                        direction = 1 if target > previous else -1
                        moved = (current - previous) * direction
                        if not 1 <= moved <= min(presses_at_previous, abs(target - previous)):
                            raise ValueError("Setpoint changed unexpectedly. Check the panel.")
                        previous = None
                        presses_at_previous = 0
                        resumed = False
                        made_progress = True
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
                    presses_at_previous += 1
                    record("warmer" if warmer else "cooler", current)
                    reader.reset()
        except (OSError, ValueError) as err:
            record(str(err) or type(err).__name__, observed)
            raise
        finally:
            await transport.close()
