"""Light shows: frames, timing, music and handing the light back."""

from __future__ import annotations

import asyncio
import dataclasses

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.aidot_plus import show as show_mod
from custom_components.aidot_plus import showrunner
from custom_components.aidot_plus.show import (
    GOLD,
    GREEN,
    PHRASE_STEPS,
    RED,
    SHOWS,
    STEPS_PER_BEAT,
    WHITE,
    Show,
    jingle,
    sleigh,
)

from .test_init import ENTITY, setup
from .test_looks import OFF, call, canvas_pixels
from .test_looks import RED as RED_HEX

JINGLE = SHOWS["jingle_bells"]


@pytest.mark.parametrize("count", [1, 5, 31, 64, 72])
def test_every_frame_fits_the_roofline(count: int) -> None:
    allowed = {RED, GREEN, WHITE, GOLD}
    for step in range(PHRASE_STEPS * len(JINGLE.phrases) + 3):
        frame = JINGLE.frame(step, count)
        assert len(frame) == count
        assert set(frame) <= allowed


def test_jingle_swaps_on_the_beat_not_between() -> None:
    first = jingle(0, 31)
    assert jingle(1, 31) == first  # the "and" of beat 1
    second = jingle(STEPS_PER_BEAT, 31)
    assert second != first
    assert second[:4] == [GREEN, GREEN, RED, RED]
    assert jingle(2 * STEPS_PER_BEAT, 31) == first


def test_sleigh_crosses_the_roofline_once_per_phrase() -> None:
    heads = [max(i for i, p in enumerate(sleigh(s, 31)) if p == WHITE) for s in range(PHRASE_STEPS)]
    assert heads[0] == 0
    assert heads == sorted(heads)
    assert heads[-1] >= 29


def test_jingle_bells_runs_at_123_bpm() -> None:
    assert JINGLE.step_seconds() == pytest.approx(60 / 123 / 2)
    assert JINGLE.step_seconds(bpm=120) == pytest.approx(0.25)


@pytest.fixture
def quick_show(monkeypatch: pytest.MonkeyPatch) -> Show:
    """Jingle Bells at a tempo a test can sit through."""
    quick = Show(
        key="jingle_bells",
        title="Jingle Bells",
        song="Jingle Bells",
        media_type="APPLE_MUSIC",
        bpm=6000.0,  # 5 ms a step
        phrases=JINGLE.phrases,
        max_seconds=1,
    )
    monkeypatch.setitem(show_mod.SHOWS, "jingle_bells", quick)
    monkeypatch.setattr(showrunner, "MUSIC_WAIT", 0.2)
    monkeypatch.setattr(showrunner, "MUSIC_GONE", 0.05)
    return quick


async def wait_until(predicate, seconds: float = 3.0) -> None:
    for _ in range(int(seconds / 0.01)):
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("timed out")


async def test_show_plays_then_puts_the_look_back(hass: HomeAssistant, quick_show: Show) -> None:
    _, device_client, _ = await setup(hass)
    plus = hass.data["aidot_plus"]
    await call(hass, "save_look", name="Red", colors=["red"] * 4)
    await call(hass, "apply_look", name="Red")
    sent_before = len(device_client.sent)

    await call(hass, "play_show", show="jingle_bells")
    assert plus.shows.playing(ENTITY) == "jingle_bells"
    await wait_until(lambda: plus.shows.playing(ENTITY) is None)
    await hass.async_block_till_done()

    show_frames = device_client.sent[sent_before:-1]
    assert len(show_frames) > 5
    assert len({f["colorSync"] for f in show_frames}) > 1
    assert canvas_pixels(device_client.sent[-1]["colorSync"]) == [RED_HEX] * 4
    assert plus.store.current(plus.entity_for(ENTITY).unique_id) == "Red"


async def test_show_skips_tucked_bulbs(hass: HomeAssistant, quick_show: Show) -> None:
    _, device_client, _ = await setup(hass)
    async_mock_service(hass, "light", "turn_on")
    await call(
        hass,
        "set_layout",
        lights=4,
        sections=[
            {"name": "Tucked start", "count": 1, "hidden": True},
            {"name": "Bottom eave", "count": 3},
        ],
    )
    await call(hass, "play_show", show="jingle_bells")
    await wait_until(lambda: len(device_client.sent) > 3)
    for frame in device_client.sent:
        assert canvas_pixels(frame["colorSync"])[0] == OFF
    await call(hass, "stop_show")


async def test_any_other_command_ends_the_show(hass: HomeAssistant, quick_show: Show) -> None:
    _, device_client, _ = await setup(hass)
    plus = hass.data["aidot_plus"]
    await call(hass, "play_show", show="jingle_bells")
    await wait_until(lambda: len(device_client.sent) > 2)

    await call(hass, "set_pattern", colors=["red"])
    assert plus.shows.playing(ENTITY) is None
    await asyncio.sleep(0.05)
    assert canvas_pixels(device_client.sent[-1]["colorSync"]) == [RED_HEX] * 4


async def test_show_starts_the_song_and_ends_with_it(
    hass: HomeAssistant, quick_show: Show, monkeypatch: pytest.MonkeyPatch
) -> None:
    long_show = dataclasses.replace(quick_show, max_seconds=30)
    monkeypatch.setitem(show_mod.SHOWS, "jingle_bells", long_show)
    _, device_client, _ = await setup(hass)
    plus = hass.data["aidot_plus"]
    play = async_mock_service(hass, "media_player", "play_media")
    hass.states.async_set("media_player.kitchen_echo_dot", "idle")

    await call(hass, "play_show", show="jingle_bells", media_player="media_player.kitchen_echo_dot")
    await wait_until(lambda: len(play) == 1)
    assert play[0].data["media_content_type"] == "APPLE_MUSIC"
    assert play[0].data["media_content_id"] == "Jingle Bells"
    assert len(device_client.sent) == 0  # the lights wait for the music

    hass.states.async_set("media_player.kitchen_echo_dot", "playing")
    await wait_until(lambda: len(device_client.sent) > 3)

    hass.states.async_set("media_player.kitchen_echo_dot", "idle")
    await wait_until(lambda: plus.shows.playing(ENTITY) is None)


async def test_stop_show_pauses_the_song(hass: HomeAssistant, quick_show: Show) -> None:
    await setup(hass)
    async_mock_service(hass, "media_player", "play_media")
    pause = async_mock_service(hass, "media_player", "media_pause")
    turn_on = async_mock_service(hass, "light", "turn_on")
    hass.states.async_set("media_player.kitchen_echo_dot", "playing")

    await call(hass, "play_show", show="jingle_bells", media_player="media_player.kitchen_echo_dot")
    await call(hass, "stop_show")
    assert len(pause) == 1
    # No look was on before, so the light goes back to warm white.
    assert turn_on[-1].data["color_temp_kelvin"] == 2700


async def test_devices_lists_shows(hass: HomeAssistant, hass_ws_client) -> None:
    await setup(hass)
    client = await hass_ws_client(hass)
    await client.send_json({"id": 1, "type": "aidot_plus/devices"})
    result = (await client.receive_json())["result"][0]
    assert result["shows"] == [{"key": "jingle_bells", "title": "Jingle Bells"}]
    assert result["show"] is None
