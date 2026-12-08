"""The spa itself, as a thermostat."""

from __future__ import annotations

from typing import Any, ClassVar

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SpaConfigEntry
from .balboa import HeatMode, TemperatureRange, TemperatureUnit
from .entity import BalboaEntity
from .const import DOMAIN
from .identity import device_key, entity_unique_id
from .jacuzzi_coordinator import JacuzziCoordinator

#: The controller accepts these ranges; taken from the long-standing Ruby
#: implementation rather than guessed, and independent of the selected range.
LIMITS: dict[TemperatureUnit, tuple[float, float]] = {
    TemperatureUnit.CELSIUS: (10.0, 40.0),
    TemperatureUnit.FAHRENHEIT: (50.0, 106.0),
}

#: Rest is the spa's way of being off: it only heats during a filter cycle.
#: Ready-in-rest is a state the controller enters by itself and cannot be
#: selected, so it is reported but never offered.
HEAT_MODE_TO_HVAC: dict[HeatMode, HVACMode] = {
    HeatMode.READY: HVACMode.HEAT,
    HeatMode.REST: HVACMode.OFF,
    HeatMode.READY_IN_REST: HVACMode.AUTO,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SpaConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    if isinstance(entry.runtime_data, JacuzziCoordinator):
        async_add_entities([JacuzziClimate(entry, entry.runtime_data)])
        return
    async_add_entities([BalboaClimate(entry)])


class BalboaClimate(BalboaEntity, ClimateEntity):
    """Water temperature, heating mode and temperature range in one card."""

    _attr_name = None  # the device name alone reads better here
    _attr_hvac_modes: ClassVar[list[HVACMode]] = [HVACMode.HEAT, HVACMode.OFF]
    _attr_preset_modes: ClassVar[list[str]] = [
        item.name.lower() for item in TemperatureRange
    ]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, entry: SpaConfigEntry) -> None:
        super().__init__(entry, "spa")
        # This entity stands for the spa itself, so it carries the device name
        # rather than one of its own. That means no translation key at all --
        # a key with a null name is rejected by hassfest.
        self._attr_translation_key = None

    @property
    def temperature_unit(self) -> str:
        """Follow the controller, which can be switched between °C and °F."""
        if self._client.temperature_unit is TemperatureUnit.FAHRENHEIT:
            return UnitOfTemperature.FAHRENHEIT
        return UnitOfTemperature.CELSIUS

    @property
    def target_temperature_step(self) -> float:
        return self._client.temperature_step

    @property
    def min_temp(self) -> float:
        return LIMITS[self._client.temperature_unit][0]

    @property
    def max_temp(self) -> float:
        return LIMITS[self._client.temperature_unit][1]

    @property
    def current_temperature(self) -> float | None:
        """None while the controller has not measured yet, e.g. after power-up."""
        return self.spa.status.current_temperature if self.spa.status else None

    @property
    def target_temperature(self) -> float | None:
        """The confirmed value, or a still-in-flight write's requested value.

        Without this, the card would flash to the requested value on click
        (Home Assistant's own optimism) and then visibly fall back to the
        last confirmed value for up to `TOGGLE_CONFIRM_TIMEOUT` while the
        write is still working its way through -- see
        `SpaClient.pending_target_temperature`.
        """
        if (pending := self._client.pending_target_temperature) is not None:
            return pending
        return self.spa.status.target_temperature if self.spa.status else None

    @property
    def hvac_mode(self) -> HVACMode | None:
        if self.spa.status is None:
            return None
        return HEAT_MODE_TO_HVAC.get(self.spa.status.heat_mode)

    @property
    def hvac_action(self) -> HVACAction | None:
        if self.spa.status is None:
            return None
        return HVACAction.HEATING if self.spa.status.heating else HVACAction.IDLE

    @property
    def preset_mode(self) -> str | None:
        if self.spa.status is None:
            return None
        return self.spa.status.temperature_range.name.lower()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self._client.set_target_temperature(float(temperature))

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        mode = HeatMode.READY if hvac_mode is HVACMode.HEAT else HeatMode.REST
        await self._client.set_heat_mode(mode)

    async def async_turn_on(self) -> None:
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        await self._client.set_temperature_range(TemperatureRange[preset_mode.upper()])


class JacuzziClimate(CoordinatorEntity[JacuzziCoordinator], ClimateEntity):
    """Setpoint control for a panel-operated Jacuzzi."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_hvac_mode = HVACMode.HEAT
    _attr_hvac_modes: ClassVar[list[HVACMode]] = [HVACMode.HEAT]
    _attr_supported_features = ClimateEntityFeature.TARGET_TEMPERATURE
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, entry: SpaConfigEntry, coordinator: JacuzziCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = entity_unique_id(entry, "spa")
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, device_key(entry))})
        if coordinator.celsius:
            self._attr_temperature_unit = UnitOfTemperature.CELSIUS
            self._attr_min_temp, self._attr_max_temp = 18.0, 40.0
            self._attr_target_temperature_step = 0.5
        else:
            self._attr_temperature_unit = UnitOfTemperature.FAHRENHEIT
            self._attr_min_temp, self._attr_max_temp = 65.0, 104.0
            self._attr_target_temperature_step = 1.0

    @property
    def hvac_action(self) -> HVACAction | None:
        heating = self.coordinator.data.heating
        if heating is None:
            return None
        return HVACAction.HEATING if heating else HVACAction.IDLE

    def _degrees(self, raw: int | None) -> float | None:
        if raw is None:
            return None
        return raw / 2 if self.coordinator.celsius else float(raw)

    @property
    def current_temperature(self) -> float | None:
        return self._degrees(self.coordinator.data.current_raw)

    @property
    def target_temperature(self) -> float | None:
        pending = self.coordinator.pending_target
        if pending is not None:
            return pending
        return self._degrees(self.coordinator.data.target_raw)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        await self.coordinator.set_target(kwargs[ATTR_TEMPERATURE])
