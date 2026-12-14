"""The Auto Arm dashboard, a strategy that builds itself from the alarm panel and Auto Arm's own entities

Offered in Add Dashboard from Home Assistant 2026.12, which first lets a strategy suggest the title and icon
"""

from pathlib import Path
from typing import Any

from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import MAJOR_VERSION, MINOR_VERSION
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import translation
from homeassistant.loader import async_get_integration

from .compat import vol
from .const import CONF_ALARM_PANEL, DOMAIN

STRATEGY_URL = f"/{DOMAIN}/autoarm-dashboard.js"
STRATEGY_FILE = Path(__file__).parent / "frontend" / "autoarm-dashboard.js"
HELP_URL = "https://autoarm.rhizomatics.org.uk/usage/dashboard/"
LABELS = ("title", "device", "integration", "help", "last_change")


def dashboard_supported() -> bool:
    return (MAJOR_VERSION, MINOR_VERSION) >= (2026, 12)


async def async_setup_dashboard(hass: HomeAssistant) -> None:
    """Serve the strategy to the frontend, and answer what it needs to build the dashboard"""
    if not dashboard_supported() or "frontend" not in hass.config.components:
        return
    await hass.http.async_register_static_paths([StaticPathConfig(STRATEGY_URL, str(STRATEGY_FILE), True)])
    # by version, as the file is cached, so an upgrade isn't left running the old strategy
    integration = await async_get_integration(hass, DOMAIN)
    frontend.add_extra_js_url(hass, f"{STRATEGY_URL}?v={integration.version}")
    websocket_api.async_register_command(hass, websocket_dashboard)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/dashboard", vol.Optional("language"): str})
@websocket_api.async_response
async def websocket_dashboard(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The alarm panel, Auto Arm's device, and the dashboard's own words, for anyone, admin or not"""
    language: str = msg.get("language") or hass.config.language
    strings: dict[str, str] = await translation.async_get_translations(hass, language, "common", [DOMAIN])
    labels: dict[str, str] = {
        label: strings.get(f"component.{DOMAIN}.common.dashboard_{label}", label) for label in LABELS
    }
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    connection.send_result(
        msg["id"],
        {
            "alarm_panel": entries[0].data.get(CONF_ALARM_PANEL) if entries else None,
            "device_id": _device_id(hass, entries[0].entry_id) if entries else None,
            "help_url": HELP_URL,
            "labels": labels,
        },
    )


@callback
def _device_id(hass: HomeAssistant, entry_id: str) -> str | None:
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry_id)
    return devices[0].id if devices else None
