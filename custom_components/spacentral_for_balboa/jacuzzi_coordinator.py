"""Sample encrypted Jacuzzi temperature broadcasts."""

from __future__ import annotations

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import build_transport
from .balboa.jacuzzi import JacuzziTemperatures
from .balboa.protocol import Protocol, read_protocol


class JacuzziCoordinator(DataUpdateCoordinator[JacuzziTemperatures]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass, logging.getLogger(__name__), name="Encrypted Jacuzzi",
            config_entry=entry, update_interval=timedelta(seconds=30),
            always_update=False,
        )
        self.transport = build_transport(entry.data)

    async def _async_update_data(self) -> JacuzziTemperatures:
        try:
            _, reading = await read_protocol(self.transport, Protocol.JACUZZI)
        except OSError as err:
            raise UpdateFailed(f"Could not read Jacuzzi status: {err}") from err
        if reading is None:
            raise UpdateFailed("Missing encrypted Jacuzzi temperature fields")
        return reading
