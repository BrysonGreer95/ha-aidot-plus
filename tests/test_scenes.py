"""The eave scene menu, run_scene, longer strands and the lights' live colors."""

from __future__ import annotations

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.service import async_set_service_schema
import pytest

from custom_components.aidot_plus.const import DOMAIN
from custom_components.aidot_plus.pattern import extend_pattern
from custom_components.aidot_plus.scenes import build_menu, script_looks

from .test_init import ENTITY, setup
from .test_looks import OFF, RED, SELECT, WARM, call, canvas_pixels

GREEN = "00ff000000"

LIGHT_SCENES = {
    "fields": {
        "look": {
            "selector": {
                "select": {
                    "options": [
                        {"value": "warm_white", "label": "Everyday: Warm white"},
                        {"value": "christmas", "label": "Christmas: Classic"},
                        {"value": "pumpkin", "label": "Holidays: Halloween"},
                        {"value": "eagles", "label": "Eagles"},
                        {"value": "christmas", "label": "Duplicate value"},
                    ]
                }
            }
        },
        "lights": {"selector": {"entity": {"include_entities": [ENTITY, "light.porch"]}}},
    }
}


def test_extend_pattern_carries_the_repeat_on() -> None:
    assert extend_pattern(["r", "r", "g", "g", "w", "r", "r"], 10) == list("rrggwrrggw")
    assert extend_pattern(["a", "b", "c"], 5) == ["a", "b", "c", "a", "b"]
    assert extend_pattern(["a", "b", "c", "d"], 2) == ["a", "b"]
    assert extend_pattern([], 3) == []


def test_menu_groups_script_looks_and_skips_repeats() -> None:
    items = script_looks({"light_scenes": LIGHT_SCENES, "other": {"fields": {}}}, ENTITY)
    assert items == [
        {"id": "script.light_scenes/warm_white", "label": "Warm white", "group": "Everyday"},
        {"id": "script.light_scenes/christmas", "label": "Classic", "group": "Christmas"},
        {"id": "script.light_scenes/pumpkin", "label": "Halloween", "group": "Holidays"},
        {"id": "script.light_scenes/eagles", "label": "Eagles", "group": "Scenes"},
    ]
    assert script_looks({"light_scenes": LIGHT_SCENES}, "light.other") == []

    menu = build_menu(items, [{"name": "Christmas classic"}, {"name": "Candy cane"}])
    assert [i["id"] for i in menu][-1] == "look/Candy cane"  # "Christmas classic" is covered
    assert len(menu) == 5


async def _light_scenes_script(hass: HomeAssistant) -> list[ServiceCall]:
    calls: list[ServiceCall] = []

    async def run(call: ServiceCall) -> None:
        calls.append(call)
        if call.data["look"] == "christmas":
            await hass.services.async_call(
                DOMAIN,
                "apply_look",
                {"entity_id": ENTITY, "name": "Christmas classic"},
                blocking=True,
                context=call.context,
            )

    hass.services.async_register("script", "light_scenes", run)
    async_set_service_schema(hass, "script", "light_scenes", LIGHT_SCENES)
    return calls


async def test_devices_list_the_menu_and_run_scene_runs_it(
    hass: HomeAssistant, hass_ws_client, hass_read_only_access_token
) -> None:
    _, device_client, _ = await setup(hass)
    calls = await _light_scenes_script(hass)
    await call(hass, "set_layout", lights=4)
    await call(hass, "save_look", name="Christmas classic", colors=["red", GREEN, "warm_white"])
    await call(hass, "save_look", name="Candy cane", colors=["red", "warm_white"])

    client = await hass_ws_client(hass, access_token=hass_read_only_access_token)
    await client.send_json({"id": 1, "type": "aidot_plus/devices"})
    device = (await client.receive_json())["result"][0]
    assert [i["id"] for i in device["scenes"]] == [
        "script.light_scenes/warm_white",
        "script.light_scenes/christmas",
        "script.light_scenes/pumpkin",
        "script.light_scenes/eagles",
        "look/Candy cane",
    ]
    assert device["look_entity"] == SELECT

    # A script's look: the script runs for this light only, and stays the current scene
    # even though the script applies a look along the way.
    await call(hass, "run_scene", scene="script.light_scenes/christmas")
    assert calls[-1].data == {"look": "christmas", "lights": [ENTITY]}
    # The 3-light look carries on over the 4th light instead of leaving it off.
    assert canvas_pixels(device_client.sent[-1]["colorSync"]) == [RED, GREEN, WARM, RED]

    await client.send_json({"id": 2, "type": "aidot_plus/devices"})
    device = (await client.receive_json())["result"][0]
    assert device["scene"] == "script.light_scenes/christmas"
    assert device["live"]["pixels"] == [RED, GREEN, WARM, RED]

    # A saved look from the menu.
    await call(hass, "run_scene", scene="look/Candy cane")
    assert canvas_pixels(device_client.sent[-1]["colorSync"]) == [RED, WARM, RED, WARM]

    # Painting something else ends the scene.
    await call(hass, "set_pattern", colors=[GREEN], exact=True)
    await client.send_json({"id": 3, "type": "aidot_plus/devices"})
    device = (await client.receive_json())["result"][0]
    assert device["scene"] is None

    with pytest.raises(ServiceValidationError, match="isn't in the scene menu"):
        await call(hass, "run_scene", scene="script.light_scenes/nope")
    with pytest.raises(ServiceValidationError, match="No look named"):
        await call(hass, "run_scene", scene="look/Nope")


async def test_look_selector_shows_the_live_colors(hass: HomeAssistant) -> None:
    await setup(hass)
    await call(hass, "set_layout", lights=3)
    await call(hass, "save_look", name="Red", colors=["red"])
    await call(hass, "set_pattern", colors=["red", "warm_white"], exact=True)

    attrs = hass.states.get(SELECT).attributes
    assert attrs["live_known"] is True
    assert attrs["live_pixels"] == [RED, WARM, OFF]  # installed lights only

    # Something outside AiDot Plus changes the light: the colors are no longer known.
    plus = hass.data[DOMAIN]
    plus._sent_at.clear()
    hass.states.async_set(ENTITY, "on", {"effect": "Christmas", "brightness": 255})
    await hass.async_block_till_done()
    plus._flush(ENTITY)
    attrs = hass.states.get(SELECT).attributes
    assert attrs["live_known"] is False

    hass.states.async_set(ENTITY, "off", {})
    await hass.async_block_till_done()
    plus._flush(ENTITY)
    attrs = hass.states.get(SELECT).attributes
    assert attrs["live_known"] is True
    assert attrs["live_pixels"] == []
