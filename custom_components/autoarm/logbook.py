"""Describe AutoArm's logbook events, so the changes it makes on its own show what caused them"""

from collections.abc import Callable
from typing import Any

from homeassistant.components.logbook import LazyEventPartialState  # type: ignore[attr-defined]
from homeassistant.components.logbook.const import (
    LOGBOOK_ENTRY_ENTITY_ID,
    LOGBOOK_ENTRY_MESSAGE,
    LOGBOOK_ENTRY_NAME,
    LOGBOOK_ENTRY_SOURCE,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN, EVENT_TRIGGERED, ChangeSource
from .helpers import time_of_day_kind


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[[str, str, Callable[[LazyEventPartialState], dict[str, Any]]], None],
) -> None:
    """Describe logbook events."""

    @callback
    def async_describe_triggered(event: LazyEventPartialState) -> dict[str, Any]:
        data = event.data
        cause: str = data.get("source", "unknown")
        if data.get("alarm_state"):
            # following the alarm state, as for the Frigate profile
            cause = f"alarm {data['alarm_state']}"
        if data.get("summary"):
            kind = time_of_day_kind(data.get("source_entity_id")) if cause == ChangeSource.TOD else "calendar event"
            cause = f"{kind} {data['summary']}"
        if data.get("deferred"):
            cause = f"deferred from {cause}"
        return {
            # the cause is in the name, as it's all the logbook shows of this event against the panel's change
            LOGBOOK_ENTRY_NAME: f"Auto Arm ({cause})",
            LOGBOOK_ENTRY_MESSAGE: f"triggered by {cause}",
            LOGBOOK_ENTRY_SOURCE: cause,
            LOGBOOK_ENTRY_ENTITY_ID: data.get(ATTR_ENTITY_ID),
        }

    async_describe_event(DOMAIN, EVENT_TRIGGERED, async_describe_triggered)
