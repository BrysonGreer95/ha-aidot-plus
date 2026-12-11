"""AiDot Plus: per-light patterns, saved looks and a self-healing AiDot login.

Uses the light connection the core AiDot integration already holds, so there is
one connection per controller. Patterns and looks go over the local network.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
import contextlib
from datetime import timedelta
import logging
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, STATE_ON, Platform
from homeassistant.core import Context, Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.service import async_get_all_descriptions
from homeassistant.helpers.typing import ConfigType
from homeassistant.util.color import color_name_to_rgb
import voluptuous as vol

from .auth import LoginKeeper
from .const import (
    AIDOT_DOMAIN,
    ATTR_BPM,
    ATTR_BRIGHTNESS_PCT,
    ATTR_CLOSED,
    ATTR_COLORS,
    ATTR_DELAY,
    ATTR_LIGHTS,
    ATTR_MEDIA_PLAYER,
    ATTR_NAME,
    ATTR_OFFSET,
    ATTR_POSITION,
    ATTR_REPEAT,
    ATTR_SECTIONS,
    ATTR_SHOW,
    CANVAS_EFFECT_MODE,
    CONF_BULB_COUNT,
    DEFAULT_BULB_COUNT,
    DOMAIN,
    NOISY_LOGGERS,
    SERVICE_ADD_SECTION,
    SERVICE_APPLY_LOOK,
    SERVICE_DELETE_LOOK,
    SERVICE_PLAY_SHOW,
    SERVICE_RELOGIN,
    SERVICE_RUN_SCENE,
    SERVICE_SAVE_LOOK,
    SERVICE_SET_LAYOUT,
    SERVICE_SET_PATTERN,
    SERVICE_STOP_SHOW,
    WS_DEVICES,
)
from .pattern import (
    MAX_BULBS,
    PatternError,
    canvas_hex,
    extend_pattern,
    parse_color,
    place,
    to_hex,
)
from .scenes import LOOK_PREFIX, build_menu, look_id, menu_has, script_looks, split_id
from .show import SHOWS
from .showrunner import ShowRun, ShowRunner
from .store import DIRECTIONS, LookStore, StoreError

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.SELECT]

# Re-attach after the core integration reloads (it builds a new client).
ATTACH_INTERVAL = timedelta(minutes=1)

BRIGHTNESS = vol.All(vol.Coerce(int), vol.Range(min=1, max=100))
COUNT = vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_BULBS))

SET_PATTERN_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_ids,
        vol.Required(ATTR_COLORS): vol.All(cv.ensure_list, vol.Length(min=1, max=MAX_BULBS)),
        vol.Optional(ATTR_REPEAT, default=1): COUNT,
        vol.Optional(ATTR_OFFSET, default=0): vol.Coerce(int),
        vol.Optional(ATTR_BRIGHTNESS_PCT): BRIGHTNESS,
        vol.Optional(CONF_BULB_COUNT): COUNT,
        vol.Optional("exact", default=False): cv.boolean,
    }
)
SAVE_LOOK_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_id,
        vol.Required(ATTR_NAME): cv.string,
        vol.Required(ATTR_COLORS): vol.All(cv.ensure_list, vol.Length(min=1, max=MAX_BULBS)),
        vol.Optional(ATTR_BRIGHTNESS_PCT): BRIGHTNESS,
    }
)
LOOK_SCHEMA = vol.Schema(
    {vol.Required(ATTR_ENTITY_ID): cv.entity_id, vol.Required(ATTR_NAME): cv.string}
)
SECTION_FIELDS = {
    vol.Required("name"): cv.string,
    vol.Required("count"): COUNT,
    vol.Optional("direction", default="right"): vol.In(DIRECTIONS),
    vol.Optional("hidden", default=False): cv.boolean,
    vol.Optional("cord", default=False): cv.boolean,
}
SET_LAYOUT_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_id,
        vol.Required(ATTR_LIGHTS): COUNT,
        vol.Optional(ATTR_SECTIONS, default=list): [vol.Schema(SECTION_FIELDS)],
        vol.Optional(ATTR_CLOSED, default=False): cv.boolean,
    }
)
ADD_SECTION_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_id,
        vol.Optional(ATTR_POSITION, default=0): vol.All(vol.Coerce(int), vol.Range(min=0)),
        **SECTION_FIELDS,
    }
)

PLAY_SHOW_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_id,
        vol.Required(ATTR_SHOW): vol.In(SHOWS),
        vol.Optional(ATTR_MEDIA_PLAYER): cv.entity_id,
        vol.Optional(ATTR_DELAY, default=0): vol.All(vol.Coerce(float), vol.Range(min=-5, max=10)),
        vol.Optional(ATTR_BPM): vol.All(vol.Coerce(float), vol.Range(min=40, max=240)),
    }
)
STOP_SHOW_SCHEMA = vol.Schema({vol.Required(ATTR_ENTITY_ID): cv.entity_id})
RUN_SCENE_SCHEMA = vol.Schema(
    {vol.Required(ATTR_ENTITY_ID): cv.entity_id, vol.Required("scene"): cv.string}
)

# A light's own state change this soon after we sent a canvas is our own echo.
OWN_ECHO_SECONDS = 3.0
# How often the Look selector may publish the lights' colors while they change.
LIVE_PUBLISH_SECONDS = 1.5
# Contexts of recent scene runs, so their own sends don't count as "something else".
SCENE_CONTEXTS = 20

Pixel = tuple[int, int, int, int, int]


class AidotPlus:
    """Shared state: login keepers per core AiDot entry, and the look store."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Start empty."""
        self.hass = hass
        self.keepers: dict[str, LoginKeeper] = {}
        self.bulb_count = DEFAULT_BULB_COUNT
        self.store = LookStore(hass)
        self.shows = ShowRunner(hass)
        self.loaded = False
        # What each light shows right now, as far as we know: one 10-digit color per
        # installed light, or None after something else changed it.
        self.live: dict[str, dict[str, Any]] = {}
        # Menu id of the scene picked last per light, until something else changes it.
        self.scene: dict[str, str] = {}
        self._sent_at: dict[str, float] = {}
        self._scene_contexts: OrderedDict[str, str] = OrderedDict()
        self._live_listeners: dict[str, list[Callable[[], None]]] = {}
        self._live_timers: dict[str, Callable[[], None]] = {}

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

    def lights(self) -> list[er.RegistryEntry]:
        """Every enabled AiDot light in the entity registry."""
        return [
            e
            for e in er.async_get(self.hass).entities.values()
            if e.platform == AIDOT_DOMAIN and e.domain == "light" and not e.disabled
        ]

    def entity_for(self, entity_id: str) -> er.RegistryEntry:
        """The registry entry of an AiDot light, or a validation error."""
        entity = er.async_get(self.hass).async_get(entity_id)
        if entity is None or entity.platform != AIDOT_DOMAIN or entity.domain != "light":
            raise ServiceValidationError(f"{entity_id} isn't an AiDot light.")
        return entity

    def device_for(self, entity_id: str) -> tuple[Any, Any]:
        """Return (device coordinator, device client) behind an AiDot light."""
        entity = self.entity_for(entity_id)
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

    async def async_send(
        self,
        entity_id: str,
        pixels: list[Pixel],
        *,
        repeat: int = 1,
        offset: int = 0,
        brightness_pct: int | None = None,
        bulb_count: int | None = None,
        look: str | None = None,
        exact: bool = False,
        from_show: bool = False,
    ) -> None:
        """Send a canvas to one light and update its state in Home Assistant.

        ``exact`` sends one color per physical light as given (every installed bulb,
        tucked ones included; missing colors and uninstalled lights are off). Otherwise
        the colors repeat over the visible bulbs and the rest are off. Anything that
        isn't the show itself ends the show playing on the light.
        """
        if not from_show:
            self.shows.stop(entity_id)
        device_coordinator, device_client = self.device_for(entity_id)
        dev_id = self.entity_for(entity_id).unique_id
        count = bulb_count or self.bulb_count
        installed = self.store.installed(dev_id, count)
        if exact:
            off = (0, 0, 0, 0, 0)
            pixels = [pixels[i] if i < len(pixels) and i < installed else off for i in range(count)]
        try:
            placed = place(
                pixels,
                count,
                repeat=repeat,
                offset=offset,
                active=None if exact else self.store.active(dev_id, count),
            )
        except PatternError as err:
            raise ServiceValidationError(str(err)) from err
        canvas = canvas_hex(placed)
        attrs: dict[str, Any] = {"OnOff": 1, "EffectMode": CANVAS_EFFECT_MODE, "colorSync": canvas}
        if brightness_pct is not None:
            attrs["Dimming"] = brightness_pct
        await device_client.send_dev_attr(attrs)
        # The light's own state doesn't know about canvases: show it on, no effect.
        status = device_client.status
        status.on = True
        status.effect = ""
        if brightness_pct is not None:
            status.dimming = round(brightness_pct * 255 / 100)
        self._sent_at[entity_id] = self.hass.loop.time()
        device_coordinator.async_set_updated_data(status)
        self.store.set_current(dev_id, look)
        self.set_live(
            entity_id,
            [to_hex(p) for p in placed[:installed]],
            brightness_pct if brightness_pct is not None else round(status.dimming * 100 / 255),
            show=from_show,
        )

    # -- What the lights show now -------------------------------------------------

    @callback
    def set_live(
        self, entity_id: str, pixels: list[str] | None, brightness_pct: int | None, show=False
    ) -> None:
        """Remember what a light shows and tell the Look selector (at most every 1.5 s)."""
        self.live[entity_id] = {
            "pixels": pixels,
            "brightness_pct": brightness_pct,
            "show": show,
        }
        if entity_id in self._live_timers:
            return  # published when the quiet period ends
        for listener in list(self._live_listeners.get(entity_id, [])):
            listener()
        self._live_timers[entity_id] = async_call_later(
            self.hass, LIVE_PUBLISH_SECONDS, lambda _now: self._flush(entity_id)
        )

    @callback
    def _flush(self, entity_id: str) -> None:
        """End the quiet period; publish once more in case it changed meanwhile."""
        self._live_timers.pop(entity_id, None)
        for listener in list(self._live_listeners.get(entity_id, [])):
            listener()

    @callback
    def listen_live(self, entity_id: str, listener: Callable[[], None]) -> Callable[[], None]:
        """Call ``listener`` when the light's known colors change."""
        self._live_listeners.setdefault(entity_id, []).append(listener)

        @callback
        def remove() -> None:
            self._live_listeners[entity_id].remove(listener)

        return remove

    @callback
    def light_changed(self, event: Event) -> None:
        """A light changed outside AiDot Plus: the colors we sent may no longer be on it."""
        entity_id = event.data["entity_id"]
        new = event.data.get("new_state")
        old = event.data.get("old_state")
        if new is None:
            return
        echo = self.hass.loop.time() - self._sent_at.get(entity_id, -1e9) < OWN_ECHO_SECONDS
        if echo and new.state == STATE_ON:
            return
        if not self.from_scene(event.context):
            self.scene.pop(entity_id, None)
        known = self.live.get(entity_id, {})
        if new.state != STATE_ON:
            self.set_live(entity_id, [], None)
            return
        brightness = new.attributes.get("brightness")
        pct = round(brightness * 100 / 255) if isinstance(brightness, (int, float)) else None
        same_look = (
            old is not None
            and old.state == STATE_ON
            and {k: v for k, v in old.attributes.items() if k != "brightness"}
            == {k: v for k, v in new.attributes.items() if k != "brightness"}
        )
        if same_look and known.get("pixels"):
            self.set_live(entity_id, known["pixels"], pct)
            return
        with contextlib.suppress(ServiceValidationError):
            self.store.set_current(self.entity_for(entity_id).unique_id, None)
        self.set_live(entity_id, None, pct)

    # -- Scenes ---------------------------------------------------------------------

    @callback
    def remember_scene_context(self, context: Context, entity_id: str) -> None:
        """Sends made under this context belong to the scene just picked."""
        self._scene_contexts[context.id] = entity_id
        while len(self._scene_contexts) > SCENE_CONTEXTS:
            self._scene_contexts.popitem(last=False)

    def from_scene(self, context: Context | None) -> bool:
        """Whether a change came from a scene run through ``run_scene``."""
        return context is not None and (
            context.id in self._scene_contexts or context.parent_id in self._scene_contexts
        )

    async def async_menus(self) -> dict[str, list[dict[str, str]]]:
        """The scene menu per light: script looks for it, then saved looks."""
        descriptions = await async_get_all_descriptions(self.hass)
        scripts = descriptions.get("script", {})
        return {
            entity.entity_id: build_menu(
                script_looks(scripts, entity.entity_id), self.store.looks(entity.unique_id)
            )
            for entity in self.lights()
        }

    def current_scene(self, entity_id: str, dev_id: str) -> str | None:
        """The menu item that's on now, if any."""
        if entity_id in self.scene:
            return self.scene[entity_id]
        look = self.store.current(dev_id)
        return look_id(look) if look else None

    def look_entity(self, dev_id: str) -> str | None:
        """Entity id of the light's Look selector."""
        return er.async_get(self.hass).async_get_entity_id("select", DOMAIN, f"{dev_id}_look")

    def devices(self, menus: dict[str, list[dict[str, str]]] | None = None) -> list[dict[str, Any]]:
        """Everything the Eave Lights app needs, per AiDot light."""
        out = []
        for entity in sorted(self.lights(), key=lambda e: e.entity_id):
            state = self.hass.states.get(entity.entity_id)
            dev_id = entity.unique_id
            out.append(
                {
                    "entity_id": entity.entity_id,
                    "name": (state and state.name) or entity.entity_id,
                    "online": state is not None and state.state != "unavailable",
                    "bulb_count": self.bulb_count,
                    "layout": self.store.layout(dev_id, self.bulb_count),
                    "layout_saved": self.store.has_layout(dev_id),
                    "looks": self.store.looks(dev_id),
                    "current_look": self.store.current(dev_id),
                    "shows": [{"key": s.key, "title": s.title} for s in SHOWS.values()],
                    "show": self.shows.playing(entity.entity_id),
                    "scenes": (menus or {}).get(entity.entity_id, []),
                    "scene": self.current_scene(entity.entity_id, dev_id),
                    "live": self.live.get(entity.entity_id),
                    "look_entity": self.look_entity(dev_id),
                }
            )
        return out


def _pixels(colors: list[Any]) -> list[Pixel]:
    try:
        return [parse_color(color, color_name_to_rgb) for color in colors]
    except PatternError as err:
        raise ServiceValidationError(str(err)) from err


@websocket_api.websocket_command({vol.Required("type"): WS_DEVICES})
@websocket_api.async_response
async def ws_devices(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """AiDot lights with their layout, looks and scene menu. Any signed-in user."""
    plus: AidotPlus = hass.data[DOMAIN]
    connection.send_result(msg["id"], plus.devices(await plus.async_menus()))


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions and the websocket command."""
    plus = hass.data[DOMAIN] = AidotPlus(hass)

    @callback
    def picked_something_else(call: ServiceCall, entity_id: str) -> None:
        """A pattern or look sent outside a scene run ends that scene."""
        if not plus.from_scene(call.context):
            plus.scene.pop(entity_id, None)

    async def set_pattern(call: ServiceCall) -> None:
        pixels = _pixels(call.data[ATTR_COLORS])
        for entity_id in call.data[ATTR_ENTITY_ID]:
            picked_something_else(call, entity_id)
            await plus.async_send(
                entity_id,
                pixels,
                repeat=call.data[ATTR_REPEAT],
                offset=call.data[ATTR_OFFSET],
                brightness_pct=call.data.get(ATTR_BRIGHTNESS_PCT),
                bulb_count=call.data.get(CONF_BULB_COUNT),
                exact=call.data["exact"],
            )

    async def save_look(call: ServiceCall) -> None:
        dev_id = plus.entity_for(call.data[ATTR_ENTITY_ID]).unique_id
        pixels = [to_hex(p) for p in _pixels(call.data[ATTR_COLORS])]
        try:
            plus.store.save_look(
                dev_id, call.data[ATTR_NAME], pixels, call.data.get(ATTR_BRIGHTNESS_PCT)
            )
        except StoreError as err:
            raise ServiceValidationError(str(err)) from err

    async def apply_look(call: ServiceCall) -> None:
        entity_id = call.data[ATTR_ENTITY_ID]
        dev_id = plus.entity_for(entity_id).unique_id
        look = plus.store.look(dev_id, call.data[ATTR_NAME])
        if look is None:
            raise ServiceValidationError(f"No look named {call.data[ATTR_NAME]}.")
        picked_something_else(call, entity_id)
        await send_look(entity_id, dev_id, look)

    async def send_look(
        entity_id: str, dev_id: str, look: dict[str, Any], from_show: bool = False
    ) -> None:
        """Looks hold one color per physical light, tucked bulbs included, sent exactly.
        A look saved before lights were added carries its repeat on over the new ones."""
        pixels = extend_pattern(
            _pixels(look["pixels"]), plus.store.installed(dev_id, plus.bulb_count)
        )
        await plus.async_send(
            entity_id,
            pixels,
            brightness_pct=look.get("brightness_pct"),
            look=look["name"],
            exact=True,
            from_show=from_show,
        )

    async def run_scene(call: ServiceCall) -> None:
        """Run one item of the light's scene menu: a saved look or a script's look."""
        entity_id = call.data[ATTR_ENTITY_ID]
        dev_id = plus.entity_for(entity_id).unique_id
        scene = call.data["scene"]
        menu = (await plus.async_menus()).get(entity_id, [])
        if scene.startswith(LOOK_PREFIX):
            look = plus.store.look(dev_id, scene[len(LOOK_PREFIX) :])
            if look is None:
                raise ServiceValidationError(f"No look named {scene[len(LOOK_PREFIX) :]}.")
            plus.remember_scene_context(call.context, entity_id)
            await send_look(entity_id, dev_id, look)
            plus.scene[entity_id] = look_id(look["name"])
            return
        if not menu_has(menu, scene):
            raise ServiceValidationError(f"{scene} isn't in the scene menu for {entity_id}.")
        script, value = split_id(scene)
        plus.remember_scene_context(call.context, entity_id)
        plus.scene[entity_id] = scene
        await hass.services.async_call(
            "script",
            script.removeprefix("script."),
            {"look": value, "lights": [entity_id]},
            blocking=True,
            context=call.context,
        )
        plus.scene[entity_id] = scene  # a step of the script may have cleared it

    async def delete_look(call: ServiceCall) -> None:
        dev_id = plus.entity_for(call.data[ATTR_ENTITY_ID]).unique_id
        try:
            plus.store.delete_look(dev_id, call.data[ATTR_NAME])
        except StoreError as err:
            raise ServiceValidationError(str(err)) from err

    async def set_layout(call: ServiceCall) -> None:
        dev_id = plus.entity_for(call.data[ATTR_ENTITY_ID]).unique_id
        lights = call.data[ATTR_LIGHTS]
        if lights > plus.bulb_count:
            raise ServiceValidationError(
                f"The controller drives {plus.bulb_count} lights. Raise the light count in "
                "AiDot Plus's options first."
            )
        try:
            plus.store.set_layout(
                dev_id, lights, call.data[ATTR_SECTIONS], closed=call.data[ATTR_CLOSED]
            )
        except StoreError as err:
            raise ServiceValidationError(str(err)) from err

    async def add_section(call: ServiceCall) -> None:
        dev_id = plus.entity_for(call.data[ATTR_ENTITY_ID]).unique_id
        section = {k: call.data[k] for k in ("name", "count", "direction", "hidden", "cord")}
        added = 0 if section["cord"] else section["count"]
        lights = plus.store.layout(dev_id, plus.bulb_count)["lights"] + added
        if lights > plus.bulb_count:
            raise ServiceValidationError(
                f"That makes {lights} lights; the controller drives {plus.bulb_count}. Raise "
                "the light count in AiDot Plus's options first."
            )
        try:
            plus.store.insert_section(dev_id, plus.bulb_count, call.data[ATTR_POSITION], section)
        except StoreError as err:
            raise ServiceValidationError(str(err)) from err

    async def restore(entity_id: str, previous: str | None) -> None:
        """After a show: the look that was on before it, or warm white."""
        dev_id = plus.entity_for(entity_id).unique_id
        look = plus.store.look(dev_id, previous) if previous else None
        if look is not None:
            await send_look(entity_id, dev_id, look, from_show=True)
            return
        await hass.services.async_call(
            "light",
            "turn_on",
            {ATTR_ENTITY_ID: entity_id, "color_temp_kelvin": 2700, "brightness_pct": 80},
            blocking=True,
        )

    async def play_show(call: ServiceCall) -> None:
        entity_id = call.data[ATTR_ENTITY_ID]
        dev_id = plus.entity_for(entity_id).unique_id
        plus.device_for(entity_id)  # fail now if the light is offline
        visible = sum(plus.store.active(dev_id, plus.bulb_count))
        previous = plus.store.current(dev_id)

        async def send(frame: list[Pixel]) -> None:
            await plus.async_send(entity_id, frame, from_show=True)

        plus.shows.start(
            ShowRun(
                hass,
                entity_id,
                SHOWS[call.data[ATTR_SHOW]],
                visible,
                send,
                media_player=call.data.get(ATTR_MEDIA_PLAYER),
                offset=call.data[ATTR_DELAY],
                bpm=call.data.get(ATTR_BPM),
                finish=lambda: restore(entity_id, previous),
            )
        )

    async def stop_show(call: ServiceCall) -> None:
        run = plus.shows.stop(call.data[ATTR_ENTITY_ID])
        if run is not None:
            await run.stop_music()
            await run.finish()

    async def relogin(call: ServiceCall) -> None:
        plus.attach_all()
        if not plus.keepers:
            raise HomeAssistantError("No AiDot integration is loaded.")
        for keeper in plus.keepers.values():
            if keeper.coordinator is not None:
                await keeper.async_relogin(force=True)

    register = hass.services.async_register
    register(DOMAIN, SERVICE_SET_PATTERN, set_pattern, schema=SET_PATTERN_SCHEMA)
    register(DOMAIN, SERVICE_SAVE_LOOK, save_look, schema=SAVE_LOOK_SCHEMA)
    register(DOMAIN, SERVICE_APPLY_LOOK, apply_look, schema=LOOK_SCHEMA)
    register(DOMAIN, SERVICE_DELETE_LOOK, delete_look, schema=LOOK_SCHEMA)
    register(DOMAIN, SERVICE_SET_LAYOUT, set_layout, schema=SET_LAYOUT_SCHEMA)
    register(DOMAIN, SERVICE_ADD_SECTION, add_section, schema=ADD_SECTION_SCHEMA)
    register(DOMAIN, SERVICE_PLAY_SHOW, play_show, schema=PLAY_SHOW_SCHEMA)
    register(DOMAIN, SERVICE_STOP_SHOW, stop_show, schema=STOP_SHOW_SCHEMA)
    register(DOMAIN, SERVICE_RUN_SCENE, run_scene, schema=RUN_SCENE_SCHEMA)
    register(DOMAIN, SERVICE_RELOGIN, relogin)
    websocket_api.async_register_command(hass, ws_devices)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Load looks, start watching the core AiDot integration, add Look selectors."""
    plus: AidotPlus = hass.data[DOMAIN]
    plus.bulb_count = entry.options.get(
        CONF_BULB_COUNT, entry.data.get(CONF_BULB_COUNT, DEFAULT_BULB_COUNT)
    )
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.ERROR)

    if not plus.loaded:
        await plus.store.async_load()  # once: a reload mustn't drop a pending save
        plus.loaded = True
    plus.attach_all()
    entry.async_on_unload(
        async_track_state_change_event(
            hass, [light.entity_id for light in plus.lights()], plus.light_changed
        )
    )
    entry.async_on_unload(
        async_track_time_interval(hass, lambda _now: plus.attach_all(), ATTACH_INTERVAL)
    )
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Pick up a new light count."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Remove the selectors and stop shows. Wrapped clients keep working until AiDot reloads."""
    hass.data[DOMAIN].shows.stop_all()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
