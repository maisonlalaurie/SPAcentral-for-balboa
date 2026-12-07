"""Spa panel buttons and manual clock sync."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SpaConfigEntry, sync_clock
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
        async_add_entities(JacuzziPumpButton(entry, pump) for pump in (1, 2))
        return
    async_add_entities([BalboaSyncClockButton(entry)])


class BalboaSyncClockButton(BalboaEntity, ButtonEntity):
    """Push Home Assistant's current time to the spa right now.

    Independent of the `sync_time` option, which only controls the hourly
    background sync -- this is a distinct, user-initiated action.
    """

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: SpaConfigEntry) -> None:
        super().__init__(entry, "sync_clock")

    async def async_press(self) -> None:
        await sync_clock(self._client)


class JacuzziPumpButton(CoordinatorEntity[JacuzziCoordinator], ButtonEntity):
    """Press the same momentary button as the topside panel."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:pump"

    def __init__(self, entry: SpaConfigEntry, pump: int) -> None:
        super().__init__(entry.runtime_data)
        self._pump = pump
        self._attr_name = f"Pump {pump}"
        self._attr_unique_id = entity_unique_id(entry, f"press_pump_{pump}")
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, device_key(entry))})

    async def async_press(self) -> None:
        await self.coordinator.press_pump(self._pump)
