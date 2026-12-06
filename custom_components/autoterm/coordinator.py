"""Data update coordinator for Autoterm heaters."""

from __future__ import annotations

from dataclasses import dataclass, replace
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from .client import AutotermClient, AutotermError
from .const import (
    CONF_TEMPERATURE_ENTITY,
    DOMAIN,
    PRESET_KEYS,
    TEMPERATURE_REPORT_INTERVAL,
    UPDATE_INTERVAL,
)
from .protocol import Settings, Status, TemperatureSource, Version, WorkMode

if TYPE_CHECKING:
    from . import AutotermConfigEntry

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class AutotermData:
    """Snapshot of the heater state."""

    status: Status
    settings: Settings


class AutotermCoordinator(DataUpdateCoordinator[AutotermData]):
    """Polls status and settings and executes commands."""

    config_entry: AutotermConfigEntry
    version: Version

    def __init__(
        self, hass: HomeAssistant, entry: AutotermConfigEntry, client: AutotermClient
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client
        self.reported_temperature: int | None = None
        self._room_temperature: float | None = None
        self._last_report = None
        # Sensor to return to when leaving the power mode (source 4).
        self.sensor_source: TemperatureSource = (
            TemperatureSource.PANEL
            if entry.options.get(CONF_TEMPERATURE_ENTITY)
            else TemperatureSource.HEATER
        )

    async def _async_setup(self) -> None:
        try:
            self.version = await self.client.get_version()
        except AutotermError as err:
            raise UpdateFailed(f"Cannot read heater version: {err}") from err

    async def _async_update_data(self) -> AutotermData:
        try:
            status = await self.client.get_status()
            settings = await self.client.get_settings()
        except AutotermError as err:
            raise UpdateFailed(str(err)) from err
        self._remember_source(settings)
        await self._async_report_temperature(force=False)
        return AutotermData(status=status, settings=settings)

    def _remember_source(self, settings: Settings) -> None:
        if settings.temperature_source in (
            TemperatureSource.HEATER,
            TemperatureSource.PANEL,
            TemperatureSource.EXTERNAL,
        ):
            self.sensor_source = TemperatureSource(settings.temperature_source)

    @property
    def power_mode(self) -> bool:
        """True in the power mode (constant level, no temperature control)."""
        return self.data.settings.temperature_source == TemperatureSource.MANUAL

    async def async_set_power_mode(self, level: int | None = None) -> None:
        """Run at a constant power level (temperature source 4)."""
        changes: dict[str, Any] = {"temperature_source": TemperatureSource.MANUAL}
        if level is not None:
            changes["level"] = level
        await self.async_update_settings(**changes)

    async def async_set_temperature_mode(self, mode: int | None = None) -> None:
        """Regulate on the remembered sensor, optionally with a new mode."""
        changes: dict[str, Any] = {"temperature_source": self.sensor_source}
        if mode is not None:
            changes["mode"] = mode
        elif self.data.settings.mode not in PRESET_KEYS:
            changes["mode"] = WorkMode.HOLD_TEMPERATURE
        await self.async_update_settings(**changes)

    # -- commands -------------------------------------------------------

    async def _async_command(self, coro) -> Any:
        try:
            return await coro
        except AutotermError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="communication_error",
                translation_placeholders={"error": str(err)},
            ) from err

    async def async_update_settings(self, **changes: Any) -> None:
        """Change one or more settings and store the confirmed result."""
        settings = replace(self.data.settings, **changes)
        confirmed = await self._async_command(self.client.set_settings(settings))
        self._remember_source(confirmed)
        self.async_set_updated_data(replace(self.data, settings=confirmed))
        rejected = [
            key for key, value in changes.items() if getattr(confirmed, key) != value
        ]
        if rejected:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="setting_rejected",
                translation_placeholders={"settings": ", ".join(rejected)},
            )

    async def async_start_heating(self) -> None:
        """Start heating with the current settings."""
        await self._async_command(self.client.start_heating(self.data.settings))
        await self.async_request_refresh()

    async def async_start_fan_only(self) -> None:
        """Start ventilation without combustion."""
        await self._async_command(self.client.start_fan_only(self.data.settings.level))
        await self.async_request_refresh()

    async def async_turn_off(self) -> None:
        """Turn the heater off."""
        await self._async_command(self.client.turn_off(self.data.settings))
        await self.async_request_refresh()

    # -- room temperature reporting ------------------------------------

    @callback
    def async_setup_temperature_tracking(self) -> None:
        """Forward a Home Assistant temperature sensor to the heater."""
        entity_id = self.config_entry.options.get(CONF_TEMPERATURE_ENTITY)
        if not entity_id:
            return
        self._update_room_temperature(self.hass.states.get(entity_id))
        self.config_entry.async_on_unload(
            async_track_state_change_event(
                self.hass, entity_id, self._async_temperature_changed
            )
        )

    @callback
    def _update_room_temperature(self, state) -> None:
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            self._room_temperature = None
            return
        try:
            value = float(state.state)
        except ValueError:
            self._room_temperature = None
            return
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT, UnitOfTemperature.CELSIUS)
        if unit != UnitOfTemperature.CELSIUS:
            try:
                value = TemperatureConverter.convert(
                    value, unit, UnitOfTemperature.CELSIUS
                )
            except HomeAssistantError:
                self._room_temperature = None
                return
        self._room_temperature = value

    async def _async_temperature_changed(
        self, event: Event[EventStateChangedData]
    ) -> None:
        previous = self._room_temperature
        self._update_room_temperature(event.data["new_state"])
        if self._room_temperature is not None and (
            previous is None or round(previous) != round(self._room_temperature)
        ):
            await self._async_report_temperature(force=True)

    async def _async_report_temperature(self, *, force: bool) -> None:
        if self._room_temperature is None:
            return
        now = dt_util.utcnow()
        if (
            not force
            and self._last_report is not None
            and now - self._last_report < TEMPERATURE_REPORT_INTERVAL
        ):
            return
        try:
            self.reported_temperature = await self.client.report_temperature(
                self._room_temperature
            )
        except AutotermError as err:
            _LOGGER.debug("Reporting temperature failed: %s", err)
            return
        self._last_report = now
        if force and self.data is not None:
            self.async_update_listeners()
