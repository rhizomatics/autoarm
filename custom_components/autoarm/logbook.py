"""Describe AutoArm's logbook events, so the changes it makes on its own show what caused them"""

from collections.abc import Callable
from typing import Any

from homeassistant.components.logbook.const import (
    LOGBOOK_ENTRY_ENTITY_ID,
    LOGBOOK_ENTRY_MESSAGE,
    LOGBOOK_ENTRY_NAME,
    LOGBOOK_ENTRY_SOURCE,
)
from homeassistant.components.logbook.models import LazyEventPartialState
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import translation

from .const import DOMAIN, EVENT_TRIGGERED, ChangeSource


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[[str, str, Callable[[LazyEventPartialState], dict[str, Any]]], None],
) -> None:
    """Describe logbook events."""

    @callback
    def text(key: str, **placeholders: str) -> str:
        """Text in the Home Assistant language, from the translations loaded when Auto Arm was set up"""
        strings: dict[str, str] = translation.async_get_cached_translations(
            hass, hass.config.language, "common", DOMAIN
        )
        return strings.get(f"component.{DOMAIN}.common.{key}", key).format(**placeholders)

    @callback
    def async_describe_triggered(event: LazyEventPartialState) -> dict[str, Any]:
        data = event.data
        source: str = data.get("source", ChangeSource.UNKNOWN)
        cause: str = text(f"changed_by_{source}")
        if data.get("alarm_state"):
            # following the alarm state, as for the Frigate profile
            states: dict[str, str] = translation.async_get_cached_translations(
                hass, hass.config.language, "entity_component", "alarm_control_panel"
            )
            state: str = data["alarm_state"]
            cause = text(
                "logbook_alarm",
                state=states.get(f"component.alarm_control_panel.entity_component._.state.{state}", state),
            )
        if data.get("summary"):
            source_entity_id: str | None = data.get("source_entity_id")
            if source != ChangeSource.TOD:
                kind = "calendar"
            elif source_entity_id and source_entity_id.startswith("schedule."):
                kind = "schedule"
            else:
                kind = "tod"
            cause = text(f"changed_by_named_{kind}", name=data["summary"])
        if data.get("deferred"):
            cause = text("logbook_deferred", cause=cause)
        return {
            # the cause is in the name, as it's all the logbook shows of this event against the panel's change
            LOGBOOK_ENTRY_NAME: text("logbook_name", cause=cause),
            LOGBOOK_ENTRY_MESSAGE: text("logbook_message", cause=cause),
            LOGBOOK_ENTRY_SOURCE: cause,
            LOGBOOK_ENTRY_ENTITY_ID: data.get(ATTR_ENTITY_ID),
        }

    async_describe_event(DOMAIN, EVENT_TRIGGERED, async_describe_triggered)
