"""Work out when the alarm is next expected to change, for as long as that can be known"""

import asyncio
import datetime as dt
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from homeassistant.components.alarm_control_panel.const import AlarmControlPanelState
from homeassistant.util import dt as dt_util

from .const import (
    NO_CAL_EVENT_MODE_AUTO_OCCUPANCY,
    NO_CAL_EVENT_MODE_AUTO_SUN,
    NO_CAL_EVENT_MODE_MANUAL,
    PUBLIC_ALARM_STATES,
    ConditionVariables,
)
from .helpers import alarm_state_as_enum
from .time_of_day import TrackedTimeOfDay

if TYPE_CHECKING:
    from .autoarming import AlarmArmer
    from .calendar_events import TrackedCalendarEvent

_LOGGER = logging.getLogger(__name__)

# the alarm change and its notification wait for this, and some calendars are read over the network
PREDICTION_TIMEOUT = 2
# an event starting just as the period ends could be handled before or after it
CALENDAR_MARGIN = dt.timedelta(minutes=1)


@dataclass(frozen=True)
class NextChange:
    """A change of alarm state still to come"""

    at: dt.datetime
    state: AlarmControlPanelState


async def predict_next_change(armer: AlarmArmer, current_state: AlarmControlPanelState) -> NextChange | None:
    """The end of the live calendar event, Times of the Day sensor or Schedule, and the state that brings

    Presumes the same people stay home or away, and is None wherever anything else could make it wrong
    """
    if current_state not in PUBLIC_ALARM_STATES:
        # triggered, or on the way to another state
        return None
    try:
        async with asyncio.timeout(PREDICTION_TIMEOUT):
            next_change: NextChange | None = await _live_period_end(armer)
    except Exception as e:
        # only an extra to the notification, which must be sent regardless
        _LOGGER.warning("AUTOARM Unable to work out next change: %r", e)
        return None
    if next_change is None or next_change.state == current_state:
        return None
    return next_change


async def _live_period_end(armer: AlarmArmer) -> NextChange | None:
    if armer.pending_arm_state() is not None:
        return None
    events: list[TrackedCalendarEvent] = [event for cal in armer.calendars for event in cal.active_events()]
    times_of_day: list[TrackedTimeOfDay] = [tod for tod in armer.time_of_day if tod.active]
    if len(events) > 1 or (not events and len(times_of_day) != 1):
        return None

    now: dt.datetime = dt_util.now()
    event: TrackedCalendarEvent | None = events[0] if events else None
    # a calendar event takes priority over a time of day
    ending: TrackedTimeOfDay | None = None if event else times_of_day[0]
    ends_at: dt.datetime | None = None
    if event:
        if _ends_on_arrival(armer, event):
            return None
        ends_at = event.event.end_datetime_local
    elif ending:
        ends_at = await ending.next_change()
    if ends_at is None or ends_at <= now:
        return None
    ends_at = dt_util.as_local(ends_at)

    for tod in armer.time_of_day:
        if tod is not ending:
            changes_at: dt.datetime | None = await tod.next_change()
            if changes_at is None or changes_at <= ends_at:
                return None
    # an event that ended earlier on the day has a say in what follows a time of day
    events_from: dt.datetime = now if event else min(now, dt_util.start_of_local_day(ends_at))
    for cal in armer.calendars:
        if await cal.has_other_event(events_from, ends_at + CALENDAR_MARGIN, known=event):
            return None

    state: AlarmControlPanelState | None = None
    if event and times_of_day:
        state = armer.time_of_day_state(times_of_day[0])
    elif event:
        end_mode: str = await armer.calendar_end_mode(event.arming_state, ends_at.date())
        state = await _state_after(armer, event, end_mode, ends_at)
    elif ending:
        state = await _state_after(armer, ending, ending.end_mode(), ends_at)
    if state is None or state not in PUBLIC_ALARM_STATES:
        return None
    return NextChange(ends_at, state)


def _ends_on_arrival(armer: AlarmArmer, event: TrackedCalendarEvent) -> bool:
    """Would someone coming home today end the event early"""
    return (
        bool(armer.occupants)
        and armer.calendar_occupancy_ends_away
        and event.arming_state in (AlarmControlPanelState.ARMED_AWAY, AlarmControlPanelState.ARMED_VACATION)
        and event.ends_today()
    )


async def _state_after(
    armer: AlarmArmer, ended: TrackedCalendarEvent | TrackedTimeOfDay, end_mode: str, ends_at: dt.datetime
) -> AlarmControlPanelState | None:
    if end_mode == NO_CAL_EVENT_MODE_MANUAL:
        return ended.previous_state
    if end_mode == NO_CAL_EVENT_MODE_AUTO_OCCUPANCY:
        return armer.occupancy_end_state(ended.arming_state)
    if end_mode != NO_CAL_EVENT_MODE_AUTO_SUN:
        return alarm_state_as_enum(end_mode)

    if armer.has_custom_transitions:
        return None
    night: bool = armer.is_night(ends_at)
    after_bedtime: bool = (
        isinstance(ended, TrackedTimeOfDay) and ended.arming_state == AlarmControlPanelState.ARMED_NIGHT
    )
    if night and armer.has_bedtime and not after_bedtime:
        # not worked out whether this is the dark before or after bedtime
        return None
    return armer.evaluate_transitions(
        ConditionVariables(
            occupied=armer.is_occupied(),
            unoccupied=armer.is_unoccupied(),
            night=night,
            # worked out afresh, as it will be when the period ends
            state=AlarmControlPanelState.PENDING,
            occupied_defaults=armer.occupied_defaults,
            at_home=armer.at_home(),
            not_home=armer.not_home(),
            after_bedtime=after_bedtime,
            programmed_bedtime=await armer.armed_night_programmed(ends_at.date()),
            occupied_after_bedtime=armer.occupied_after_bedtime,
        )
    )
