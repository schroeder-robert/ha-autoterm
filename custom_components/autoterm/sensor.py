"""Sensors for Autoterm heaters."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    REVOLUTIONS_PER_MINUTE,
    EntityCategory,
    UnitOfElectricPotential,
    UnitOfFrequency,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AutotermConfigEntry
from .coordinator import AutotermCoordinator
from .entity import AutotermEntity
from .protocol import STATUS_KEYS

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class AutotermSensorDescription(SensorEntityDescription):
    """Sensor description with a value getter."""

    value_fn: Callable[[AutotermCoordinator], float | str | None]


SENSORS: tuple[AutotermSensorDescription, ...] = (
    AutotermSensorDescription(
        key="status",
        translation_key="status",
        device_class=SensorDeviceClass.ENUM,
        options=list(STATUS_KEYS.values()),
        value_fn=lambda c: c.data.status.key,
    ),
    AutotermSensorDescription(
        key="status_code",
        translation_key="status_code",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.data.status.code_str,
    ),
    AutotermSensorDescription(
        key="intake_temperature",
        translation_key="intake_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda c: c.data.status.intake_temperature,
    ),
    AutotermSensorDescription(
        key="external_temperature",
        translation_key="external_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        entity_registry_enabled_default=False,
        value_fn=lambda c: c.data.status.external_temperature,
    ),
    AutotermSensorDescription(
        key="heat_exchanger_temperature",
        translation_key="heat_exchanger_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda c: c.data.status.heat_exchanger_temperature,
    ),
    AutotermSensorDescription(
        key="reported_temperature",
        translation_key="reported_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.reported_temperature,
    ),
    AutotermSensorDescription(
        key="voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.data.status.voltage,
    ),
    AutotermSensorDescription(
        key="fan_rpm_actual",
        translation_key="fan_rpm_actual",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=REVOLUTIONS_PER_MINUTE,
        value_fn=lambda c: c.data.status.fan_rpm_actual,
    ),
    AutotermSensorDescription(
        key="fan_rpm_target",
        translation_key="fan_rpm_target",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=REVOLUTIONS_PER_MINUTE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.data.status.fan_rpm_target,
    ),
    AutotermSensorDescription(
        key="fuel_pump_frequency",
        translation_key="fuel_pump_frequency",
        device_class=SensorDeviceClass.FREQUENCY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfFrequency.HERTZ,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c: c.data.status.fuel_pump_frequency,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AutotermConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(AutotermSensor(coordinator, d) for d in SENSORS)


class AutotermSensor(AutotermEntity, SensorEntity):
    """A value read from the heater."""

    entity_description: AutotermSensorDescription

    def __init__(
        self, coordinator: AutotermCoordinator, description: AutotermSensorDescription
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | str | None:
        """Return the value."""
        return self.entity_description.value_fn(self.coordinator)
