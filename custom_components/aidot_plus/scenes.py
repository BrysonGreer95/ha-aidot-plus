"""One scene menu per light, shared by the Eave Lights app and any panel that asks.

The menu is the light's saved looks plus the looks of any Home Assistant script
that lists the light in its ``lights`` field and has a ``look`` select. That is
the shape of a "Light scenes" script, which can mix built-in effects, plain
colors and saved looks for several lights. A script look labelled
"Christmas: Classic" goes under Christmas as Classic; one with no colon goes
under Scenes. A saved look whose name a script look already covers ("Christmas
classic") is left out so the menu has no repeats.

No Home Assistant imports here, so the menu logic is easy to test.
"""

from __future__ import annotations

from typing import Any

LOOKS_GROUP = "Looks"
SCENES_GROUP = "Scenes"
LOOK_PREFIX = "look/"


def look_id(name: str) -> str:
    """Menu id of a saved look."""
    return f"{LOOK_PREFIX}{name}"


def script_id(script: str, value: str) -> str:
    """Menu id of a script's look: ``script.light_scenes/christmas``."""
    return f"{script}/{value}"


def split_id(item_id: str) -> tuple[str, str]:
    """(script entity id, look value) from a script item's id."""
    script, _, value = item_id.partition("/")
    return script, value


def _group_label(label: str) -> tuple[str, str]:
    group, sep, name = label.partition(":")
    if sep and group.strip() and name.strip():
        name = name.strip()
        return group.strip(), name[0].upper() + name[1:]
    return SCENES_GROUP, label.strip()


def _key(text: str) -> str:
    return " ".join(text.lower().replace("'", "").replace("’", "").split())


def _options(field: Any) -> list[tuple[str, str]]:
    select = ((field or {}).get("selector") or {}).get("select") or {}
    out: list[tuple[str, str]] = []
    for option in select.get("options") or []:
        if isinstance(option, str):
            value, label = option, option
        elif isinstance(option, dict):
            value, label = option.get("value"), option.get("label") or option.get("value")
        else:
            continue
        usable = isinstance(value, str) and value and isinstance(label, str) and label.strip()
        if usable and all(v != value for v, _ in out):
            out.append((value, label))
    return out


def _lights(field: Any) -> list[str]:
    entity = ((field or {}).get("selector") or {}).get("entity") or {}
    return [e for e in entity.get("include_entities") or [] if isinstance(e, str)]


def script_looks(descriptions: dict[str, Any], entity_id: str) -> list[dict[str, str]]:
    """Looks that scripts listing ``entity_id`` offer, from ``script`` service descriptions."""
    items: list[dict[str, str]] = []
    for service, desc in sorted((descriptions or {}).items()):
        fields = (desc or {}).get("fields") or {}
        if entity_id not in _lights(fields.get("lights")):
            continue
        for value, label in _options(fields.get("look")):
            group, name = _group_label(label)
            item_id = script_id(f"script.{service}", value)
            items.append({"id": item_id, "label": name, "group": group})
    return items


def build_menu(
    script_items: list[dict[str, str]], looks: list[dict[str, Any]]
) -> list[dict[str, str]]:
    """Script looks in their groups, then saved looks the scripts don't already cover."""
    covered = {_key(i["label"]) for i in script_items}
    covered |= {_key(f"{i['group']} {i['label']}") for i in script_items}
    saved = [
        {"id": look_id(look["name"]), "label": look["name"], "group": LOOKS_GROUP}
        for look in looks
        if _key(look["name"]) not in covered
    ]
    return [*script_items, *saved]


def menu_has(menu: list[dict[str, str]], item_id: str) -> bool:
    """Whether ``item_id`` is one of the menu's items."""
    return any(item["id"] == item_id for item in menu)
