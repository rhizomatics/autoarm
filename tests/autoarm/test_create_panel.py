"""Setup offering to create an alarm panel, when there's none yet, through the Template helper's own setup"""

from typing import Any, cast
from unittest.mock import patch

from homeassistant.components.alarm_control_panel import AlarmControlPanelEntityFeature
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, UnknownHandler, section

from custom_components.autoarm.compat import vol
from custom_components.autoarm.config_flow import CONF_CREATE_ALARM_PANEL, _nest_in_sections
from custom_components.autoarm.const import CONF_ALARM_PANEL, DOMAIN, YAML_DATA_KEY

CREATED_PANEL = "alarm_control_panel.home_alarm"


async def _setup_form(hass: HomeAssistant, step: str) -> dict[str, Any]:
    hass.data[YAML_DATA_KEY] = {}
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": step})
    assert result["type"] is FlowResultType.FORM
    return dict(result)


def _fields(result: dict[str, Any]) -> list[str]:
    return [str(marker) for marker in result["data_schema"].schema]


async def test_quick_setup_creates_template_panel(hass: HomeAssistant, mock_notify: Any) -> None:
    result = await _setup_form(hass, "quick_setup")
    assert CONF_CREATE_ALARM_PANEL in _fields(result)

    result = dict(await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_CREATE_ALARM_PANEL: True}))
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_ALARM_PANEL: CREATED_PANEL}
    assert CONF_CREATE_ALARM_PANEL not in cast("dict[str, Any]", result["options"])
    [template_entry] = hass.config_entries.async_entries("template")
    assert template_entry.options["template_type"] == "alarm_control_panel"
    assert template_entry.options["code_arm_required"] is False


async def test_created_panel_changes_state_without_a_code(hass: HomeAssistant, mock_notify: Any) -> None:
    result = await _setup_form(hass, "quick_setup")
    await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_CREATE_ALARM_PANEL: True})
    await hass.async_block_till_done()

    state = hass.states.get(CREATED_PANEL)
    assert state is not None
    # every arm mode offered, as Home Assistant refuses an action for a mode a panel doesn't offer
    assert AlarmControlPanelEntityFeature(state.attributes["supported_features"]) == (
        AlarmControlPanelEntityFeature.ARM_AWAY
        | AlarmControlPanelEntityFeature.ARM_HOME
        | AlarmControlPanelEntityFeature.ARM_NIGHT
        | AlarmControlPanelEntityFeature.ARM_VACATION
        | AlarmControlPanelEntityFeature.ARM_CUSTOM_BYPASS
    )
    for action, expected in (("alarm_arm_vacation", "armed_vacation"), ("alarm_disarm", "disarmed")):
        await hass.services.async_call("alarm_control_panel", action, {"entity_id": CREATED_PANEL}, blocking=True)
        state = hass.states.get(CREATED_PANEL)
        assert state is not None
        assert state.state == expected


def test_template_panel_fields_put_in_the_sections_of_its_form() -> None:
    """Home Assistant 2027.1 has arm actions and code settings in sections, and refuses them outside of those"""
    schema = vol.Schema({
        vol.Required("name"): str,
        vol.Optional("disarm"): list,
        vol.Optional("arm_actions"): section(vol.Schema({vol.Optional("arm_away"): list})),
        vol.Optional("code_options"): section(vol.Schema({vol.Optional("code_arm_required", default=True): bool})),
        vol.Optional("additional_options"): section(vol.Schema({vol.Optional("availability"): str})),
    })

    nested = _nest_in_sections(schema, {"name": "Home Alarm", "disarm": [], "arm_away": [], "code_arm_required": False})

    assert nested == {
        "name": "Home Alarm",
        "disarm": [],
        "arm_actions": {"arm_away": []},
        "code_options": {"code_arm_required": False},
    }
    assert schema(nested)["code_options"] == {"code_arm_required": False}


def test_template_panel_fields_left_alone_without_sections() -> None:
    values = {"name": "Home Alarm", "arm_away": []}

    assert _nest_in_sections(vol.Schema({vol.Required("name"): str, vol.Optional("arm_away"): list}), values) == values
    assert _nest_in_sections(None, values) == values


async def test_advanced_setup_creates_template_panel(hass: HomeAssistant, mock_notify: Any) -> None:
    result = await _setup_form(hass, "advanced_setup")
    assert CONF_CREATE_ALARM_PANEL in _fields(result)
    # each section of options left as it comes
    sections: dict[str, Any] = {field: {} for field in _fields(result) if field.endswith("_options")}

    result = dict(
        await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_CREATE_ALARM_PANEL: True, **sections})
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_ALARM_PANEL: CREATED_PANEL}
    assert CONF_CREATE_ALARM_PANEL not in cast("dict[str, Any]", result["options"])


async def test_panel_picked_is_used_rather_than_created(hass: HomeAssistant, mock_notify: Any) -> None:
    result = await _setup_form(hass, "quick_setup")

    result = dict(
        await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_ALARM_PANEL: "alarm_control_panel.home", CONF_CREATE_ALARM_PANEL: True}
        )
    )

    assert result["data"] == {CONF_ALARM_PANEL: "alarm_control_panel.home"}
    assert hass.config_entries.async_entries("template") == []


async def test_not_offered_when_there_is_a_panel(hass: HomeAssistant, mock_notify: Any) -> None:
    hass.states.async_set("alarm_control_panel.existing", "disarmed")

    for step in ("quick_setup", "advanced_setup"):
        result = await _setup_form(hass, step)
        assert CONF_CREATE_ALARM_PANEL not in _fields(result)
        hass.config_entries.flow.async_abort(result["flow_id"])


async def test_needs_a_panel_or_creating_one(hass: HomeAssistant, mock_notify: Any) -> None:
    result = await _setup_form(hass, "quick_setup")

    result = dict(await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_CREATE_ALARM_PANEL: False}))

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_ALARM_PANEL: "alarm_panel_required"}


async def test_create_failure_shown_on_form(hass: HomeAssistant, mock_notify: Any) -> None:
    result = await _setup_form(hass, "quick_setup")

    real_init = hass.config_entries.flow.async_init

    async def init(handler: str, **kwargs: Any) -> Any:
        if handler == "template":
            raise UnknownHandler
        return await real_init(handler, **kwargs)

    with patch.object(hass.config_entries.flow, "async_init", init):
        result = dict(
            await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_CREATE_ALARM_PANEL: True})
        )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "alarm_panel_create_failed"}


async def test_template_form_not_accepted_is_abandoned(hass: HomeAssistant, mock_notify: Any) -> None:
    """If the Template setup changes so the form comes back unfinished, its flow isn't left open"""
    result = await _setup_form(hass, "quick_setup")
    real_configure = hass.config_entries.flow.async_configure

    async def configure(flow_id: str, user_input: dict[str, Any] | None = None) -> Any:
        if user_input and CONF_NAME in user_input:
            # as if the Template form wanted something else
            return {"type": FlowResultType.FORM, "flow_id": flow_id, "errors": {"name": "required"}}
        return await real_configure(flow_id, user_input)

    with patch.object(hass.config_entries.flow, "async_configure", configure):
        result = dict(await real_configure(result["flow_id"], {CONF_CREATE_ALARM_PANEL: True}))

    assert result["errors"] == {"base": "alarm_panel_create_failed"}
    assert [flow for flow in hass.config_entries.flow.async_progress() if flow["handler"] == "template"] == []
