"""The Autoterm air heater integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PORT, Platform
from homeassistant.core import HomeAssistant

from .client import AutotermClient
from .coordinator import AutotermCoordinator

PLATFORMS: list[Platform] = [Platform.CLIMATE, Platform.SELECT, Platform.SENSOR]

type AutotermConfigEntry = ConfigEntry[AutotermCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: AutotermConfigEntry) -> bool:
    """Set up an Autoterm heater from a config entry."""
    client = AutotermClient(entry.data[CONF_PORT])
    coordinator = AutotermCoordinator(hass, entry, client)
    try:
        # Raises ConfigEntryNotReady -> Home Assistant retries with backoff.
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await client.close()
        raise

    entry.runtime_data = coordinator
    entry.async_on_unload(client.close)
    coordinator.async_setup_temperature_tracking()
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AutotermConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_update_listener(
    hass: HomeAssistant, entry: AutotermConfigEntry
) -> None:
    """Reload when the options change."""
    await hass.config_entries.async_reload(entry.entry_id)
