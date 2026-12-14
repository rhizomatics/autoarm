"""The Auto Arm dashboard strategy, served to the frontend, and what it's told to build the dashboard"""

from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from custom_components.autoarm import dashboard
from custom_components.autoarm.config_flow import CONF_PERSON_ENTITIES, CONF_USE_ALARM_SERVICE
from custom_components.autoarm.const import CONF_ALARM_PANEL, DOMAIN, YAML_DATA_KEY
from tests.ha_testing import MockConfigEntry

PANEL = "alarm_control_panel.testing"


@pytest.mark.parametrize(("minor", "supported"), [(11, False), (12, True)])
def test_needs_home_assistant_2026_12(minor: int, supported: bool) -> None:
    with patch.object(dashboard, "MAJOR_VERSION", 2026), patch.object(dashboard, "MINOR_VERSION", minor):
        assert dashboard.dashboard_supported() is supported


async def test_strategy_served_with_frontend(hass: HomeAssistant) -> None:
    hass.config.components.add("frontend")
    hass.http = Mock(async_register_static_paths=AsyncMock())
    with (
        patch.object(dashboard, "dashboard_supported", return_value=True),
        patch("homeassistant.components.frontend.add_extra_js_url") as add_js,
        patch("homeassistant.components.websocket_api.async_register_command") as register,
    ):
        await dashboard.async_setup_dashboard(hass)

    [paths] = hass.http.async_register_static_paths.call_args.args
    assert paths[0].url_path == dashboard.STRATEGY_URL
    assert dashboard.STRATEGY_FILE.is_file()
    [(_, url)] = [call.args for call in add_js.call_args_list]
    assert url.startswith(f"{dashboard.STRATEGY_URL}?v=")
    register.assert_called_once_with(hass, dashboard.websocket_dashboard)


@pytest.mark.parametrize("supported", [True, False])
async def test_strategy_not_served_without_frontend_or_2026_12(hass: HomeAssistant, supported: bool) -> None:
    # not loaded in tests, so only there when the version is the reason
    if not supported:
        hass.config.components.add("frontend")
    with (
        patch.object(dashboard, "dashboard_supported", return_value=supported),
        patch("homeassistant.components.frontend.add_extra_js_url") as add_js,
    ):
        await dashboard.async_setup_dashboard(hass)
    add_js.assert_not_called()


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


async def test_dashboard_info_for_non_admin(
    hass: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str, mock_notify: Any
) -> None:
    """Anyone can open the dashboard, so anyone can ask for what it shows"""
    entry = await _setup_entry(hass)
    websocket_api.async_register_command(hass, dashboard.websocket_dashboard)
    client = await hass_ws_client(hass, hass_read_only_access_token)

    await client.send_json_auto_id({"type": f"{DOMAIN}/dashboard", "language": "de"})
    response = await client.receive_json()

    assert response["success"]
    [device] = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert response["result"] == {
        "alarm_panel": PANEL,
        "device_id": device.id,
        "help_url": dashboard.HELP_URL,
        "labels": {
            "title": "Auto Arm",
            "device": "Gerät",
            "integration": "Integration",
            "help": "Hilfe",
            "last_change": "Letzte Änderung",
        },
    }


async def test_dashboard_info_without_auto_arm_set_up(hass: HomeAssistant, hass_ws_client: Any) -> None:
    websocket_api.async_register_command(hass, dashboard.websocket_dashboard)
    client = await hass_ws_client(hass)

    await client.send_json_auto_id({"type": f"{DOMAIN}/dashboard"})
    response = await client.receive_json()

    assert response["result"]["alarm_panel"] is None
    assert response["result"]["device_id"] is None
    assert response["result"]["labels"]["help"] == "Help"
