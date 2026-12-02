"""AiDot Plus: per-light patterns and a self-healing login for the core AiDot integration.

Uses the light connection the core AiDot integration already holds, so there is
one connection per controller. Patterns go over the local network.
"""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType
from homeassistant.util.color import color_name_to_rgb
import voluptuous as vol

from .auth import LoginKeeper
from .const import (
    AIDOT_DOMAIN,
    ATTR_BRIGHTNESS_PCT,
    ATTR_COLORS,
    ATTR_OFFSET,
    ATTR_REPEAT,
    CANVAS_EFFECT_MODE,
    CONF_BULB_COUNT,
    DEFAULT_BULB_COUNT,
    DOMAIN,
    NOISY_LOGGERS,
    SERVICE_RELOGIN,
    SERVICE_SET_PATTERN,
)
from .pattern import MAX_BULBS, PatternError, build_canvas, parse_color

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# Re-attach after the core integration reloads (it builds a new client).
ATTACH_INTERVAL = timedelta(minutes=1)

SET_PATTERN_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_ids,
        vol.Required(ATTR_COLORS): vol.All(cv.ensure_list, vol.Length(min=1)),
        vol.Optional(ATTR_REPEAT, default=1): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=MAX_BULBS)
        ),
        vol.Optional(ATTR_OFFSET, default=0): vol.Coerce(int),
        vol.Optional(ATTR_BRIGHTNESS_PCT): vol.All(vol.Coerce(int), vol.Range(min=1, max=100)),
        vol.Optional(CONF_BULB_COUNT): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_BULBS)),
    }
)


class AidotPlus:
    """Shared state: one LoginKeeper per core AiDot config entry."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Start empty."""
        self.hass = hass
        self.keepers: dict[str, LoginKeeper] = {}
        self.bulb_count = DEFAULT_BULB_COUNT

    @callback
    def attach_all(self) -> None:
        """Wrap the client of every loaded core AiDot entry."""
        for entry in self.hass.config_entries.async_entries(AIDOT_DOMAIN):
            self.attach(entry)

    @callback
    def attach(self, entry: ConfigEntry) -> LoginKeeper | None:
        """Wrap one core AiDot entry's client, if it's loaded."""
        if entry.state is not ConfigEntryState.LOADED:
            return None
        coordinator = getattr(entry, "runtime_data", None)
        if coordinator is None or not hasattr(coordinator, "client"):
            return None
        keeper = self.keepers.get(entry.entry_id)
        if keeper is None:
            keeper = self.keepers[entry.entry_id] = LoginKeeper(self.hass, entry)
        keeper.attach(coordinator)
        return keeper

    def device_for(self, entity_id: str) -> tuple[Any, Any]:
        """Return (device coordinator, device client) behind an AiDot light."""
        entry_reg = er.async_get(self.hass)
        entity = entry_reg.async_get(entity_id)
        if entity is None or entity.platform != AIDOT_DOMAIN:
            raise ServiceValidationError(f"{entity_id} isn't an AiDot light.")
        aidot_entry = self.hass.config_entries.async_get_entry(entity.config_entry_id or "")
        if aidot_entry is None or self.attach(aidot_entry) is None:
            raise HomeAssistantError(f"The AiDot integration behind {entity_id} isn't loaded.")
        device_coordinator = aidot_entry.runtime_data.device_coordinators.get(entity.unique_id)
        if device_coordinator is None:
            raise HomeAssistantError(f"AiDot doesn't list {entity_id} right now.")
        device_client = device_coordinator.device_client
        if not device_client.status.online:
            raise HomeAssistantError(f"{entity_id} isn't connected on the network.")
        return device_coordinator, device_client


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions."""
    plus = hass.data[DOMAIN] = AidotPlus(hass)

    async def set_pattern(call: ServiceCall) -> None:
        try:
            pixels = [parse_color(color, color_name_to_rgb) for color in call.data[ATTR_COLORS]]
        except PatternError as err:
            raise ServiceValidationError(str(err)) from err
        bulb_count = call.data.get(CONF_BULB_COUNT, plus.bulb_count)
        try:
            canvas = build_canvas(
                pixels,
                bulb_count,
                repeat=call.data[ATTR_REPEAT],
                offset=call.data[ATTR_OFFSET],
            )
        except PatternError as err:
            raise ServiceValidationError(str(err)) from err

        attrs: dict[str, Any] = {
            "OnOff": 1,
            "EffectMode": CANVAS_EFFECT_MODE,
            "colorSync": canvas,
        }
        brightness_pct = call.data.get(ATTR_BRIGHTNESS_PCT)
        if brightness_pct is not None:
            attrs["Dimming"] = brightness_pct

        for entity_id in call.data[ATTR_ENTITY_ID]:
            device_coordinator, device_client = plus.device_for(entity_id)
            await device_client.send_dev_attr(attrs)
            # The light's own state doesn't know about canvases: show it on, no effect.
            status = device_client.status
            status.on = True
            status.effect = ""
            if brightness_pct is not None:
                status.dimming = round(brightness_pct * 255 / 100)
            device_coordinator.async_set_updated_data(status)

    async def relogin(call: ServiceCall) -> None:
        plus.attach_all()
        if not plus.keepers:
            raise HomeAssistantError("No AiDot integration is loaded.")
        for keeper in plus.keepers.values():
            if keeper.coordinator is not None:
                await keeper.async_relogin(force=True)

    hass.services.async_register(
        DOMAIN, SERVICE_SET_PATTERN, set_pattern, schema=SET_PATTERN_SCHEMA
    )
    hass.services.async_register(DOMAIN, SERVICE_RELOGIN, relogin)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Start watching the core AiDot integration."""
    plus: AidotPlus = hass.data[DOMAIN]
    plus.bulb_count = entry.options.get(
        CONF_BULB_COUNT, entry.data.get(CONF_BULB_COUNT, DEFAULT_BULB_COUNT)
    )
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.ERROR)

    plus.attach_all()
    entry.async_on_unload(
        async_track_time_interval(hass, lambda _now: plus.attach_all(), ATTACH_INTERVAL)
    )
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Pick up a new light count."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Stop the re-attach timer. Wrapped clients keep working until AiDot reloads."""
    return True
