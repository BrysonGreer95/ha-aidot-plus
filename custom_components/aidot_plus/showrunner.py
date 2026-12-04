"""Play a light show in the background while a speaker plays the song.

Frames are scheduled against the clock, not chained with sleeps, so a slow send
never pushes the rest of the show off the beat: the runner waits for each send
to finish (it can never outrun the controller) and skips any frame it's late for.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import contextlib
import logging
import math
from typing import Any

from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event

from .show import Show

_LOGGER = logging.getLogger(__name__)

# How long to wait for the speaker to start playing before the lights go anyway.
MUSIC_WAIT = 15.0
# A speaker that stops playing for this long ends the show (a short gap is buffering).
MUSIC_GONE = 4.0
# A send that takes longer than this is abandoned; the next frame tries again.
SEND_TIMEOUT = 2.0

Sender = Callable[[list[Any]], Awaitable[None]]


class ShowRun:
    """One show on one light."""

    def __init__(
        self,
        hass: HomeAssistant,
        entity_id: str,
        show: Show,
        count: int,
        send: Sender,
        *,
        media_player: str | None,
        offset: float,
        bpm: float | None,
        finish: Callable[[], Awaitable[None]],
    ) -> None:
        """Set up; nothing plays until ``run``."""
        self.hass = hass
        self.entity_id = entity_id
        self.show = show
        self.count = count
        self.send = send
        self.media_player = media_player
        self.offset = offset
        self.step_seconds = show.step_seconds(bpm)
        self.finish = finish
        self.task: asyncio.Task | None = None

    async def run(self) -> None:
        """Start the song, then play frames until it ends."""
        loop = asyncio.get_running_loop()
        stopped = asyncio.Event()
        playing = asyncio.Event()
        gone_since: float | None = None

        @callback
        def light_changed(event: Event[EventStateChangedData]) -> None:
            new = event.data["new_state"]
            if new is None or new.state == "off":
                stopped.set()

        @callback
        def music_changed(event: Event[EventStateChangedData]) -> None:
            nonlocal gone_since
            new = event.data["new_state"]
            if new is not None and new.state == "playing":
                playing.set()
                gone_since = None
            elif playing.is_set() and gone_since is None:
                gone_since = loop.time()

        unsubs = [async_track_state_change_event(self.hass, [self.entity_id], light_changed)]
        if self.media_player:
            unsubs.append(
                async_track_state_change_event(self.hass, [self.media_player], music_changed)
            )
        try:
            if self.media_player:
                await self._start_music()
                try:
                    await asyncio.wait_for(playing.wait(), MUSIC_WAIT)
                except TimeoutError:
                    _LOGGER.warning(
                        "%s didn't start playing %s; running the lights without it",
                        self.media_player,
                        self.show.title,
                    )
            start = loop.time() + self.offset
            last: list[Any] | None = None
            while not stopped.is_set():
                now = loop.time()
                if now - start > self.show.max_seconds:
                    break
                if gone_since is not None and now - gone_since > MUSIC_GONE:
                    break
                step = math.floor((now - start) / self.step_seconds)
                if step >= 0:
                    frame = self.show.frame(step, self.count)
                    if frame != last:
                        try:
                            await asyncio.wait_for(self.send(frame), SEND_TIMEOUT)
                            last = frame
                        except TimeoutError:
                            _LOGGER.debug("Frame %s timed out", step)
                next_at = start + (max(step, -1) + 1) * self.step_seconds
                await _sleep_or_stop(stopped, max(0.0, next_at - loop.time()))
        finally:
            for unsub in unsubs:
                unsub()
        if not stopped.is_set():
            await self.finish()

    async def _start_music(self) -> None:
        try:
            await self.hass.services.async_call(
                "media_player",
                "play_media",
                {
                    "entity_id": self.media_player,
                    "media_content_type": self.show.media_type,
                    "media_content_id": self.show.song,
                },
                blocking=False,
            )
        except Exception:  # a speaker problem mustn't stop the lights
            _LOGGER.exception("Couldn't start %s on %s", self.show.title, self.media_player)

    async def stop_music(self) -> None:
        """Stop the song, when someone stops the show on purpose."""
        if not self.media_player:
            return
        try:
            await self.hass.services.async_call(
                "media_player", "media_pause", {"entity_id": self.media_player}, blocking=False
            )
        except Exception:
            _LOGGER.exception("Couldn't pause %s", self.media_player)


async def _sleep_or_stop(stopped: asyncio.Event, seconds: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stopped.wait(), seconds)


class ShowRunner:
    """At most one show per light. Anything else sent to the light ends its show."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Nothing playing."""
        self.hass = hass
        self.runs: dict[str, ShowRun] = {}

    def playing(self, entity_id: str) -> str | None:
        """Key of the show on a light, if one is running."""
        run = self.runs.get(entity_id)
        return run.show.key if run and run.task and not run.task.done() else None

    def start(self, run: ShowRun) -> None:
        """Replace whatever show the light had."""
        self.stop(run.entity_id)
        self.runs[run.entity_id] = run
        run.task = self.hass.async_create_background_task(
            self._guard(run), f"aidot_plus show {run.show.key} on {run.entity_id}"
        )

    async def _guard(self, run: ShowRun) -> None:
        try:
            await run.run()
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOGGER.exception("Show %s on %s failed", run.show.key, run.entity_id)
        finally:
            if self.runs.get(run.entity_id) is run:
                self.runs.pop(run.entity_id)

    def stop(self, entity_id: str) -> ShowRun | None:
        """Cancel a light's show. Returns it, so the caller can also stop the music."""
        run = self.runs.pop(entity_id, None)
        if run and run.task and not run.task.done():
            run.task.cancel()
            return run
        return None

    def stop_all(self) -> None:
        """Cancel every show, on unload."""
        for entity_id in list(self.runs):
            self.stop(entity_id)
