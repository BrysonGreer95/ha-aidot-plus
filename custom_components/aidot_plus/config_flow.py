"""Config flow for AiDot Plus."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector
import voluptuous as vol

from .const import AIDOT_DOMAIN, CONF_BULB_COUNT, DEFAULT_BULB_COUNT, DOMAIN
from .pattern import MAX_BULBS

BULB_COUNT_SELECTOR = selector.NumberSelector(
    selector.NumberSelectorConfig(
        min=1, max=MAX_BULBS, step=1, mode=selector.NumberSelectorMode.BOX
    )
)


def _schema(default: int) -> vol.Schema:
    return vol.Schema({vol.Required(CONF_BULB_COUNT, default=default): BULB_COUNT_SELECTOR})


class AidotPlusConfigFlow(ConfigFlow, domain=DOMAIN):
    """One entry covers every AiDot account."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the light count."""
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if not self.hass.config_entries.async_entries(AIDOT_DOMAIN):
            return self.async_abort(reason="aidot_missing")
        if user_input is not None:
            return self.async_create_entry(
                title="AiDot Plus",
                data={CONF_BULB_COUNT: int(user_input[CONF_BULB_COUNT])},
            )
        return self.async_show_form(step_id="user", data_schema=_schema(DEFAULT_BULB_COUNT))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Let the light count change later."""
        return AidotPlusOptionsFlow()


class AidotPlusOptionsFlow(OptionsFlow):
    """Change the light count."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the light count."""
        if user_input is not None:
            return self.async_create_entry(data={CONF_BULB_COUNT: int(user_input[CONF_BULB_COUNT])})
        current = self.config_entry.options.get(
            CONF_BULB_COUNT,
            self.config_entry.data.get(CONF_BULB_COUNT, DEFAULT_BULB_COUNT),
        )
        return self.async_show_form(step_id="init", data_schema=_schema(current))
