"""Select entities for Autoterm heater settings."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AutotermConfigEntry
from .const import TEMPERATURE_SOURCE_KEYS
from .coordinator import AutotermCoordinator
from .entity import AutotermEntity
from .protocol import TIMER_MAX_MINUTES

PARALLEL_UPDATES = 1

TIMER_UNLIMITED_OPTION = "unlimited"
TIMER_STEP_MINUTES = 30

SOURCE_BY_KEY = {key: source for source, key in TEMPERATURE_SOURCE_KEYS.items()}


def _format_timer(minutes: int) -> str:
    return f"{minutes // 60}:{minutes % 60:02d}"


TIMER_OPTIONS = {
    _format_timer(m): m
    for m in range(TIMER_STEP_MINUTES, TIMER_MAX_MINUTES + 1, TIMER_STEP_MINUTES)
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AutotermConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the select entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        [AutotermTemperatureSourceSelect(coordinator), AutotermTimerSelect(coordinator)]
    )


class AutotermTemperatureSourceSelect(AutotermEntity, SelectEntity):
    """Sensor the heater regulates on."""

    _attr_translation_key = "temperature_source"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = list(SOURCE_BY_KEY)

    def __init__(self, coordinator: AutotermCoordinator) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, "temperature_source")

    @property
    def current_option(self) -> str | None:
        """Return the sensor used in the temperature modes."""
        return TEMPERATURE_SOURCE_KEYS.get(self.coordinator.sensor_source)

    async def async_select_option(self, option: str) -> None:
        """Change the sensor.

        In the power mode the sensor is only remembered for the next switch
        to a temperature mode; the heater keeps its constant level.
        """
        source = SOURCE_BY_KEY[option]
        if self.coordinator.power_mode:
            self.coordinator.sensor_source = source
            self.async_write_ha_state()
            return
        await self.coordinator.async_update_settings(temperature_source=source)


class AutotermTimerSelect(AutotermEntity, SelectEntity):
    """Run time after which the heater switches off."""

    _attr_translation_key = "timer"
    _attr_options = [TIMER_UNLIMITED_OPTION, *TIMER_OPTIONS]

    def __init__(self, coordinator: AutotermCoordinator) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, "timer")

    @property
    def current_option(self) -> str | None:
        """Return the configured run time."""
        minutes = self.coordinator.data.settings.timer_minutes
        if minutes is None:
            return TIMER_UNLIMITED_OPTION
        option = _format_timer(minutes)
        # Values set on the original panel may not be on the 30 min grid.
        return option if option in TIMER_OPTIONS else None

    async def async_select_option(self, option: str) -> None:
        """Change the run time."""
        await self.coordinator.async_update_settings(
            timer_minutes=TIMER_OPTIONS.get(option)
        )
