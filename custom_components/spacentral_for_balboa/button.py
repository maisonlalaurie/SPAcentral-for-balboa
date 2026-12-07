"""Manual, one-time clock sync."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SpaConfigEntry, sync_clock
from .const import DOMAIN
from .entity import BalboaEntity
from .identity import device_key, entity_unique_id
from .jacuzzi_coordinator import JacuzziCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SpaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    if isinstance(entry.runtime_data, JacuzziCoordinator):
        async_add_entities([JacuzziDirectTestButton(entry, entry.runtime_data)])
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


class JacuzziDirectTestButton(ButtonEntity):
    """Test whether this controller accepts a standard Balboa setpoint write."""

    _attr_has_entity_name = True
    _attr_translation_key = "direct_setpoint_test"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: SpaConfigEntry, coordinator: JacuzziCoordinator) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = entity_unique_id(entry, "direct_setpoint_test")
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, device_key(entry))})

    async def async_press(self) -> None:
        await self._coordinator.async_test_direct_setpoint()
