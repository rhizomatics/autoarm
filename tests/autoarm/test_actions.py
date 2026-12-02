"""Errors from Auto Arm's actions and setup, each shown to people in their own language"""

from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import SERVICE_RELOAD
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.setup import async_setup_component

from custom_components.autoarm.config_flow import CONF_USE_ALARM_SERVICE
from custom_components.autoarm.const import CONF_ALARM_PANEL, DOMAIN, YAML_DATA_KEY
from tests.ha_testing import MockConfigEntry

ENTRY_DATA: dict[str, Any] = {CONF_ALARM_PANEL: "alarm_panel.testing"}
ENTRY_OPTIONS: dict[str, Any] = {CONF_USE_ALARM_SERVICE: True}


async def _setup_entry(hass: HomeAssistant, version: int = 1) -> MockConfigEntry:
    hass.data[YAML_DATA_KEY] = {}
    entry = MockConfigEntry(domain=DOMAIN, title="Auto Arm", data=ENTRY_DATA, options=ENTRY_OPTIONS, version=version)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_reload_with_broken_yaml(hass: HomeAssistant, mock_notify: Any) -> None:
    await _setup_entry(hass)

    with (
        patch(
            "custom_components.autoarm.autoarming.async_integration_yaml_config",
            side_effect=HomeAssistantError("bad indentation"),
        ),
        pytest.raises(HomeAssistantError) as err,
    ):
        await hass.services.async_call(DOMAIN, SERVICE_RELOAD, {}, blocking=True)

    assert err.value.translation_key == "reload_failed"
    assert err.value.translation_placeholders == {"error": "bad indentation"}


async def test_reload_with_auto_arm_gone_from_yaml(hass: HomeAssistant, mock_notify: Any) -> None:
    entry = await _setup_entry(hass)
    hass.data[YAML_DATA_KEY] = {"transitions": {}}

    with patch("custom_components.autoarm.autoarming.async_integration_yaml_config", return_value={}):
        await hass.services.async_call(DOMAIN, SERVICE_RELOAD, {}, blocking=True)
        await hass.async_block_till_done()

    assert hass.data[YAML_DATA_KEY] == {}
    assert entry.state is ConfigEntryState.LOADED


async def test_enquire_configuration_before_set_up(hass: HomeAssistant, mock_notify: Any) -> None:
    assert await async_setup_component(hass, DOMAIN, {})

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "enquire_configuration", None, blocking=True, return_response=True)

    assert err.value.translation_key == "not_set_up"


async def test_enquire_configuration_that_cant_be_given(hass: HomeAssistant, mock_notify: Any) -> None:
    await _setup_entry(hass)

    with (
        patch("custom_components.autoarm.autoarming.json.dumps", side_effect=TypeError("not serializable")),
        pytest.raises(HomeAssistantError) as err,
    ):
        await hass.services.async_call(DOMAIN, "enquire_configuration", None, blocking=True, return_response=True)

    assert err.value.translation_key == "configuration_unavailable"


async def test_setup_failure_is_translated(hass: HomeAssistant, mock_notify: Any) -> None:
    with patch("custom_components.autoarm.autoarming._build_armer_from_entry", side_effect=ValueError("boom")):
        entry = await _setup_entry(hass)

    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.reason == "Auto Arm couldn't start, and will try again: boom"


async def test_entry_from_a_later_version_not_set_up(hass: HomeAssistant, mock_notify: Any) -> None:
    entry = await _setup_entry(hass, version=2)

    assert entry.state is ConfigEntryState.MIGRATION_ERROR
