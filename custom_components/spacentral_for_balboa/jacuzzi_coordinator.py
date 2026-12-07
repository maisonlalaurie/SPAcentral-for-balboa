"""Sample encrypted Jacuzzi temperature broadcasts."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import build_transport
from .balboa.jacuzzi import JacuzziTemperatures
from .balboa.jacuzzi_test_write import test_direct_setpoint
from .balboa.protocol import Protocol, read_protocol


class JacuzziCoordinator(DataUpdateCoordinator[JacuzziTemperatures]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass, logging.getLogger(__name__), name="Encrypted Jacuzzi",
            config_entry=entry, update_interval=timedelta(seconds=30),
            always_update=False,
        )
        self._io_lock = asyncio.Lock()
        self._wire_unit = entry.options.get("wire_unit", "F")
        self.transport = build_transport(entry.data)

    async def _async_update_data(self) -> JacuzziTemperatures:
        try:
            async with self._io_lock:
                _, reading = await read_protocol(self.transport, Protocol.JACUZZI)
        except OSError as err:
            raise UpdateFailed(f"Could not read Jacuzzi status: {err}") from err
        if reading is None:
            raise UpdateFailed("Missing encrypted Jacuzzi temperature fields")
        return reading

    async def async_test_direct_setpoint(self) -> None:
        if self._wire_unit != "C":
            raise HomeAssistantError("Select Celsius wire units before running this test.")
        async with self._io_lock:
            try:
                reading = await test_direct_setpoint(self.transport)
            except ValueError as err:
                raise HomeAssistantError(str(err)) from err
            except OSError as err:
                raise HomeAssistantError(
                    "No confirmed 38.5 °C response. Check the topside setpoint."
                ) from err
            self.async_set_updated_data(reading)
