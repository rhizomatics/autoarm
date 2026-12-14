"""The switches for options and the reset button, as used from the Auto Arm dashboard"""

from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized

from custom_components.autoarm.config_flow import (
    CONF_CALENDAR_CONFIRM_CHANGES,
    CONF_NOTIFY_ENABLED,
    CONF_PERSON_ENTITIES,
    CONF_SENTENCE_ARM,
    CONF_SENTENCE_DISARM,
    CONF_USE_ALARM_SERVICE,
)
from custom_components.autoarm.const import CONF_ALARM_PANEL, DOMAIN, YAML_DATA_KEY
from tests.ha_testing import MockConfigEntry, MockUser

PANEL = "alarm_control_panel.testing"
SWITCHES = {
    "switch.autoarm_notify_enabled": CONF_NOTIFY_ENABLED,
    "switch.autoarm_calendar_confirm_changes": CONF_CALENDAR_CONFIRM_CHANGES,
    "switch.autoarm_sentence_arm": CONF_SENTENCE_ARM,
}


async def _setup_entry(hass: HomeAssistant) -> MockConfigEntry:
    hass.data[YAML_DATA_KEY] = {}
    hass.states.async_set(PANEL, "disarmed")
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_ALARM_PANEL: PANEL},
        options={CONF_PERSON_ENTITIES: [], CONF_USE_ALARM_SERVICE: False},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _switch(hass: HomeAssistant, entity_id: str, on: bool, context: Context | None = None) -> None:
    await hass.services.async_call(
        "switch", "turn_on" if on else "turn_off", {"entity_id": entity_id}, blocking=True, context=context
    )
    await hass.async_block_till_done()


@pytest.mark.parametrize(("entity_id", "option"), SWITCHES.items())
async def test_switch_changes_option(hass: HomeAssistant, mock_notify: Any, entity_id: str, option: str) -> None:
    entry = await _setup_entry(hass)
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "on"

    await _switch(hass, entity_id, on=False)

    assert entry.options[option] is False
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == "off"

    await _switch(hass, entity_id, on=True)
    assert entry.options[option] is True


async def test_no_switch_for_disarming_by_voice(hass: HomeAssistant, mock_notify: Any) -> None:
    await _setup_entry(hass)
    assert not [state for state in hass.states.async_all("switch") if CONF_SENTENCE_DISARM in state.entity_id]


async def test_switch_refused_for_non_admin(
    hass: HomeAssistant, mock_notify: Any, hass_read_only_user: MockUser
) -> None:
    """Only administrators can change the options, so only they can change them with a switch"""
    entry = await _setup_entry(hass)

    with pytest.raises(Unauthorized):
        await _switch(hass, "switch.autoarm_notify_enabled", on=False, context=Context(user_id=hass_read_only_user.id))

    assert CONF_NOTIFY_ENABLED not in entry.options


async def test_switch_allowed_for_admin(hass: HomeAssistant, mock_notify: Any, hass_admin_user: MockUser) -> None:
    entry = await _setup_entry(hass)

    await _switch(hass, "switch.autoarm_notify_enabled", on=False, context=Context(user_id=hass_admin_user.id))

    assert entry.options[CONF_NOTIFY_ENABLED] is False


async def test_reset_button_resets_state(hass: HomeAssistant, mock_notify: Any) -> None:
    entry = await _setup_entry(hass)
    armer = entry.runtime_data
    hass.states.async_set(PANEL, "armed_vacation")  # as if changed by hand
    await hass.async_block_till_done()
    expected = armer.determine_state()

    await hass.services.async_call("button", "press", {"entity_id": "button.autoarm_reset"}, blocking=True)
    await hass.async_block_till_done()

    state = hass.states.get(PANEL)
    assert state is not None
    assert state.state == expected
    assert armer.status["last_intervention"].value == "action"
