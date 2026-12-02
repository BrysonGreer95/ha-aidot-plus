"""Canvas encoding."""

import pytest

from custom_components.aidot_plus.pattern import (
    PatternError,
    build_canvas,
    parse_color,
)

RED = (255, 0, 0, 0, 0)
GREEN = (0, 255, 0, 0, 0)
WARM = (0, 0, 0, 0, 255)


def pixels(canvas: str) -> list[tuple[int, ...]]:
    raw = bytes.fromhex(canvas)
    return [tuple(raw[i : i + 5]) for i in range(3, len(raw), 5)]


def test_header_and_length_match_the_poc() -> None:
    canvas = build_canvas([RED], 72)
    raw = bytes.fromhex(canvas)
    assert raw[:3] == bytes((0x01, 72, 0x00))
    assert len(raw) == 3 + 72 * 5
    # Same string the proof of concept builds for "red" on 72 lights.
    assert canvas == "014800" + "ff00000000" * 72


def test_colors_tile_along_the_strand() -> None:
    assert pixels(build_canvas([RED, GREEN], 5)) == [RED, GREEN, RED, GREEN, RED]


def test_repeat_groups_lights() -> None:
    assert pixels(build_canvas([RED, GREEN], 6, repeat=2)) == [
        RED,
        RED,
        GREEN,
        GREEN,
        RED,
        RED,
    ]


def test_offset_moves_the_pattern_forward() -> None:
    base = pixels(build_canvas([RED, GREEN, WARM], 6))
    moved = pixels(build_canvas([RED, GREEN, WARM], 6, offset=1))
    assert moved[1:] == base[:-1]
    assert pixels(build_canvas([RED, GREEN, WARM], 6, offset=-2)) == pixels(
        build_canvas([RED, GREEN, WARM], 6, offset=1)
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("warm_white", WARM),
        ("Warm White", WARM),
        ("off", (0, 0, 0, 0, 0)),
        ("#FF8000", (255, 128, 0, 0, 0)),
        ("00ff00", GREEN),
        ([1, 2, 3], (1, 2, 3, 0, 0)),
        ([1, 2, 3, 4, 5], (1, 2, 3, 4, 5)),
    ],
)
def test_parse_color(value: object, expected: tuple[int, ...]) -> None:
    assert parse_color(value) == expected


def test_parse_color_uses_the_name_lookup() -> None:
    assert parse_color("teal", lambda name: (0, 128, 128)) == (0, 128, 128, 0, 0)


@pytest.mark.parametrize(
    "value", ["chartreuse-ish", [1, 2], [256, 0, 0], [1.5, 0, 0], [True, 0, 0], None]
)
def test_bad_colors_are_rejected(value: object) -> None:
    def lookup(name: str) -> tuple[int, int, int]:
        raise ValueError(name)

    with pytest.raises(PatternError):
        parse_color(value, lookup)


@pytest.mark.parametrize(
    ("colors", "count", "repeat"), [([], 72, 1), ([RED], 0, 1), ([RED], 256, 1), ([RED], 72, 0)]
)
def test_bad_patterns_are_rejected(colors: list, count: int, repeat: int) -> None:
    with pytest.raises(PatternError):
        build_canvas(colors, count, repeat=repeat)
