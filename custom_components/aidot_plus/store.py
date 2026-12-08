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
OFF_PIXEL = "0000000000"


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
    """Sections cover the lights in wiring order. Hidden sections are bulbs tucked out of sight:
    still lights you can paint, but repeating patterns skip them. Cord sections are a run with
    no bulbs (an extension cord); their count is only how long to draw them."""
    if not sections:
        return [
            {
                "name": "Roofline",
                "count": lights,
                "direction": "right",
                "hidden": False,
                "cord": False,
            }
        ]
    if len(sections) > MAX_SECTIONS:
        raise StoreError(f"Up to {MAX_SECTIONS} sections.")
    out = []
    for section in sections:
        count = section.get("count")
        direction = section.get("direction", "right")
        hidden = section.get("hidden", False)
        cord = section.get("cord", False)
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            raise StoreError("Each section needs at least one light.")
        if direction not in DIRECTIONS:
            raise StoreError(f"Section direction must be one of {', '.join(DIRECTIONS)}.")
        if not isinstance(hidden, bool) or not isinstance(cord, bool):
            raise StoreError("Hidden and cord must be true or false.")
        if cord and hidden:
            raise StoreError("A cord has no bulbs to hide.")
        out.append(
            {
                "name": clean_name(section.get("name"), 30),
                "count": count,
                "direction": direction,
                "hidden": hidden,
                "cord": cord,
            }
        )
    bulbs = [s for s in out if not s["cord"]]
    if not bulbs or all(s["hidden"] for s in bulbs):
        raise StoreError("At least one section has to have visible bulbs.")
    total = sum(s["count"] for s in bulbs)
    if total != lights:
        raise StoreError(f"Sections add up to {total} lights, not {lights}.")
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
        return {
            "lights": default_lights,
            "sections": check_sections(default_lights, []),
            "closed": False,
        }

    def active(self, dev_id: str, bulb_count: int) -> list[bool]:
        """Per light on the controller: True if repeating patterns should use it (installed and
        not tucked out of sight)."""
        if not self.has_layout(dev_id):
            return [True] * bulb_count
        flags: list[bool] = []
        for section in self.layout(dev_id, bulb_count)["sections"]:
            if not section.get("cord"):
                flags += [not section["hidden"]] * section["count"]
        flags = flags[:bulb_count]
        return flags + [False] * (bulb_count - len(flags))

    def installed(self, dev_id: str, bulb_count: int) -> int:
        """How many lights are installed (the rest of the controller's strand gets off)."""
        if not self.has_layout(dev_id):
            return bulb_count
        return min(self.layout(dev_id, bulb_count)["lights"], bulb_count)

    def has_layout(self, dev_id: str) -> bool:
        """Whether the layout was ever saved."""
        return dev_id in self.data["devices"]

    @callback
    def set_layout(
        self, dev_id: str, lights: int, sections: list[dict[str, Any]], closed: bool = False
    ) -> None:
        """Save the installed light count and sections. ``closed`` means the run goes all the way
        round, so the app draws the last bulb next to the first."""
        self.data["devices"][dev_id] = {
            "lights": lights,
            "sections": check_sections(lights, sections),
            "closed": closed,
        }
        self._changed()

    @callback
    def insert_section(
        self, dev_id: str, default_lights: int, position: int, section: dict[str, Any]
    ) -> dict[str, Any]:
        """Add a section at ``position`` in wiring order (0 = first after the controller), for a
        strand added mid-chain or at the start. Saved looks hold one color per physical light,
        so each one gets the new bulbs, off, where they land; the rest keep their colors."""
        layout = self.layout(dev_id, default_lights)
        sections = list(layout["sections"])
        if not 0 <= position <= len(sections):
            raise StoreError(f"Position must be 0-{len(sections)}.")
        added = 0 if section.get("cord") else section.get("count", 0)
        at = sum(s["count"] for s in sections[:position] if not s["cord"])
        sections.insert(position, section)
        lights = layout["lights"] + added
        checked = check_sections(lights, sections)
        self.data["devices"][dev_id] = {
            "lights": lights,
            "sections": checked,
            "closed": layout.get("closed", False),
        }
        if added:
            for look in self.looks(dev_id):
                pixels = look["pixels"]
                if len(pixels) > at:
                    look["pixels"] = pixels[:at] + [OFF_PIXEL] * added + pixels[at:]
        self._changed()
        return self.data["devices"][dev_id]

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
