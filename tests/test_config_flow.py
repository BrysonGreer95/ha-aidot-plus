"""Config and options flow."""

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.aidot_plus.const import DOMAIN


async def test_needs_the_core_aidot_integration(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "aidot_missing"


async def test_creates_entry_and_changes_light_count(hass: HomeAssistant) -> None:
    MockConfigEntry(domain="aidot").add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"bulb_count": 72})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"bulb_count": 72}
    await hass.async_block_till_done()

    entry = hass.config_entries.async_entries(DOMAIN)[0]
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"bulb_count": 108}
    )
    await hass.async_block_till_done()
    assert entry.options == {"bulb_count": 108}
    assert hass.data[DOMAIN].bulb_count == 108


async def test_single_instance(hass: HomeAssistant) -> None:
    MockConfigEntry(domain="aidot").add_to_hass(hass)
    MockConfigEntry(domain=DOMAIN, data={"bulb_count": 72}).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT
