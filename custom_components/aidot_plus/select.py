"""A Look selector per AiDot light: pick a saved look to put it on the lights.

Lets automations, scripts, dashboards and voice assistants use looks without
knowing anything about patterns. It also carries what the lights show right now
(``live_pixels``, one 10-digit color per installed light, or none when something
outside AiDot Plus set them), so the Eave Lights app can draw the real bulbs.
Those attributes change often, so the recorder leaves them out.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import AIDOT_DOMAIN, DOMAIN


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """One selector for each AiDot light known now."""
    plus = hass.data[DOMAIN]
    async_add_entities(
        LookSelect(plus, light.entity_id, light.unique_id) for light in plus.lights()
    )


class LookSelect(SelectEntity):
    """Saved looks for one light; selecting one applies it."""

    _attr_has_entity_name = True
    _attr_translation_key = "look"
    _attr_icon = "mdi:palette"
    _unrecorded_attributes = frozenset({"live_pixels", "live_known", "live_brightness_pct"})

    def __init__(self, plus, light_entity_id: str, dev_id: str) -> None:
        """Attach to the same device as the light."""
        self._plus = plus
        self._light = light_entity_id
        self._dev_id = dev_id
        self._attr_unique_id = f"{dev_id}_look"
        self._attr_device_info = DeviceInfo(identifiers={(AIDOT_DOMAIN, dev_id)})

    async def async_added_to_hass(self) -> None:
        """Follow look changes."""
        self.async_on_remove(self._plus.store.listen(self._changed))
        self.async_on_remove(self._plus.listen_live(self._light, self._changed))

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    @property
    def options(self) -> list[str]:
        """Saved look names."""
        return [look["name"] for look in self._plus.store.looks(self._dev_id)]

    @property
    def current_option(self) -> str | None:
        """The look applied last, if it's still saved."""
        current = self._plus.store.current(self._dev_id)
        return current if current in self.options else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """What the lights show now, when AiDot Plus knows."""
        live = self._plus.live.get(self._light) or {}
        pixels = live.get("pixels")
        return {
            "live_known": pixels is not None,
            "live_pixels": pixels or [],
            "live_brightness_pct": live.get("brightness_pct"),
        }

    @property
    def available(self) -> bool:
        """Unavailable until there's a look to pick."""
        return bool(self.options)

    async def async_select_option(self, option: str) -> None:
        """Put the look on the lights."""
        await self.hass.services.async_call(
            DOMAIN,
            "apply_look",
            {"entity_id": self._light, "name": option},
            blocking=True,
            context=self._context,
        )
