"""Saved looks, roofline layout, the Look selector and aidot_plus/devices."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
import pytest

from custom_components.aidot_plus.const import DOMAIN

from .test_init import ENTITY, setup

SELECT = "select.eave_lights_look"
RED = "ff00000000"
WARM = "00000000ff"
OFF = "0000000000"


def canvas_pixels(canvas: str) -> list[str]:
    return [canvas[i : i + 10] for i in range(6, len(canvas), 10)]


async def call(hass: HomeAssistant, service: str, **data) -> None:
    await hass.services.async_call(DOMAIN, service, {"entity_id": ENTITY, **data}, blocking=True)
    await hass.async_block_till_done()


async def test_layout_limits_patterns_to_installed_lights(hass: HomeAssistant) -> None:
    _, device_client, _ = await setup(hass)  # controller drives 4 lights in these tests
    await call(
        hass,
        "set_layout",
        lights=3,
        sections=[{"name": "Lower", "count": 2}, {"name": "Side", "count": 1, "direction": "up"}],
    )
    await call(hass, "set_pattern", colors=["red"])

    assert canvas_pixels(device_client.sent[-1]["colorSync"]) == [RED, RED, RED, OFF]


async def test_tucked_bulbs_cords_and_exact_patterns(hass: HomeAssistant) -> None:
    """Bryson's run: tucked bulbs at the start, the bottom eave, a bare extension cord up the
    corner, then the top eave back to the left. Every bulb stays paintable."""
    _, device_client, _ = await setup(hass)
    await call(
        hass,
        "set_layout",
        lights=4,
        sections=[
            {"name": "Tucked start", "count": 1, "direction": "right", "hidden": True},
            {"name": "Bottom eave", "count": 2, "direction": "right"},
            {"name": "Corner cord", "count": 3, "direction": "up", "cord": True},
            {"name": "Top eave", "count": 1, "direction": "left"},
        ],
    )
    # A repeating pattern starts at the first visible bulb and leaves tucked ones off.
    await call(hass, "set_pattern", colors=["red", "warm_white"])
    assert canvas_pixels(device_client.sent[-1]["colorSync"]) == [OFF, RED, WARM, RED]

    # Exact: one color per bulb, tucked bulb included, nothing shifts.
    await call(hass, "set_pattern", colors=["warm_white", "red", "red", "warm_white"], exact=True)
    assert canvas_pixels(device_client.sent[-1]["colorSync"]) == [WARM, RED, RED, WARM]

    # Looks keep the tucked bulb's color too.
    await call(hass, "save_look", name="Mixed", colors=["red", "warm_white", "red", "red"])
    await call(hass, "apply_look", name="Mixed")
    assert canvas_pixels(device_client.sent[-1]["colorSync"]) == [RED, WARM, RED, RED]


@pytest.mark.parametrize(
    ("lights", "sections", "match"),
    [
        (3, [{"name": "A", "count": 2}], "add up to 2"),
        (9, [], "drives 4 lights"),
        (3, [{"name": " ", "count": 3}], "name is required"),
        (2, [{"name": "A", "count": 2, "hidden": True}], "visible"),
        (
            2,
            [{"name": "A", "count": 2}, {"name": "C", "count": 2, "cord": True, "hidden": True}],
            "no bulbs",
        ),
    ],
)
async def test_bad_layouts_are_refused(hass: HomeAssistant, lights, sections, match) -> None:
    await setup(hass)
    with pytest.raises(ServiceValidationError, match=match):
        await call(hass, "set_layout", lights=lights, sections=sections)


async def test_save_apply_and_select_a_look(
    hass: HomeAssistant, hass_ws_client, hass_read_only_access_token
) -> None:
    _, device_client, _ = await setup(hass)
    assert hass.states.get(SELECT).state == "unavailable"

    await call(
        hass, "save_look", name="Candy cane", colors=["red", "warm_white", "red"], brightness_pct=60
    )
    select = hass.states.get(SELECT)
    assert select.attributes["options"] == ["Candy cane"]
    assert select.state == "unknown"

    await call(hass, "apply_look", name="candy CANE")
    sent = device_client.sent[-1]
    # Saved for 3 lights, so its red/warm repeat carries on over the 4th.
    assert canvas_pixels(sent["colorSync"]) == [RED, WARM, RED, WARM]
    assert sent["Dimming"] == 60
    assert hass.states.get(SELECT).state == "Candy cane"

    # Any other pattern means the look is no longer on.
    await call(hass, "set_pattern", colors=["blue"])
    assert hass.states.get(SELECT).state == "unknown"

    await hass.services.async_call(
        "select", "select_option", {"entity_id": SELECT, "option": "Candy cane"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(SELECT).state == "Candy cane"

    client = await hass_ws_client(hass, access_token=hass_read_only_access_token)
    await client.send_json({"id": 1, "type": "aidot_plus/devices"})
    msg = await client.receive_json()
    assert msg["success"]
    device = msg["result"][0]
    assert device["entity_id"] == ENTITY
    assert device["bulb_count"] == 4
    assert device["current_look"] == "Candy cane"
    assert device["looks"] == [
        {"name": "Candy cane", "pixels": [RED, WARM, RED], "brightness_pct": 60}
    ]
    assert device["layout"] == {
        "lights": 4,
        "sections": [
            {"name": "Roofline", "count": 4, "direction": "right", "hidden": False, "cord": False}
        ],
        "closed": False,
    }
    assert device["layout_saved"] is False


async def test_saving_the_same_name_replaces_and_delete_clears(hass: HomeAssistant) -> None:
    await setup(hass)
    await call(hass, "save_look", name="Eagles", colors=["green"])
    await call(hass, "save_look", name="eagles", colors=["white"])
    plus = hass.data[DOMAIN]
    assert [look["name"] for look in plus.store.looks("911a45ce")] == ["eagles"]

    await call(hass, "apply_look", name="Eagles")
    await call(hass, "delete_look", name="EAGLES")
    assert plus.store.looks("911a45ce") == []
    assert plus.store.current("911a45ce") is None
    assert hass.states.get(SELECT).state == "unavailable"

    with pytest.raises(ServiceValidationError, match="No look named"):
        await call(hass, "apply_look", name="Eagles")


async def test_looks_take_10_digit_colors_and_reject_bad_ones(hass: HomeAssistant) -> None:
    await setup(hass)
    await call(hass, "save_look", name="Whites", colors=["0000004080", "#00000000ff"])
    assert hass.data[DOMAIN].store.look("911a45ce", "Whites")["pixels"] == ["0000004080", WARM]
    with pytest.raises(ServiceValidationError):
        await call(hass, "save_look", name="Bad", colors=["not-a-color"])
    with pytest.raises(ServiceValidationError):
        await call(hass, "save_look", name="x" * 41, colors=["red"])


async def test_looks_survive_a_restart(hass: HomeAssistant, hass_storage) -> None:
    await setup(hass)
    await call(hass, "save_look", name="Keep", colors=["red"])
    await hass.data[DOMAIN].store._store.async_save(hass.data[DOMAIN].store.data)
    assert hass_storage[DOMAIN]["data"]["looks"]["911a45ce"][0]["name"] == "Keep"


async def test_add_a_strand_at_the_start_keeps_looks_on_their_bulbs(hass: HomeAssistant) -> None:
    """A new strand plugged in ahead of the old first one: every old bulb moves down the chain,
    so saved looks get the new bulbs (off) in front and keep their colors on the old ones."""
    _, device_client, _ = await setup(hass)  # controller drives 4 lights in these tests
    await call(
        hass,
        "set_layout",
        lights=2,
        sections=[
            {"name": "Tucked start", "count": 1, "hidden": True},
            {"name": "Bottom eave", "count": 1},
        ],
    )
    await call(hass, "save_look", name="Candy cane", colors=["warm_white", "red"])

    await call(hass, "add_section", name="Left corner", count=2, direction="down")

    plus = hass.data[DOMAIN]
    layout = plus.store.layout("911a45ce", 4)
    assert layout["lights"] == 4
    assert [s["name"] for s in layout["sections"]] == ["Left corner", "Tucked start", "Bottom eave"]
    assert layout["sections"][0]["direction"] == "down"
    assert plus.store.look("911a45ce", "Candy cane")["pixels"] == [OFF, OFF, WARM, RED]

    await call(hass, "apply_look", name="Candy cane")
    assert canvas_pixels(device_client.sent[-1]["colorSync"]) == [OFF, OFF, WARM, RED]
    await call(hass, "set_pattern", colors=["red"])  # repeats skip the tucked bulb
    assert canvas_pixels(device_client.sent[-1]["colorSync"]) == [RED, RED, OFF, RED]


async def test_add_a_section_mid_chain_and_a_cord(hass: HomeAssistant) -> None:
    await setup(hass)
    await call(
        hass,
        "set_layout",
        lights=2,
        sections=[{"name": "A", "count": 1}, {"name": "B", "count": 1}],
    )
    await call(hass, "save_look", name="Two", colors=["red", "warm_white"])
    await call(hass, "add_section", name="Mid", count=1, position=1)
    await call(hass, "add_section", name="Cord", count=5, position=3, cord=True)

    plus = hass.data[DOMAIN]
    layout = plus.store.layout("911a45ce", 4)
    assert layout["lights"] == 3  # the cord adds no bulbs
    assert [s["name"] for s in layout["sections"]] == ["A", "Mid", "B", "Cord"]
    assert plus.store.look("911a45ce", "Two")["pixels"] == [RED, OFF, WARM]


@pytest.mark.parametrize(
    ("data", "match"),
    [
        ({"name": "Too many", "count": 3}, "controller drives 4"),
        ({"name": "Far", "count": 1, "position": 5}, "Position must be 0-2"),
    ],
)
async def test_bad_sections_are_refused_and_change_nothing(
    hass: HomeAssistant, data, match
) -> None:
    await setup(hass)
    await call(
        hass,
        "set_layout",
        lights=2,
        sections=[{"name": "A", "count": 1}, {"name": "B", "count": 1}],
    )
    await call(hass, "save_look", name="Two", colors=["red", "warm_white"])
    with pytest.raises(ServiceValidationError, match=match):
        await call(hass, "add_section", **data)

    plus = hass.data[DOMAIN]
    assert plus.store.layout("911a45ce", 4)["lights"] == 2
    assert plus.store.look("911a45ce", "Two")["pixels"] == [RED, WARM]


async def test_ends_meet_is_saved_and_kept_when_a_section_is_added(hass: HomeAssistant) -> None:
    """A run that goes all the way round the house: the app draws the last bulb next to the
    first. The flag is saved with the layout, kept by add_section and off unless asked for."""
    await setup(hass)
    plus = hass.data[DOMAIN]
    assert plus.store.layout("911a45ce", 4)["closed"] is False

    sections = [{"name": "A", "count": 1}, {"name": "B", "count": 1, "direction": "left"}]
    await call(hass, "set_layout", lights=2, sections=sections, closed=True)
    assert plus.store.layout("911a45ce", 4)["closed"] is True

    await call(hass, "add_section", name="Side", count=1, position=2, direction="down")
    assert plus.store.layout("911a45ce", 4)["closed"] is True

    await call(hass, "set_layout", lights=2, sections=sections)
    assert plus.store.layout("911a45ce", 4)["closed"] is False
