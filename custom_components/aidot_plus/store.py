"""Saved looks and the roofline layout, per controller, in .storage/aidot_plus.

Kept in Home Assistant so every screen (tablet, phones, automations) sees the same looks.
"""

from __future__ import annotations

from collections.abc import Callable
import re
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .const import DOMAIN

STORAGE_VERSION = 1
SAVE_DELAY = 1.0

# Which way the run goes, as seen from the street, in wiring order.
DIRECTIONS = ("right", "left", "up", "down", "up-right", "down-right", "up-left", "down-left")
MAX_SECTIONS = 20
MAX_LOOKS = 100
MAX_NAME = 40
PIXEL_RE = re.compile(r"^[0-9a-f]{10}$")


class StoreError(ValueError):
    """A layout or look that can't be saved."""


def clean_name(name: Any, limit: int = MAX_NAME) -> str:
    """Trimmed, non-empty, not too long."""
    if not isinstance(name, str) or not name.strip():
        raise StoreError("A name is required.")
    name = " ".join(name.split())
    if len(name) > limit:
        raise StoreError(f"Names can be up to {limit} characters.")
    return name


def check_sections(lights: int, sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sections cover the lights in wiring order with no gaps. Hidden sections (bulbs tucked out
    of sight) stay off and patterns skip them."""
    if not sections:
        return [{"name": "Roofline", "count": lights, "direction": "right", "hidden": False}]
    if len(sections) > MAX_SECTIONS:
        raise StoreError(f"Up to {MAX_SECTIONS} sections.")
    out = []
    for section in sections:
        count = section.get("count")
        direction = section.get("direction", "right")
        hidden = section.get("hidden", False)
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            raise StoreError("Each section needs at least one light.")
        if direction not in DIRECTIONS:
            raise StoreError(f"Section direction must be one of {', '.join(DIRECTIONS)}.")
        if not isinstance(hidden, bool):
            raise StoreError("Hidden must be true or false.")
        out.append(
            {
                "name": clean_name(section.get("name"), 30),
                "count": count,
                "direction": direction,
                "hidden": hidden,
            }
        )
    if all(s["hidden"] for s in out):
        raise StoreError("At least one section has to be visible.")
    if sum(s["count"] for s in out) != lights:
        raise StoreError(f"Sections add up to {sum(s['count'] for s in out)} lights, not {lights}.")
    return out


class LookStore:
    """Layouts, looks and the last applied look, keyed by AiDot device ID."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Nothing loaded yet."""
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, DOMAIN)
        self.data: dict[str, Any] = {"devices": {}, "looks": {}, "current": {}}
        self._listeners: list[Callable[[], None]] = []

    async def async_load(self) -> None:
        """Read .storage/aidot_plus."""
        if loaded := await self._store.async_load():
            self.data = {"devices": {}, "looks": {}, "current": {}, **loaded}

    @callback
    def listen(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call ``listener`` after every change."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def _changed(self) -> None:
        self._store.async_delay_save(lambda: self.data, SAVE_DELAY)
        for listener in list(self._listeners):
            listener()

    def layout(self, dev_id: str, default_lights: int) -> dict[str, Any]:
        """Installed lights and sections; one flat section when never set."""
        saved = self.data["devices"].get(dev_id)
        if saved:
            return saved
        return {"lights": default_lights, "sections": check_sections(default_lights, [])}

    def active(self, dev_id: str, bulb_count: int) -> list[bool]:
        """Per light on the controller: True if it's installed and not in a hidden section."""
        if not self.has_layout(dev_id):
            return [True] * bulb_count
        flags: list[bool] = []
        for section in self.layout(dev_id, bulb_count)["sections"]:
            flags += [not section["hidden"]] * section["count"]
        flags = flags[:bulb_count]
        return flags + [False] * (bulb_count - len(flags))

    def has_layout(self, dev_id: str) -> bool:
        """Whether the layout was ever saved."""
        return dev_id in self.data["devices"]

    @callback
    def set_layout(self, dev_id: str, lights: int, sections: list[dict[str, Any]]) -> None:
        """Save the installed light count and sections."""
        self.data["devices"][dev_id] = {
            "lights": lights,
            "sections": check_sections(lights, sections),
        }
        self._changed()

    def looks(self, dev_id: str) -> list[dict[str, Any]]:
        """Saved looks for a controller, in save order."""
        return self.data["looks"].get(dev_id, [])

    def look(self, dev_id: str, name: str) -> dict[str, Any] | None:
        """One look by name, ignoring case."""
        key = name.strip().lower()
        return next((look for look in self.looks(dev_id) if look["name"].lower() == key), None)

    @callback
    def save_look(
        self, dev_id: str, name: str, pixels: list[str], brightness_pct: int | None
    ) -> dict[str, Any]:
        """Add a look, or replace the one with the same name."""
        name = clean_name(name)
        if not pixels or not all(isinstance(p, str) and PIXEL_RE.match(p) for p in pixels):
            raise StoreError("A look needs a color for each light.")
        looks = self.data["looks"].setdefault(dev_id, [])
        look = {"name": name, "pixels": pixels, "brightness_pct": brightness_pct}
        for index, existing in enumerate(looks):
            if existing["name"].lower() == name.lower():
                looks[index] = look
                break
        else:
            if len(looks) >= MAX_LOOKS:
                raise StoreError(f"Up to {MAX_LOOKS} looks per controller.")
            looks.append(look)
        self._changed()
        return look

    @callback
    def delete_look(self, dev_id: str, name: str) -> None:
        """Remove a look; clears it as the current look."""
        look = self.look(dev_id, name)
        if look is None:
            raise StoreError(f"No look named {name}.")
        self.data["looks"][dev_id].remove(look)
        if (self.data["current"].get(dev_id) or "").lower() == look["name"].lower():
            self.data["current"].pop(dev_id, None)
        self._changed()

    def current(self, dev_id: str) -> str | None:
        """The look applied last, if it still exists."""
        return self.data["current"].get(dev_id)

    @callback
    def set_current(self, dev_id: str, name: str | None) -> None:
        """Remember which look is on (None after any other pattern)."""
        if self.data["current"].get(dev_id) == name:
            return
        if name is None:
            self.data["current"].pop(dev_id, None)
        else:
            self.data["current"][dev_id] = name
        self._changed()
