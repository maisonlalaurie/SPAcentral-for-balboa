"""Sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from time import monotonic
from typing import Any, ClassVar

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from homeassistant.util import dt as dt_util

from . import SpaConfigEntry
from .balboa import FAULT_CODES, SpaState, TemperatureUnit
from .balboa.jacuzzi import heat_window_offset, minutes_until_heat_window, uv_days_remaining
from .entity import BalboaEntity
from .const import DOMAIN
from .identity import device_key, entity_unique_id
from .jacuzzi_coordinator import JacuzziCoordinator


@dataclass(frozen=True, kw_only=True)
class BalboaSensorDescription(SensorEntityDescription):
    """A sensor plus how to read it out of the state."""

    value: Callable[[SpaState], float | str | None]
    exists: Callable[[SpaState], bool] = lambda _state: True


def _temperature_unit(state: SpaState) -> str:
    if state.status and state.status.temperature_unit is TemperatureUnit.FAHRENHEIT:
        return UnitOfTemperature.FAHRENHEIT
    return UnitOfTemperature.CELSIUS


SENSORS: tuple[BalboaSensorDescription, ...] = (
    BalboaSensorDescription(
        key="water_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda state: state.status.current_temperature if state.status else None,
    ),
    BalboaSensorDescription(
        key="target_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        entity_registry_enabled_default=False,
        value=lambda state: state.status.target_temperature if state.status else None,
    ),
    BalboaSensorDescription(
        key="heat_mode",
        device_class=SensorDeviceClass.ENUM,
        options=["ready", "rest", "ready_in_rest"],
        value=lambda state: state.status.heat_mode.name.lower() if state.status else None,
    ),
    BalboaSensorDescription(
        key="temperature_range",
        device_class=SensorDeviceClass.ENUM,
        options=["low", "high"],
        value=lambda state: (
            state.status.temperature_range.name.lower() if state.status else None
        ),
    ),
    BalboaSensorDescription(
        key="spa_time",
        icon="mdi:clock-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        # The controller's own clock, read from the status broadcast -- distinct
        # from `sync_clock` (button.py) and the hourly sync option, which only
        # *write* Home Assistant's time to it. Without this there was no way to
        # confirm a sync actually landed short of reading the spa's own panel.
        value=lambda state: (
            f"{state.status.hour:02d}:{state.status.minute:02d}" if state.status else None
        ),
    ),
    BalboaSensorDescription(
        key="notification",
        device_class=SensorDeviceClass.ENUM,
        options=["none", "filter", "sanitizer", "ph"],
        value=lambda state: (
            state.status.notification.name.lower() if state.status else None
        ),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SpaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Create only the sensors this particular spa can actually feed."""
    if isinstance(entry.runtime_data, JacuzziCoordinator):
        async_add_entities(
            JacuzziTemperatureSensor(entry, entry.runtime_data, key)
            for key in ("water_temperature", "target_temperature")
        )
        async_add_entities(
            JacuzziStatusSensor(entry, entry.runtime_data, key, name)
            for key, name in (
                ("tub_time", "Tub time"),
                ("jets_1", "Jets 1"),
                ("jets_2", "Jets 2"),
                ("lights", "Lights"),
                ("heat_programme", "Heating programme"),
                ("clearray_uv_code", "CLEARRAY UV reported code"),
                ("panel_alert", "Panel alert"),
            )
        )
        async_add_entities(
            JacuzziMaintenanceSensor(entry, entry.runtime_data, key, name)
            for key, name in (
                ("filter_change_days", "Filter change days remaining"),
                ("water_change_days", "Water change days remaining"),
            )
        )
        async_add_entities([JacuzziHeatWindowSensor(entry, entry.runtime_data), JacuzziBulbTimer(entry)])
        return
    state = entry.runtime_data.state
    entities: list[BalboaEntity] = [
        BalboaSensor(entry, description)
        for description in SENSORS
        if description.exists(state)
    ]
    entities.append(BalboaLastFault(entry))
    async_add_entities(entities)


class BalboaSensor(BalboaEntity, SensorEntity):
    """One value read out of the status frame."""

    entity_description: BalboaSensorDescription

    def __init__(
        self, entry: SpaConfigEntry, description: BalboaSensorDescription
    ) -> None:
        super().__init__(entry, description.key)
        self.entity_description = description

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Follow the controller: it can be switched between °C and °F."""
        if self.entity_description.device_class is SensorDeviceClass.TEMPERATURE:
            return _temperature_unit(self.spa)
        return None

    @property
    def native_value(self) -> float | str | None:
        return self.entity_description.value(self.spa)


class BalboaLastFault(BalboaEntity, SensorEntity):
    """The most recent entry of the controller's fault log.

    The whole log is read -- 24 entries, a depth confirmed by asking for entry
    24 and getting entry 0 back. Which one is newest is decided by the reported
    age, not by position, so a lost answer cannot promote an old entry.
    The full log is in the diagnostics download.
    """

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_options: ClassVar[list[str]] = [
        *sorted(set(FAULT_CODES.values())),
        "unknown",
    ]

    def __init__(self, entry: SpaConfigEntry) -> None:
        super().__init__(entry, "last_fault")

    @property
    def native_value(self) -> str | None:
        fault = self.spa.latest_fault
        if fault is None:
            return None
        # Codes outside our table would break the enum contract.
        return fault.name if fault.name in FAULT_CODES.values() else "unknown"

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """The detail behind the code, including the raw one we may not know."""
        fault = self.spa.latest_fault
        if fault is None:
            return None
        target, sensor_a, sensor_b = fault.temperatures(self._client.temperature_unit)
        return {
            "code": fault.code,
            "days_ago": fault.days_ago,
            "time": f"{fault.hour:02d}:{fault.minute:02d}",
            "target_temperature": target,
            "sensor_a_temperature": sensor_a,
            "sensor_b_temperature": sensor_b,
            "fault_counter": fault.counter,
        }


class JacuzziTemperatureSensor(CoordinatorEntity[JacuzziCoordinator], SensorEntity):
    """A temperature reported by an encrypted Jacuzzi controller."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.TEMPERATURE

    def __init__(self, entry: SpaConfigEntry, coordinator: JacuzziCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_translation_key = key
        self._attr_unique_id = entity_unique_id(entry, key)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_key(entry))}, name=entry.title,
            manufacturer="Jacuzzi",
        )
        self._target = key == "target_temperature"
        self._celsius = entry.options.get("wire_unit", "F") == "C"
        self._attr_native_unit_of_measurement = (
            UnitOfTemperature.CELSIUS if self._celsius else UnitOfTemperature.FAHRENHEIT
        )

    @property
    def native_value(self) -> float | None:
        reading = self.coordinator.data
        raw = reading.target_raw if self._target else reading.current_raw
        if raw is None:
            return None
        return raw / 2 if self._celsius else raw


class JacuzziStatusSensor(CoordinatorEntity[JacuzziCoordinator], SensorEntity):
    """One observed panel value on the encrypted controller."""

    _attr_has_entity_name = True

    def __init__(self, entry: SpaConfigEntry, coordinator: JacuzziCoordinator,
                 key: str, name: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_name = name
        self._attr_unique_id = entity_unique_id(entry, key)
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, device_key(entry))})

    @property
    def native_value(self) -> str | int | None:
        return getattr(self.coordinator.data, self._key)


class JacuzziMaintenanceSensor(JacuzziStatusSensor):
    """Remaining days reported by the controller's maintenance reminder."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.DAYS


class JacuzziBulbTimer(JacuzziMaintenanceSensor):
    """Read the CLEARRAY lamp countdown using its last panel calibration."""

    def __init__(self, entry: SpaConfigEntry) -> None:
        super().__init__(entry, entry.runtime_data, "uv_bulb_days", "UV bulb change days remaining")
        reference = entry.options.get("uv_reference_date")
        self._due = date.fromisoformat(reference) if reference else None
        self._last_match: int | None = None
        self._matched_at = 0.0
        self._observe()

    def _observe(self) -> None:
        if self._due is None or not self.coordinator.last_update_success:
            return
        expected = (self._due - dt_util.now().date()).days
        code = self.coordinator.data.panel_display_code
        reading = uv_days_remaining(code, expected)
        if reading is not None:
            self._last_match = reading
            self._matched_at = monotonic()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._observe()
        super()._handle_coordinator_update()

    @property
    def native_value(self) -> int | None:
        # A menu visit can occupy a few 30-second polls. Expire an old
        # value if a bulb reset or a persistent mismatch prevents readback.
        if monotonic() - self._matched_at <= 120:
            return self._last_match
        return None

    @property
    def extra_state_attributes(self) -> dict[str, str | int | None]:
        code = self.coordinator.data.panel_display_code
        expected = None if self._due is None else (self._due - dt_util.now().date()).days
        if expected is None:
            status = "calibration_required"
        elif code is None:
            status = "no_display_field"
        elif uv_days_remaining(code, expected) is not None:
            status = "matches_reference"
        else:
            status = "waiting_for_home_screen"
        return {
            "reading_status": status,
            "panel_display_byte": None if code is None else f"0x{code:02X}",
            "reference_days": expected,
        }


class JacuzziHeatWindowSensor(CoordinatorEntity[JacuzziCoordinator], SensorEntity):
    """Scheduled heating eligibility according to the displayed tub time."""

    _attr_has_entity_name = True
    _attr_name = "Time until heating window"
    _attr_icon = "mdi:timer-outline"

    def __init__(self, entry: SpaConfigEntry, coordinator: JacuzziCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = entity_unique_id(entry, "time_until_heating_window")
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, device_key(entry))})

    @property
    def native_value(self) -> str | None:
        panel = self.coordinator.data
        minutes = heat_window_offset(panel.heat_programme, panel.tub_time)
        if minutes is None:
            return None
        hours, remainder = divmod(abs(minutes), 60)
        sign = "-" if minutes < 0 else ""
        return f"{sign}{hours}h {remainder:02d}m"

    @property
    def extra_state_attributes(self) -> dict[str, str | int | None]:
        panel = self.coordinator.data
        raw = panel.heat_programme_raw
        return {
            "tub_time": panel.tub_time,
            "heating_programme": panel.heat_programme,
            "reported_programme_byte": None if raw is None else f"0x{raw:02X}",
            "remaining_minutes": minutes_until_heat_window(panel.heat_programme, panel.tub_time),
            "auto_wait_minutes": minutes_until_heat_window("auto", panel.tub_time),
            "day_wait_minutes": minutes_until_heat_window("day", panel.tub_time),
            "eco_wait_minutes": minutes_until_heat_window("eco", panel.tub_time),
        }
