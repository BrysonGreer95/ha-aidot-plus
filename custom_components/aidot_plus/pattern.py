"""Build the per-light canvas the Linkind permanent-light controller accepts.

The controller keeps every light's color in one attribute, ``colorSync``: a hex
string with a 3-byte header (01, light count, 00) followed by 5 bytes per light
(red, green, blue, cool white, warm white). Format from
https://github.com/mrzammit/linkind-poc (MIT), tested on controller model
LK.light.A002015.

No Home Assistant imports here, so the encoding is easy to test.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
import re
from typing import Any

Pixel = tuple[int, int, int, int, int]

MAX_BULBS = 255

# Names that need the white channels, which no RGB color name can express.
NAMED_PIXELS: dict[str, Pixel] = {
    "off": (0, 0, 0, 0, 0),
    "warm_white": (0, 0, 0, 0, 255),
    "cool_white": (0, 0, 0, 255, 0),
    "neutral_white": (0, 0, 0, 128, 128),
}

_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")
_HEX5 = re.compile(r"^#?([0-9a-fA-F]{10})$")


class PatternError(ValueError):
    """A color or pattern setting that can't be encoded."""


def parse_color(
    value: object,
    name_to_rgb: Callable[[str], tuple[int, int, int]] | None = None,
) -> Pixel:
    """Turn one color into (r, g, b, cool white, warm white).

    Accepts a name from NAMED_PIXELS, any name ``name_to_rgb`` knows,
    "#rrggbb", "rrggbbccww" (with white channels), [r, g, b], or
    [r, g, b, cool_white, warm_white].
    """
    if isinstance(value, str):
        text = value.strip()
        key = text.lower().replace(" ", "_").replace("-", "_")
        if key in NAMED_PIXELS:
            return NAMED_PIXELS[key]
        if match := _HEX5.match(text):
            raw = bytes.fromhex(match.group(1))
            return (raw[0], raw[1], raw[2], raw[3], raw[4])
        if match := _HEX.match(text):
            raw = bytes.fromhex(match.group(1))
            return (raw[0], raw[1], raw[2], 0, 0)
        if name_to_rgb is not None:
            try:
                r, g, b = name_to_rgb(text)
            except ValueError as err:
                raise PatternError(f"Unknown color: {value}") from err
            return (int(r), int(g), int(b), 0, 0)
        raise PatternError(f"Unknown color: {value}")

    if isinstance(value, Sequence) and len(value) in (3, 5):
        channels = []
        for channel in value:
            if isinstance(channel, bool) or not isinstance(channel, int):
                raise PatternError(f"Color channels must be whole numbers: {value}")
            if not 0 <= channel <= 255:
                raise PatternError(f"Color channels must be 0-255: {value}")
            channels.append(channel)
        if len(channels) == 3:
            channels += [0, 0]
        return (channels[0], channels[1], channels[2], channels[3], channels[4])

    raise PatternError(f"Unsupported color: {value!r}")


def to_hex(pixel: Pixel) -> str:
    """The 10-digit form looks are stored in."""
    return bytes(pixel).hex()


def extend_pattern(pixels: Sequence[Any], count: int) -> list[Any]:
    """A look stretched to ``count`` lights by carrying on its repeat.

    Looks saved before lights were added are shorter than the strand. The
    shortest repeat that matches the whole look keeps going (red, red, green,
    green, white carries on from where it stopped); a look with no repeat
    starts over from its first light. Longer looks are cut to ``count``.
    """
    n = len(pixels)
    if n == 0 or n >= count:
        return list(pixels[:count])
    period = next(
        p for p in range(1, n + 1) if all(pixels[i] == pixels[i % p] for i in range(p, n))
    )
    return [pixels[i % period] for i in range(count)]


def place(
    colors: Sequence[Pixel],
    bulb_count: int,
    repeat: int = 1,
    offset: int = 0,
    active: Sequence[bool] | None = None,
) -> list[Pixel]:
    """The color each physical light gets, as ``build_canvas`` sends it."""
    if not colors:
        raise PatternError("A pattern needs at least one color.")
    if not 1 <= bulb_count <= MAX_BULBS:
        raise PatternError(f"Light count must be 1-{MAX_BULBS}, got {bulb_count}.")
    if repeat < 1:
        raise PatternError("Repeat must be at least 1.")

    period = len(colors) * repeat
    pixels = []
    seen = 0
    for index in range(bulb_count):
        if active is not None and not (index < len(active) and active[index]):
            pixels.append(NAMED_PIXELS["off"])
            continue
        position = (seen - offset) % period
        pixels.append(colors[position // repeat])
        seen += 1
    return pixels


def build_canvas(
    colors: Sequence[Pixel],
    bulb_count: int,
    repeat: int = 1,
    offset: int = 0,
    active: Sequence[bool] | None = None,
) -> str:
    """Tile ``colors`` across the strand and return the colorSync hex string.

    ``repeat`` is how many lights in a row share each color. ``offset`` shifts
    the whole pattern that many lights along the strand, so stepping it makes
    a chase. ``active`` marks the lights a pattern may use (installed and not
    hidden); the others are sent off, and the pattern runs over the active ones
    only, so it starts at the first light anyone can see.
    """
    return canvas_hex(place(colors, bulb_count, repeat, offset, active))


def canvas_hex(pixels: Sequence[Pixel]) -> str:
    """The colorSync string for one color per physical light."""
    header = bytes((0x01, len(pixels), 0x00))
    body = b"".join(bytes(pixel) for pixel in pixels)
    return (header + body).hex()
