"""Diagnostics: current settings bytes and status of the heater."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.core import HomeAssistant

from . import AutotermConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: AutotermConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data
    settings = data.settings if data else None
    return {
        "options": dict(entry.options),
        "version": asdict(coordinator.version)
        if hasattr(coordinator, "version")
        else None,
        "settings": asdict(settings) if settings else None,
        "settings_payload": settings.to_payload().hex(" ") if settings else None,
        "power_mode": coordinator.power_mode if data else None,
        "remembered_sensor": int(coordinator.sensor_source),
        "status": asdict(data.status) if data else None,
        "status_code": data.status.code_str if data else None,
    }
