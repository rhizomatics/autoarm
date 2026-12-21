import json
from pathlib import Path
from typing import Any

import pytest
from homeassistant.components.alarm_control_panel.const import AlarmControlPanelState
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers.icon import async_get_icons
from homeassistant.helpers.trigger import async_validate_trigger_config
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml_dict

from conftest import TEST_PANEL
from custom_components.autoarm.autoarming import AlarmArmer
from custom_components.autoarm.compat import vol
from custom_components.autoarm.const import ChangeSource
from custom_components.autoarm.trigger import TRIGGERS


async def _automation(hass: HomeAssistant, options: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """An automation on the Auto Arm trigger, recording the trigger variables of each run"""
    runs: list[dict[str, Any]] = []

    @callback
    def record(call: ServiceCall) -> None:
        runs.append(dict(call.data))

    hass.services.async_register("test", "record", record)
    trigger: dict[str, Any] = {"trigger": "autoarm.state_changed"}
    if options is not None:
        trigger["options"] = options
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "triggers": [trigger],
                "actions": [
                    {
                        "action": "test.record",
                        "data": {
                            "alarm_panel": "{{ trigger.alarm_panel }}",
                            "from_state": "{{ trigger.from_state }}",
                            "to_state": "{{ trigger.to_state }}",
                            "source": "{{ trigger.source }}",
                            "description": "{{ trigger.description }}",
                        },
                    }
                ],
            }
        },
    )
    return runs


async def _armer(hass: HomeAssistant) -> AlarmArmer:
    hass.states.async_set(TEST_PANEL, "disarmed")
    armer = AlarmArmer(hass, TEST_PANEL, use_alarm_service=False)
    await armer.initialize_logic()
    return armer


async def test_trigger_runs_automation_on_auto_arm_change(hass: HomeAssistant) -> None:
    runs = await _automation(hass)
    armer = await _armer(hass)

    await armer.arm(AlarmControlPanelState.ARMED_AWAY, source=ChangeSource.CALENDAR)
    await hass.async_block_till_done()

    assert runs == [
        {
            "alarm_panel": TEST_PANEL,
            "from_state": "disarmed",
            "to_state": "armed_away",
            "source": "calendar",
            "description": f"Auto Arm set {TEST_PANEL} to armed_away for calendar",
        }
    ]
    armer.shutdown()


async def test_trigger_not_run_when_state_unchanged(hass: HomeAssistant) -> None:
    runs = await _automation(hass)
    armer = await _armer(hass)

    await armer.arm(AlarmControlPanelState.DISARMED, source=ChangeSource.CALENDAR)
    await hass.async_block_till_done()

    assert runs == []
    armer.shutdown()


async def test_trigger_only_for_chosen_states_and_causes(hass: HomeAssistant) -> None:
    runs = await _automation(hass, {"to_state": ["armed_away", "armed_vacation"], "source": ["button"]})
    armer = await _armer(hass)

    await armer.arm(AlarmControlPanelState.ARMED_HOME, source=ChangeSource.BUTTON)  # not a chosen state
    await armer.arm(AlarmControlPanelState.ARMED_AWAY, source=ChangeSource.CALENDAR)  # not a chosen cause
    await armer.arm(AlarmControlPanelState.ARMED_VACATION, source=ChangeSource.BUTTON)
    await hass.async_block_till_done()

    assert [(run["to_state"], run["source"]) for run in runs] == [("armed_vacation", "button")]
    armer.shutdown()


async def test_trigger_options_accept_a_single_value(hass: HomeAssistant) -> None:
    config = await async_validate_trigger_config(
        hass, [{"platform": "autoarm.state_changed", "options": {"to_state": "armed_night"}}]
    )
    assert config[0]["options"] == {"to_state": ["armed_night"], "source": []}


@pytest.mark.parametrize("options", [{"to_state": ["pending"]}, {"source": ["moonrise"]}, {"colour": ["red"]}])
async def test_trigger_rejects_unknown_options(hass: HomeAssistant, options: dict[str, Any]) -> None:
    with pytest.raises(vol.Invalid):
        await async_validate_trigger_config(hass, [{"platform": "autoarm.state_changed", "options": options}])


def test_triggers_described_and_translated() -> None:
    """Each trigger has a triggers.yaml entry, and its name, description and fields are in en.json"""
    described: dict[str, Any] = load_yaml_dict("custom_components/autoarm/triggers.yaml")
    translated: dict[str, Any] = json.loads(
        Path("custom_components/autoarm/translations/en.json").read_text(encoding="utf-8")
    )
    assert set(described) == set(TRIGGERS) == set(translated["triggers"])
    for key, description in described.items():
        assert set(description["fields"]) == set(translated["triggers"][key]["fields"])
        for field in description["fields"].values():
            select: dict[str, Any] = field["selector"]["select"]
            assert set(select["options"]) == set(translated["selector"][select["translation_key"]]["options"])


async def test_triggers_have_icons(hass: HomeAssistant) -> None:
    """The automation editor shows each trigger with the icon from icons.json"""
    icons: dict[str, Any] = await async_get_icons(hass, "triggers", ["autoarm"])
    assert set(icons["autoarm"]) == set(TRIGGERS)
    assert all(icon["trigger"].startswith("mdi:") for icon in icons["autoarm"].values())
