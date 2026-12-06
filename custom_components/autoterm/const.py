"""Constants for the Autoterm integration."""

from datetime import timedelta
from typing import Final

from .protocol import TemperatureSource, WorkMode

DOMAIN: Final = "autoterm"
MANUFACTURER: Final = "Autoterm"
DEFAULT_NAME: Final = "Autoterm"
DEFAULT_MODEL: Final = "Air 2D"

CONF_TEMPERATURE_ENTITY: Final = "temperature_entity"

UPDATE_INTERVAL: Final = timedelta(seconds=2)
# The heater falls back to its own sensor if it does not get panel
# temperature reports for a while, so they are repeated periodically.
TEMPERATURE_REPORT_INTERVAL: Final = timedelta(seconds=30)

# Temperature modes (settings byte 4). The power mode is not a value of this
# byte: it is temperature source 4 ("no automatic temperature control").
PRESET_KEYS: Final[dict[int, str]] = {
    WorkMode.HOLD_TEMPERATURE: "hold_temperature",
    WorkMode.HEAT_AND_VENTILATION: "heat_and_ventilation",
    WorkMode.THERMOSTAT: "thermostat",
}
PRESET_POWER: Final = "power_level"

TEMPERATURE_SOURCE_KEYS: Final[dict[int, str]] = {
    TemperatureSource.HEATER: "heater",
    TemperatureSource.PANEL: "panel",
    TemperatureSource.EXTERNAL: "external",
}
