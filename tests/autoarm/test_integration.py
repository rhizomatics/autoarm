import asyncio
import datetime as dt
import json
from collections.abc import Generator
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.components.alarm_control_panel.const import (
    AlarmControlPanelEntityStateAttribute,
    AlarmControlPanelState,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_CONDITIONS, CONF_DELAY_TIME, CONF_ENTITY_ID
from homeassistant.core import Context, Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

from custom_components.autoarm.autoarming import AlarmArmer
from custom_components.autoarm.config_flow import (
    CONF_CALENDAR_ENTITIES,
    CONF_MOBILE_ACTION_USERS,
    CONF_NO_EVENT_MODE,
    CONF_OCCUPANCY_DEFAULT_DAY,
    CONF_OCCUPANCY_DEFAULT_NIGHT,
    CONF_PERSON_ENTITIES,
    CONF_UNOCCUPIED_DELAY,
    CONF_USE_ALARM_SERVICE,
)
from custom_components.autoarm.const import (
    ATTR_RESET,
    CONF_ALARM_PANEL,
    CONF_BUTTONS,
    CONF_DIURNAL,
    CONF_EARLIEST,
    CONF_NOTIFY,
    CONF_OCCUPANCY,
    CONF_SUNRISE,
    CONF_TRANSITIONS,
    DOMAIN,
    YAML_DATA_KEY,
)
from tests.ha_testing import MockConfigEntry, MockUser

YAML_CONFIG: dict[str, Any] = {
    CONF_DIURNAL: {CONF_SUNRISE: {CONF_EARLIEST: "06:30:00"}},
    CONF_BUTTONS: {
        ATTR_RESET: {CONF_ENTITY_ID: ["binary_sensor.button_left"]},
        AlarmControlPanelState.ARMED_AWAY: {
            CONF_DELAY_TIME: dt.timedelta(seconds=2),
            CONF_ENTITY_ID: ["binary_sensor.button_right"],
        },
        AlarmControlPanelState.DISARMED: {CONF_ENTITY_ID: ["binary_sensor.button_middle"]},
    },
    CONF_NOTIFY: {
        "common": {
            "service": "notify.send_message",
            "data": {"message": "alarm changed"},
        },
        "quiet": {"data": {"priority": "low"}},
        "normal": {"data": {"priority": "medium"}},
    },
}


@pytest.fixture(autouse=True)
def day_and_night_by_the_sun() -> Generator[None]:
    """These go by the sun alone, as the sunrise earliest time would make it night whenever they were run before it"""
    with patch.object(AlarmArmer, "is_night", AlarmArmer.is_sun_down):
        yield


ENTRY_DATA: dict[str, Any] = {CONF_ALARM_PANEL: "alarm_panel.testing"}
ENTRY_OPTIONS: dict[str, Any] = {
    # leaving home is acted on straight away
    CONF_UNOCCUPIED_DELAY: 0,
    CONF_CALENDAR_ENTITIES: [],
    CONF_PERSON_ENTITIES: ["person.house_owner", "person.tenant"],
    CONF_OCCUPANCY_DEFAULT_DAY: "armed_home",
    CONF_OCCUPANCY_DEFAULT_NIGHT: None,
    CONF_NO_EVENT_MODE: "auto",
    CONF_USE_ALARM_SERVICE: True,
}


async def _setup_entry(
    hass: HomeAssistant, yaml_config: dict[str, Any] | None = None, options: dict[str, Any] | None = None
) -> MockConfigEntry:
    """Set up a config entry with optional YAML config."""
    hass.data[YAML_DATA_KEY] = yaml_config or YAML_CONFIG
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Auto Arm",
        data=ENTRY_DATA,
        options=options or ENTRY_OPTIONS,
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_configure(hass: HomeAssistant, mock_notify: Any) -> None:
    await _setup_entry(hass)

    hass.states.async_set("alarm_panel.testing", "disarmed")
    await hass.async_block_till_done()


async def test_exposed_entities(hass: HomeAssistant, mock_notify: Any) -> None:
    await _setup_entry(hass)

    configuration = hass.states.get("binary_sensor.autoarm_initialized")
    assert configuration is not None
    assert configuration.state == "on"

    assert hass.states.get("sensor.autoarm_last_calendar_event") is not None


async def test_actions(hass: HomeAssistant, mock_notify: Any) -> None:
    await _setup_entry(hass)

    config: Any = await hass.services.async_call(
        "autoarm", "enquire_configuration", None, blocking=True, return_response=True
    )
    assert config is not None
    assert "error" not in config
    assert config["alarm_panel"] == "alarm_panel.testing"
    assert json.dumps(config)


async def test_reset_service(hass: HomeAssistant, mock_notify: Any) -> None:
    await _setup_entry(hass)

    response = await hass.services.async_call("autoarm", "reset_state", None, blocking=True, return_response=True)
    assert response is not None
    assert response["change"] == "armed_away"
    assert hass.states.get("sensor.autoarm_last_intervention").state == "action"  # type: ignore


async def test_reset_service_propagates_context(hass: HomeAssistant, mock_notify: Any) -> None:
    await _setup_entry(hass)
    changes: list[Event] = []
    hass.bus.async_listen(f"{DOMAIN}_change", callback(lambda event: changes.append(event)))
    hass.states.async_set("alarm_panel.testing", "pending")
    await hass.async_block_till_done()
    context = Context(user_id="user-1234")

    await hass.services.async_call("autoarm", "reset_state", None, blocking=True, return_response=True, context=context)
    await hass.async_block_till_done()

    assert changes[-1].data["new_state"] == "armed_away"
    assert changes[-1].context is context


async def test_reset_service_without_loaded_entry(hass: HomeAssistant, mock_notify: Any) -> None:
    entry = await _setup_entry(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call("autoarm", "reset_state", None, blocking=True, return_response=True)
    assert err.value.translation_key == "not_loaded"


async def test_broken_condition_raises_issue(
    hass: HomeAssistant,
    issue_registry: ir.IssueRegistry,
    mock_notify: Any,
) -> None:
    yaml_config = {
        CONF_TRANSITIONS: {
            "armed_home": {
                CONF_CONDITIONS: cv.CONDITIONS_SCHEMA("{{ autoarm.morning_coffee and not autoarm.occupied }}")
            }
        },
    }
    await _setup_entry(hass, yaml_config=yaml_config)

    assert ("autoarm", "transition_condition_armed_home") in issue_registry.issues
    issue = issue_registry.issues["autoarm", "transition_condition_armed_home"]
    assert issue.translation_key == "transition_condition"
    assert issue.translation_placeholders == {
        "state": "armed_home",
        "error": "UndefinedError: 'dict object' has no attribute 'morning_coffee'",
    }
    assert issue.severity == ir.IssueSeverity.ERROR


async def test_on_panel_change_ignores_autoarm_generated_event(
    hass: HomeAssistant, mock_notify: Any, panel_actions: list[ServiceCall]
) -> None:
    await _setup_entry(hass)

    # the button is handled inside a state change listener, so the panel's change is seen after the action returns
    hass.states.async_set("binary_sensor.button_middle", "on")
    await hass.async_block_till_done()
    assert panel_actions[-1].service == "alarm_disarm"
    assert hass.states.get("alarm_panel.testing").state == "disarmed"  # type: ignore
    assert hass.states.get("sensor.autoarm_last_intervention").state == "button"  # type: ignore

    hass.states.async_set("alarm_panel.testing", "armed_vacation")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.autoarm_last_intervention").state == "alarm_panel"  # type: ignore


async def test_direct_on_panel_change_ignores_autoarm_generated_event(hass: HomeAssistant, mock_notify: Any) -> None:
    await _setup_entry(hass, options={**ENTRY_OPTIONS, CONF_USE_ALARM_SERVICE: False})

    hass.states.async_set("binary_sensor.button_middle", "on")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.autoarm_last_intervention").state == "button"  # type: ignore
    panel_entity = hass.states.get("alarm_panel.testing")
    assert panel_entity is not None
    assert panel_entity.attributes[AlarmControlPanelEntityStateAttribute.CHANGED_BY] == "autoarm.button"

    hass.states.async_set("alarm_panel.testing", "armed_vacation")
    await hass.async_block_till_done()
    assert hass.states.get("sensor.autoarm_last_intervention").state == "alarm_panel"  # type: ignore


async def test_arm_on_away(hass: HomeAssistant, mock_notify: Any) -> None:
    hass.states.async_set("person.house_owner", "not_home", {"friendly_name": "Jack"})
    hass.states.async_set("person.tenant", "home", {"friendly_name": "Jill"})
    hass.states.async_set("alarm_panel.testing", "disarmed")

    await _setup_entry(hass)

    hass.states.async_set("person.house_owner", "not_home")
    hass.states.async_set("person.tenant", "not_home")
    await hass.async_block_till_done()
    assert hass.states.get("alarm_panel.testing").state == "armed_away"  # type: ignore


async def test_disarm_on_button(hass: HomeAssistant, mock_notify: Any) -> None:
    hass.states.async_set("alarm_panel.testing", "armed_away")
    await _setup_entry(hass)

    hass.states.async_set("binary_sensor.button_middle", "on")
    await hass.async_block_till_done()
    assert hass.states.get("alarm_panel.testing").state == "disarmed"  # type: ignore


async def test_button_release_is_not_a_press(hass: HomeAssistant, mock_notify: Any) -> None:
    armer = (await _setup_entry(hass)).runtime_data
    hass.states.async_set("binary_sensor.button_middle", "on")
    await hass.async_block_till_done()
    presses = len(armer.interventions)

    hass.states.async_set("binary_sensor.button_middle", "off")
    await hass.async_block_till_done()

    assert len(armer.interventions) == presses


async def test_button_reconnecting_is_not_a_press(hass: HomeAssistant, mock_notify: Any) -> None:
    hass.states.async_set("alarm_panel.testing", "armed_away")
    hass.states.async_set("binary_sensor.button_middle", "unavailable")
    await _setup_entry(hass)

    hass.states.async_set("binary_sensor.button_middle", "on")
    await hass.async_block_till_done()

    assert hass.states.get("alarm_panel.testing").state == "armed_away"  # type: ignore


async def test_disarm_on_button_entity_press(hass: HomeAssistant, mock_notify: Any) -> None:
    hass.states.async_set("alarm_panel.testing", "armed_away")
    hass.states.async_set("button.disarm", "2026-09-26T20:00:00+00:00")
    await _setup_entry(
        hass, yaml_config={CONF_BUTTONS: {AlarmControlPanelState.DISARMED: {CONF_ENTITY_ID: ["button.disarm"]}}}
    )

    # a button entity's state is the time it was last pressed
    hass.states.async_set("button.disarm", "2026-09-26T21:37:55+00:00")
    await hass.async_block_till_done()

    assert hass.states.get("alarm_panel.testing").state == "disarmed"  # type: ignore


async def test_disarm_on_mobile_action(hass: HomeAssistant, mock_notify: Any) -> None:
    hass.states.async_set("alarm_panel.testing", "armed_away")
    await _setup_entry(hass)

    hass.bus.async_fire("mobile_app_notification_action", {"action": "ALARM_PANEL_DISARM"})
    await hass.async_block_till_done()
    assert hass.states.get("alarm_panel.testing").state == "disarmed"  # type: ignore


async def test_mobile_action_from_user_not_allowed_is_ignored(
    hass: HomeAssistant, mock_notify: Any, hass_admin_user: MockUser, hass_read_only_user: MockUser
) -> None:
    """A mobile action fired through any mobile app registration mustn't disarm without the code when users are limited"""
    hass.states.async_set("alarm_panel.testing", "armed_away")
    await _setup_entry(hass, options={**ENTRY_OPTIONS, CONF_MOBILE_ACTION_USERS: [hass_admin_user.id]})

    hass.bus.async_fire(
        "mobile_app_notification_action",
        {"action": "ALARM_PANEL_DISARM"},
        context=Context(user_id=hass_read_only_user.id),
    )
    # fired without any user, as from an automation
    hass.bus.async_fire("mobile_app_notification_action", {"action": "ALARM_PANEL_DISARM"})
    await hass.async_block_till_done()
    assert hass.states.get("alarm_panel.testing").state == "armed_away"  # type: ignore

    hass.bus.async_fire(
        "mobile_app_notification_action",
        {"action": "ALARM_PANEL_DISARM"},
        context=Context(user_id=hass_admin_user.id),
    )
    await hass.async_block_till_done()
    assert hass.states.get("alarm_panel.testing").state == "disarmed"  # type: ignore


async def test_delayed_arm_on_button(hass: HomeAssistant, mock_notify: Any) -> None:
    await _setup_entry(hass)
    hass.states.async_set("alarm_panel.testing", "disarmed")

    hass.states.async_set("binary_sensor.button_right", "on")
    assert hass.states.get("alarm_panel.testing").state == "disarmed"  # type: ignore
    await hass.async_block_till_done()
    await asyncio.sleep(3)
    assert hass.states.get("alarm_panel.testing").state == "armed_away"  # type: ignore


async def test_yaml_import_migration(hass: HomeAssistant, mock_notify: Any) -> None:
    """Test that YAML config with alarm_panel triggers import flow and creates ConfigEntry."""
    full_yaml_config = {
        DOMAIN: {
            CONF_ALARM_PANEL: {CONF_ENTITY_ID: "alarm_panel.testing"},
            CONF_OCCUPANCY: {CONF_ENTITY_ID: ["person.house_owner", "person.tenant"]},
            CONF_NOTIFY: {
                "common": {"service": "notify.send_message"},
            },
        }
    }
    assert await async_setup_component(hass, DOMAIN, full_yaml_config)
    await hass.async_block_till_done()

    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    assert entries[0].data[CONF_ALARM_PANEL] == "alarm_panel.testing"
    assert entries[0].options[CONF_PERSON_ENTITIES] == ["person.house_owner", "person.tenant"]


async def test_setup_entry_raises_not_ready_on_failure(
    hass: HomeAssistant,
    mock_notify: Any,
) -> None:
    """Test that async_setup_entry raises ConfigEntryNotReady when initialization fails."""
    from unittest.mock import patch

    hass.data[YAML_DATA_KEY] = YAML_CONFIG
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Auto Arm",
        data=ENTRY_DATA,
        options=ENTRY_OPTIONS,
    )
    entry.add_to_hass(hass)

    with patch(
        "custom_components.autoarm.autoarming._build_armer_from_entry",
        side_effect=Exception("boom"),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_entry_shuts_down_armer_on_initialize_failure(hass: HomeAssistant, mock_notify: Any) -> None:
    from unittest.mock import patch

    hass.data[YAML_DATA_KEY] = YAML_CONFIG
    entry = MockConfigEntry(domain=DOMAIN, title="Auto Arm", data=ENTRY_DATA, options=ENTRY_OPTIONS)
    entry.add_to_hass(hass)

    # fail after the panel, occupancy and button listeners are set up
    with patch(
        "custom_components.autoarm.autoarming.AlarmArmer.initialize_integration",
        side_effect=Exception("boom"),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY
    armer = entry.runtime_data
    assert armer.unsubscribes == []
    assert armer.stop_listener is None
    # a panel change no longer reaches the failed armer
    hass.states.async_set("alarm_panel.testing", "armed_vacation")
    await hass.async_block_till_done()
    assert armer.interventions == []


async def test_arm_fires_autoarming_event(hass: HomeAssistant, mock_notify: Any) -> None:
    hass.states.async_set("alarm_panel.testing", "armed_home")
    hass.states.async_set("person.house_owner", "home")
    hass.states.async_set("person.tenant", "home")
    hass.states.async_set("sun.sun", "above_horizon")
    await _setup_entry(hass)

    received: list[Any] = []
    hass.bus.async_listen("autoarm_change", lambda event: received.append(event))

    hass.states.async_set("person.house_owner", "not_home")
    hass.states.async_set("person.tenant", "not_home")
    await hass.async_block_till_done()

    assert len(received) == 1
    data = received[0].data
    assert data["panel"] == "alarm_panel.testing"
    assert data["original_state"] == AlarmControlPanelState.ARMED_HOME
    assert data["new_state"] == AlarmControlPanelState.ARMED_AWAY
    assert data["change_source"] == "occupancy"
