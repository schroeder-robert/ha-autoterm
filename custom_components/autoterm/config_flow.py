"""Config flow for the Autoterm integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .client import AutotermClient, AutotermError
from .const import CONF_TEMPERATURE_ENTITY, DEFAULT_NAME, DOMAIN
from .serial_ports import list_serial_ports_with_pyserial

_LOGGER = logging.getLogger(__name__)


class AutotermConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Autoterm."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select the serial port and verify the heater answers."""
        errors: dict[str, str] = {}
        if user_input is not None:
            port = user_input[CONF_PORT]
            self._async_abort_entries_match({CONF_PORT: port})
            client = AutotermClient(port)
            try:
                version = await client.get_version()
            except AutotermError as err:
                _LOGGER.debug("Connection test on %s failed: %s", port, err)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error while testing %s", port)
                errors["base"] = "unknown"
            else:
                _LOGGER.debug("Found heater with firmware %s", version.firmware)
                return self.async_create_entry(
                    title=user_input.get(CONF_NAME) or DEFAULT_NAME,
                    data={CONF_PORT: port},
                )
            finally:
                await client.close()

        ports = [
            SelectOptionDict(value=p.value, label=p.label)
            for p in await self.hass.async_add_executor_job(
                list_serial_ports_with_pyserial
            )
        ]
        schema = vol.Schema(
            {
                vol.Required(CONF_PORT): SelectSelector(
                    SelectSelectorConfig(
                        options=ports,
                        custom_value=True,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(CONF_NAME, default=DEFAULT_NAME): str,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return AutotermOptionsFlow()


class AutotermOptionsFlow(OptionsFlow):
    """Options: which Home Assistant sensor to report as panel temperature."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        schema = vol.Schema(
            {
                vol.Optional(CONF_TEMPERATURE_ENTITY): EntitySelector(
                    EntitySelectorConfig(domain="sensor", device_class="temperature")
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, self.config_entry.options
            ),
        )
