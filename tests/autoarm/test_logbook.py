"""Logbook descriptions, so changes AutoArm makes on its own show what caused them"""

from collections.abc import Callable
from typing import Any
from unittest.mock import Mock

from homeassistant.core import HomeAssistant
from homeassistant.helpers import translation

from custom_components.autoarm.const import DOMAIN, EVENT_TRIGGERED
from custom_components.autoarm.logbook import async_describe_events


async def _describer(hass: HomeAssistant) -> Callable[[Any], dict[str, Any]]:
    # as Home Assistant does when setting up Auto Arm and the alarm panel
    await translation.async_load_integrations(hass, {DOMAIN, "alarm_control_panel"})
    registered: dict[str, Any] = {}

    def describe_event(domain: str, event_type: str, describer: Callable[[Any], dict[str, Any]]) -> None:
        registered[event_type] = (domain, describer)

    async_describe_events(hass, describe_event)
    domain, describer = registered[EVENT_TRIGGERED]
    assert domain == DOMAIN
    return describer  # type: ignore[no-any-return]


async def test_describes_source(hass: HomeAssistant) -> None:
    described = (await _describer(hass))(
        Mock(data={"entity_id": "alarm_control_panel.home", "source": "sunset", "summary": None})
    )

    assert described == {
        "name": "Auto Arm (Sunset)",
        "message": "triggered by Sunset",
        "source": "Sunset",
        "entity_id": "alarm_control_panel.home",
    }


async def test_describes_calendar_event(hass: HomeAssistant) -> None:
    described = (await _describer(hass))(
        Mock(data={"entity_id": "alarm_control_panel.home", "source": "calendar", "summary": "Skiing"})
    )

    assert described["name"] == "Auto Arm (Skiing calendar event)"
    assert described["message"] == "triggered by Skiing calendar event"
    assert described["source"] == "Skiing calendar event"


async def test_describes_time_of_day_sensor(hass: HomeAssistant) -> None:
    described = (await _describer(hass))(
        Mock(data={"entity_id": "alarm_control_panel.home", "source": "tod", "summary": "Bedtime"})
    )

    assert described["name"] == "Auto Arm (Bedtime Times of the Day sensor)"
    assert described["message"] == "triggered by Bedtime Times of the Day sensor"
    assert described["source"] == "Bedtime Times of the Day sensor"


async def test_describes_schedule(hass: HomeAssistant) -> None:
    described = (await _describer(hass))(
        Mock(
            data={
                "entity_id": "alarm_control_panel.home",
                "source": "tod",
                "summary": "Bedtime",
                "source_entity_id": "schedule.bedtime",
            }
        )
    )

    assert described["name"] == "Auto Arm (Bedtime schedule)"


async def test_describes_alarm_state(hass: HomeAssistant) -> None:
    described = (await _describer(hass))(
        Mock(data={"entity_id": "select.frigate_profile", "alarm_state": "armed_away"})
    )

    assert described == {
        "name": "Auto Arm (alarm Armed away)",
        "message": "triggered by alarm Armed away",
        "source": "alarm Armed away",
        "entity_id": "select.frigate_profile",
    }


async def test_describes_deferred_source(hass: HomeAssistant) -> None:
    described = (await _describer(hass))(
        Mock(data={"entity_id": "alarm_control_panel.home", "source": "sunrise", "summary": None, "deferred": True})
    )

    assert described["name"] == "Auto Arm (deferred from Sunrise)"
    assert described["message"] == "triggered by deferred from Sunrise"


async def test_describes_in_home_assistant_language(hass: HomeAssistant) -> None:
    hass.config.language = "fr"
    described = (await _describer(hass))(
        Mock(data={"entity_id": "alarm_control_panel.home", "source": "sunset", "summary": None, "deferred": True})
    )

    assert described["name"] == "Auto Arm (différé depuis Coucher du soleil)"
    assert described["message"] == "déclenché par différé depuis Coucher du soleil"
