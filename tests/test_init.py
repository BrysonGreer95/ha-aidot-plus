"""Actions, login keeper and setup."""

from __future__ import annotations

import logging

from aidot.exceptions import AidotUserOrPassIncorrect
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.aidot_plus.auth import LoginKeeper
from custom_components.aidot_plus.const import DOMAIN

from .fakes import (
    FakeClient,
    FakeDeviceClient,
    FakeDeviceCoordinator,
    FakeManager,
    LibraryRetryClient,
)

DEV_ID = "911a45ce"
ENTITY = "light.eave_lights"


async def setup(
    hass: HomeAssistant, client: FakeClient | None = None, online: bool = True
) -> tuple[FakeManager, FakeDeviceClient, FakeDeviceCoordinator]:
    """A loaded core AiDot entry with one light, then AiDot Plus."""
    aidot = MockConfigEntry(domain="aidot", title="me@example.com US")
    aidot.add_to_hass(hass)
    device_client = FakeDeviceClient(online=online)
    device_coordinator = FakeDeviceCoordinator(device_client)
    manager = FakeManager(client or FakeClient(), {DEV_ID: device_coordinator})
    aidot.runtime_data = manager
    aidot.mock_state(hass, ConfigEntryState.LOADED)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=aidot.entry_id, identifiers={("aidot", DEV_ID)}, name="Eave Lights"
    )
    er.async_get(hass).async_get_or_create(
        "light",
        "aidot",
        DEV_ID,
        config_entry=aidot,
        device_id=device.id,
        suggested_object_id="eave_lights",
        has_entity_name=True,
    )

    plus = MockConfigEntry(domain=DOMAIN, data={"bulb_count": 4})
    plus.add_to_hass(hass)
    assert await hass.config_entries.async_setup(plus.entry_id)
    await hass.async_block_till_done()
    return manager, device_client, device_coordinator


async def test_set_pattern_sends_canvas_over_the_light_connection(hass: HomeAssistant) -> None:
    _, device_client, device_coordinator = await setup(hass)

    await hass.services.async_call(
        DOMAIN,
        "set_pattern",
        {"entity_id": ENTITY, "colors": ["red", [0, 0, 255]], "brightness_pct": 50},
        blocking=True,
    )

    assert device_client.sent == [
        {
            "OnOff": 1,
            "EffectMode": 65535,
            "colorSync": "010400" + "ff00000000" + "0000ff0000" + "ff00000000" + "0000ff0000",
            "Dimming": 50,
        }
    ]
    status = device_coordinator.pushed[-1]
    assert (status.on, status.effect, status.dimming) == (True, "", 128)


async def test_set_pattern_accepts_ha_color_names_and_overrides(hass: HomeAssistant) -> None:
    _, device_client, _ = await setup(hass)

    await hass.services.async_call(
        DOMAIN,
        "set_pattern",
        {"entity_id": ENTITY, "colors": "gold", "bulb_count": 2, "offset": 1},
        blocking=True,
    )

    assert device_client.sent[0]["colorSync"] == "010200" + "ffd7000000" * 2
    assert "Dimming" not in device_client.sent[0]


async def test_set_pattern_rejects_bad_input(hass: HomeAssistant) -> None:
    await setup(hass)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "set_pattern", {"entity_id": ENTITY, "colors": ["nope"]}, blocking=True
        )
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "set_pattern",
            {"entity_id": "light.kitchen", "colors": ["red"]},
            blocking=True,
        )


async def test_set_pattern_refuses_an_offline_light(hass: HomeAssistant) -> None:
    _, device_client, _ = await setup(hass, online=False)
    with pytest.raises(HomeAssistantError, match="isn't connected"):
        await hass.services.async_call(
            DOMAIN, "set_pattern", {"entity_id": ENTITY, "colors": ["red"]}, blocking=True
        )
    assert device_client.sent == []


async def test_expired_login_is_renewed_and_the_call_retried(hass: HomeAssistant) -> None:
    client = FakeClient(failures=1)
    manager, _, _ = await setup(hass, client)

    result = await client.async_session_post("/devices/execute/diffCommand", [{}], {"token": "old"})

    assert result == {"ok": "/devices/execute/diffCommand"}
    assert client.logins == 1
    assert manager.token_saves == 1
    # The retry drops the stale headers so the library builds them from the new token.
    assert client.calls[-1] == ("post", "/devices/execute/diffCommand", None)


async def test_library_retry_does_not_log_in_twice(hass: HomeAssistant) -> None:
    client = LibraryRetryClient(failures=2)
    await setup(hass, client)

    assert await client.async_session_get("/houses") == {"ok": "/houses"}
    assert client.logins == 1


async def test_other_errors_pass_through(hass: HomeAssistant) -> None:
    client = FakeClient(failures=1, error=TimeoutError())
    await setup(hass, client)
    with pytest.raises(TimeoutError):
        await client.async_session_get("/houses")
    assert client.logins == 0


async def test_logins_are_rate_limited(hass: HomeAssistant) -> None:
    client = FakeClient(failures=1)
    await setup(hass, client)

    await client.async_session_get("/houses")
    client.failures = 1
    # A second rejection inside the cooldown reuses the fresh login.
    assert await client.async_session_get("/houses") == {"ok": "/houses"}

    assert client.logins == 1


async def test_first_login_right_after_boot(hass: HomeAssistant, monkeypatch) -> None:
    """The uptime clock starts near zero on a fresh boot; the first re-login still runs."""
    monkeypatch.setattr("custom_components.aidot_plus.auth.time.monotonic", lambda: 5.0)
    client = FakeClient(failures=1)
    await setup(hass, client)

    assert await client.async_session_get("/houses") == {"ok": "/houses"}
    assert client.logins == 1


async def test_relogin_action_forces_a_login(hass: HomeAssistant) -> None:
    client = FakeClient()
    manager, _, _ = await setup(hass, client)

    await hass.services.async_call(DOMAIN, "relogin", {}, blocking=True)
    await hass.services.async_call(DOMAIN, "relogin", {}, blocking=True)

    assert client.logins == 2
    assert manager.token_saves == 2


async def test_wrong_password_starts_reauth(hass: HomeAssistant) -> None:
    client = FakeClient()

    async def bad_login() -> dict:
        raise AidotUserOrPassIncorrect()

    client.async_post_login = bad_login  # type: ignore[method-assign]
    await setup(hass, client)
    keeper: LoginKeeper = next(iter(hass.data[DOMAIN].keepers.values()))
    reauths: list[HomeAssistant] = []
    keeper.aidot_entry.async_start_reauth = reauths.append  # type: ignore[method-assign]

    with pytest.raises(HomeAssistantError, match="password is wrong"):
        await keeper.async_relogin(force=True)
    assert reauths == [hass]


async def test_reattaches_after_the_core_integration_reloads(hass: HomeAssistant) -> None:
    await setup(hass)
    aidot = hass.config_entries.async_entries("aidot")[0]
    new_client = FakeClient(failures=1)
    aidot.runtime_data = FakeManager(new_client, aidot.runtime_data.device_coordinators)

    hass.data[DOMAIN].attach_all()

    assert await new_client.async_session_get("/houses") == {"ok": "/houses"}
    assert new_client.logins == 1


async def test_setup_quiets_the_library_packet_logs(hass: HomeAssistant) -> None:
    await setup(hass)
    assert logging.getLogger("aidot.device_client").level == logging.ERROR
