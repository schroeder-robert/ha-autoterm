"""Climate entity for Autoterm heaters."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    FAN_AUTO,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AutotermConfigEntry
from .const import DOMAIN, PRESET_KEYS, PRESET_POWER
from .entity import AutotermEntity
from .protocol import (
    LEVEL_MAX,
    LEVEL_MIN,
    TARGET_TEMPERATURE_MAX,
    TARGET_TEMPERATURE_MIN,
    TemperatureSource,
)

PARALLEL_UPDATES = 1

PRESET_TO_MODE = {key: mode for mode, key in PRESET_KEYS.items()}

# Status code -> what the heater is doing (2.x ignition phases handled separately).
_ACTION_BY_CODE: dict[tuple[int, int], HVACAction] = {
    (0, 1): HVACAction.OFF,
    (1, 0): HVACAction.FAN,
    (1, 1): HVACAction.FAN,
    (3, 0): HVACAction.HEATING,
    (3, 35): HVACAction.FAN,
    (3, 4): HVACAction.FAN,
    (3, 5): HVACAction.IDLE,
    (4, 0): HVACAction.FAN,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AutotermConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the climate entity."""
    async_add_entities([AutotermClimate(entry.runtime_data)])


class AutotermClimate(AutotermEntity, ClimateEntity):
    """The heater as a thermostat."""

    _attr_name = None
    _attr_translation_key = "heater"
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT, HVACMode.FAN_ONLY]
    _attr_min_temp = TARGET_TEMPERATURE_MIN
    _attr_max_temp = TARGET_TEMPERATURE_MAX
    _attr_target_temperature_step = 1
    _attr_preset_modes = [*PRESET_TO_MODE, PRESET_POWER]
    _attr_fan_modes = [
        FAN_AUTO,
        *(str(level) for level in range(LEVEL_MIN, LEVEL_MAX + 1)),
    ]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, coordinator) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, "climate")

    @property
    def hvac_mode(self) -> HVACMode:
        """Return the current mode derived from the status code."""
        status = self.coordinator.data.status
        if status.is_off:
            return HVACMode.OFF
        if status.is_fan_only:
            return HVACMode.FAN_ONLY
        return HVACMode.HEAT

    @property
    def hvac_action(self) -> HVACAction | None:
        """Return what the heater is currently doing."""
        code = self.coordinator.data.status.code
        if code[0] == 2:  # glow plug / ignition phases
            return HVACAction.PREHEATING
        return _ACTION_BY_CODE.get(code)

    @property
    def current_temperature(self) -> float | None:
        """Return the temperature of the sensor the heater regulates on."""
        data = self.coordinator.data
        source = self.coordinator.sensor_source
        if source == TemperatureSource.HEATER:
            return data.status.intake_temperature
        if source == TemperatureSource.EXTERNAL:
            return data.status.external_temperature
        if source == TemperatureSource.PANEL:
            return self.coordinator.reported_temperature
        return None

    @property
    def target_temperature(self) -> float:
        """Return the target temperature."""
        return self.coordinator.data.settings.target_temperature

    @property
    def preset_mode(self) -> str | None:
        """Return the work mode."""
        if self.coordinator.power_mode:
            return PRESET_POWER
        return PRESET_KEYS.get(self.coordinator.data.settings.mode)

    @property
    def fan_mode(self) -> str:
        """Return the power level, ``auto`` while the heater picks it itself."""
        if self.hvac_mode != HVACMode.FAN_ONLY and not self.coordinator.power_mode:
            return FAN_AUTO
        return str(self.coordinator.data.settings.level)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Start or stop the heater."""
        if hvac_mode == HVACMode.OFF:
            await self.coordinator.async_turn_off()
        elif hvac_mode == HVACMode.FAN_ONLY:
            await self.coordinator.async_start_fan_only()
        else:
            await self.coordinator.async_start_heating()

    async def async_turn_on(self) -> None:
        """Start heating."""
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self) -> None:
        """Stop the heater."""
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the target temperature (and optionally the mode)."""
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self.coordinator.async_update_settings(
                target_temperature=round(temperature)
            )
        if (hvac_mode := kwargs.get(ATTR_HVAC_MODE)) is not None:
            await self.async_set_hvac_mode(hvac_mode)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set the work mode."""
        if preset_mode == PRESET_POWER:
            await self.coordinator.async_set_power_mode()
        else:
            await self.coordinator.async_set_temperature_mode(
                PRESET_TO_MODE[preset_mode]
            )

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        """Set the power level.

        The heater only runs at a chosen level in the power mode (temperature
        source 4, "no automatic temperature control"); in the temperature
        modes it picks the level itself (``auto``). Choosing a level switches
        to the power mode, ``auto`` back to the temperature mode on the last
        used sensor. In ventilation the level is part of the start command.
        """
        if fan_mode == FAN_AUTO:
            if self.hvac_mode == HVACMode.FAN_ONLY:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="auto_not_in_fan_only"
                )
            await self.coordinator.async_set_temperature_mode()
            return
        level = int(fan_mode)
        if self.hvac_mode == HVACMode.FAN_ONLY:
            await self.coordinator.async_update_settings(level=level)
            await self.coordinator.async_start_fan_only()
            return
        await self.coordinator.async_set_power_mode(level)
