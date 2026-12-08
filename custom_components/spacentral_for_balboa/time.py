"""When the filter cycles start."""

from __future__ import annotations

from datetime import time as dt_time

from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import SpaConfigEntry
from .const import DOMAIN
from .identity import device_key, entity_unique_id
from .jacuzzi_coordinator import JacuzziCoordinator
from .entity import BalboaEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SpaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Always created.

    Waiting for the filter cycle frame would make the entities depend on a
    message that can be lost to a bus collision -- and unlike the configuration
    gap-filler, platform setup runs only once, so they would never appear at
    all. They report unknown until the frame arrives instead.
    """
    if isinstance(entry.runtime_data, JacuzziCoordinator):
        async_add_entities([JacuzziClock(entry)])
        return
    async_add_entities(BalboaFilterCycleStart(entry, cycle) for cycle in (1, 2))


class BalboaFilterCycleStart(BalboaEntity, TimeEntity):
    """Start time of one filter cycle."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: SpaConfigEntry, cycle: int) -> None:
        super().__init__(entry, f"filter_cycle_{cycle}_start")
        self._cycle = cycle

    @property
    def native_value(self) -> dt_time | None:
        cycles = self.spa.filter_cycles
        if cycles is None:
            return None
        return dt_time(*cycles.start(self._cycle))

    async def async_set_value(self, value: dt_time) -> None:
        cycles = self.spa.filter_cycles
        if cycles is None:
            return
        await self._client.set_filter_cycles(
            cycles.with_start(self._cycle, value.hour, value.minute)
        )


class JacuzziClock(CoordinatorEntity[JacuzziCoordinator], TimeEntity):
    """The controller's local clock, changed only by an explicit request."""

    _attr_has_entity_name = True
    _attr_name = "Set tub time"
    _attr_icon = "mdi:clock-edit-outline"

    def __init__(self, entry: SpaConfigEntry) -> None:
        super().__init__(entry.runtime_data)
        self._attr_unique_id = entity_unique_id(entry, "set_tub_time")
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, device_key(entry))})

    @property
    def native_value(self) -> dt_time | None:
        clock = self.coordinator.data.tub_time
        return dt_time.fromisoformat(clock) if clock else None

    async def async_set_value(self, value: dt_time) -> None:
        await self.coordinator.set_clock(value.hour, value.minute)
