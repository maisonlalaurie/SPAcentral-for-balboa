"""Spa lighting."""

from __future__ import annotations

from typing import Any, ClassVar

from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SpaConfigEntry
from .balboa import MAX_LIGHTS, ToggleItem
from .entity import BalboaEntity
from .const import DOMAIN
from .identity import device_key, entity_unique_id
from .jacuzzi_coordinator import JacuzziCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SpaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    if isinstance(entry.runtime_data, JacuzziCoordinator):
        async_add_entities([JacuzziLight(entry)])
        return
    state = entry.runtime_data.state
    async_add_entities(
        BalboaLight(entry, index) for index in range(MAX_LIGHTS) if state.has_light(index)
    )


class BalboaLight(BalboaEntity, LightEntity):
    """A light circuit. The protocol offers on and off, nothing else."""

    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes: ClassVar[set[ColorMode]] = {ColorMode.ONOFF}

    def __init__(self, entry: SpaConfigEntry, index: int) -> None:
        super().__init__(entry, f"light_{index + 1}")
        self._index = index

    @property
    def is_on(self) -> bool:
        """The requested state while a switch is in flight, then the reported one.

        See `SpaClient.pending_on`: the status can lag the toggle by up to
        2 s, and showing the old state in the meantime invites a second
        press that switches the light straight back.
        """
        pending = self._client.pending_on(ToggleItem.light(self._index))
        if pending is not None:
            return pending
        return self.spa.is_light_on(self._index)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._client.set_light(self._index, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._client.set_light(self._index, False)


class JacuzziLight(CoordinatorEntity[JacuzziCoordinator], LightEntity):
    """On/off control backed by the encrypted light status broadcast."""

    _attr_has_entity_name = True
    _attr_name = "Spa light"
    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes: ClassVar[set[ColorMode]] = {ColorMode.ONOFF}

    def __init__(self, entry: SpaConfigEntry) -> None:
        super().__init__(entry.runtime_data)
        self._attr_unique_id = entity_unique_id(entry, "spa_light")
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, device_key(entry))})

    @property
    def is_on(self) -> bool | None:
        reported = self.coordinator.data.lights
        return None if reported is None else reported == "on"

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.set_light(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.set_light(False)
