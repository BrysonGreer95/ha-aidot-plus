"""Light shows: patterns timed to a song's beat.

A show is a list of phrases, each a number of beats long, played over and over
for as long as the song runs. Every phrase is a function of the step (eighth
notes from the start of the phrase) and the number of visible bulbs, so a show
fits any roofline. No Home Assistant imports here, so frames are easy to test.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

Pixel = tuple[int, int, int, int, int]

RED: Pixel = (255, 0, 0, 0, 0)
GREEN: Pixel = (0, 192, 48, 0, 0)
WHITE: Pixel = (0, 0, 0, 255, 0)
GOLD: Pixel = (255, 176, 0, 0, 0)
OFF: Pixel = (0, 0, 0, 0, 0)

# Two steps per beat: changes land on beats and the "and" between them.
STEPS_PER_BEAT = 2
PHRASE_BEATS = 16  # four bars of 4/4
PHRASE_STEPS = PHRASE_BEATS * STEPS_PER_BEAT

Phrase = Callable[[int, int], list[Pixel]]


def _blocks(count: int, colors: list[Pixel], width: int, shift: int = 0) -> list[Pixel]:
    return [colors[((i + shift) // width) % len(colors)] for i in range(count)]


def jingle(step: int, count: int) -> list[Pixel]:
    """Red and green pairs that swap places on every beat."""
    beat = step // STEPS_PER_BEAT
    return _blocks(count, [RED, GREEN], 2, shift=2 * (beat % 2))


def sleigh(step: int, count: int) -> list[Pixel]:
    """A white sleigh of three bulbs crosses the roofline once per phrase."""
    out = _blocks(count, [RED, GREEN], 3)
    head = step * count // PHRASE_STEPS
    for i in range(head - 2, head + 1):
        if 0 <= i < count:
            out[i] = WHITE
    return out


def wipe(step: int, count: int) -> list[Pixel]:
    """Green sweeps in from the left over two bars, then red sweeps back from the right."""
    half = PHRASE_STEPS // 2
    if step < half:
        edge = (step + 1) * count // half
        return [GREEN if i < edge else RED for i in range(count)]
    edge = count - (step - half + 1) * count // half
    return [GREEN if i < edge else RED for i in range(count)]


def pulse(step: int, count: int) -> list[Pixel]:
    """The whole roofline flips red and green on the beat; the last beat flashes white."""
    beat = step // STEPS_PER_BEAT
    if beat == PHRASE_BEATS - 1:
        return [WHITE] * count
    return [RED if beat % 2 == 0 else GREEN] * count


def twinkle(step: int, count: int) -> list[Pixel]:
    """Red and green with white and gold twinkles that move on every step."""
    out = _blocks(count, [RED, GREEN], 2)
    for i in range(count):
        roll = (i * 7919 + step * 104729) % 97
        if roll < 14:
            out[i] = WHITE
        elif roll < 20:
            out[i] = GOLD
    return out


@dataclass(frozen=True)
class Show:
    """A song, its tempo, and the phrases that play along."""

    key: str
    title: str
    song: str  # what to ask the speaker for
    media_type: str
    bpm: float
    phrases: tuple[Phrase, ...]
    max_seconds: int

    def step_seconds(self, bpm: float | None = None) -> float:
        """How long one step lasts."""
        return 60.0 / (bpm or self.bpm) / STEPS_PER_BEAT

    def frame(self, step: int, count: int) -> list[Pixel]:
        """Colors for the visible bulbs at a step from the start of the song."""
        if count < 1:
            return []
        phrase = self.phrases[(step // PHRASE_STEPS) % len(self.phrases)]
        return phrase(step % PHRASE_STEPS, count)


SHOWS: dict[str, Show] = {
    "jingle_bells": Show(
        key="jingle_bells",
        title="Jingle Bells",
        # Michael Bublé and The Puppini Sisters: a studio recording at a steady 123 BPM.
        song="Jingle Bells by Michael Bublé and The Puppini Sisters",
        media_type="APPLE_MUSIC",
        bpm=123.0,
        phrases=(jingle, sleigh, jingle, wipe, twinkle, jingle, pulse, sleigh),
        max_seconds=210,
    ),
}
