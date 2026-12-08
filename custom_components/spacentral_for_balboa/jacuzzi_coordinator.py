"""Sample encrypted Jacuzzi temperature broadcasts."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import build_transport
from .balboa import jacuzzi_controls
from .balboa.jacuzzi_clock import set_clock
from .balboa.jacuzzi import MAINTENANCE_ALERTS, JacuzziTemperatures
from .balboa.jacuzzi_setpoint import JacuzziSetpoint
from .balboa.protocol import Protocol, read_protocol


CLOCK_EDIT_DELAY = 5
CLOCK_RECOVERY_SECONDS = 30


class JacuzziCoordinator(DataUpdateCoordinator[JacuzziTemperatures]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass, logging.getLogger(__name__), name="Encrypted Jacuzzi",
            config_entry=entry, update_interval=timedelta(seconds=30),
            always_update=False,
        )
        self._io_lock = asyncio.Lock()
        self._wire_unit = entry.options.get("wire_unit", "F")
        self._adjuster = JacuzziSetpoint()
        self._clock_lock = asyncio.Lock()
        self._clock_generation = 0
        self._clock_ready_at = 0.0
        self._generation = 0
        self.pending_target: float | None = None
        entry.async_on_unload(self.cancel_adjustment)
        self.transport = build_transport(entry.data)

    def register_maintenance_alerts(self, entry: ConfigEntry) -> None:
        notification_id = f"spacentral_maintenance_{entry.entry_id}"
        previous: int | None = None

        @callback
        def update() -> None:
            nonlocal previous
            code = self.data.panel_alert_code
            if not self.last_update_success or code is None or code == previous:
                return
            previous = code
            if message := MAINTENANCE_ALERTS.get(code):
                persistent_notification.async_create(
                    self.hass, message, title=f"{entry.title} maintenance",
                    notification_id=notification_id,
                )
            else:
                persistent_notification.async_dismiss(self.hass, notification_id)

        entry.async_on_unload(self.async_add_listener(update))
        update()

    async def _async_update_data(self) -> JacuzziTemperatures:
        try:
            async with self._io_lock:
                _, reading = await read_protocol(self.transport, Protocol.JACUZZI)
        except OSError as err:
            raise UpdateFailed(f"Could not read Jacuzzi status: {err}") from err
        if reading is None:
            raise UpdateFailed("Missing encrypted Jacuzzi temperature fields")
        return reading

    @property
    def adjustment_history(self) -> list[dict[str, object]]:
        return list(self._adjuster.history)

    def cancel_adjustment(self) -> None:
        self._generation += 1
        self.pending_target = None

    @property
    def celsius(self) -> bool:
        return self._wire_unit == "C"

    async def set_clock(self, hour: int, minute: int) -> None:
        self._clock_generation += 1
        generation = self._clock_generation
        loop = asyncio.get_running_loop()
        # HA may submit the hour and minute as separate complete values.
        await asyncio.sleep(CLOCK_EDIT_DELAY)
        async with self._clock_lock:
            if generation != self._clock_generation:
                return
            delay = self._clock_ready_at - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            async with self._io_lock:
                if generation != self._clock_generation:
                    return
                try:
                    await set_clock(self.transport, hour, minute)
                except (OSError, ValueError) as err:
                    raise HomeAssistantError(f"Could not set tub time: {err}") from err
                finally:
                    self._clock_ready_at = loop.time() + CLOCK_RECOVERY_SECONDS
                    self.hass.async_create_task(self.async_request_refresh())

    async def press_pump(self, pump: int) -> None:
        try:
            async with self._io_lock:
                await jacuzzi_controls.press_pump(self.transport, pump)
        except OSError as err:
            raise HomeAssistantError(f"Pump {pump} press failed: {err}") from err
        await self.async_request_refresh()

    async def set_light(self, on: bool) -> None:
        try:
            async with self._io_lock:
                await jacuzzi_controls.set_light(self.transport, on)
        except OSError as err:
            raise HomeAssistantError(f"Light control failed: {err}") from err
        await self.async_request_refresh()

    async def set_target(self, temperature: float) -> None:
        low, high = (18, 40) if self.celsius else (65, 104)
        raw = temperature * (2 if self.celsius else 1)
        if not low <= temperature <= high or not float(raw).is_integer():
            raise HomeAssistantError("Choose a temperature in the controller's range and step.")
        self._generation += 1
        generation = self._generation
        self.pending_target = temperature
        self.async_update_listeners()

        def active() -> bool:
            return self._generation == generation

        last_raw: int | None = None

        def record(reading: JacuzziTemperatures) -> None:
            nonlocal last_raw
            last_raw = reading.target_raw
            self.async_set_updated_data(reading)

        try:
            async with self._io_lock:
                if active():
                    await self._adjuster.adjust(
                        self.transport, int(raw), active, record
                    )
        except (OSError, ValueError) as err:
            if active():
                unit = self._wire_unit
                reported = "no setpoint received"
                if last_raw is not None:
                    value = last_raw / 2 if self.celsius else last_raw
                    reported = f"last reported setpoint {value:g} °{unit}"
                reason = str(err) or type(err).__name__
                message = f"Requested {temperature:g} °{unit}; {reported}. {reason}"
                logging.getLogger(__name__).warning("%s", message)
                raise HomeAssistantError(message) from err
        finally:
            if active():
                self.pending_target = None
                self.async_update_listeners()
