import datetime as dt
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

from homeassistant.components.alarm_control_panel.const import AlarmControlPanelState
from homeassistant.const import ATTR_ENTITY_ID, STATE_ON
from homeassistant.core import (
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    ServiceResponse,
    State,
    split_entity_id,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import NO_CAL_EVENT_MODE_AUTO, NO_CAL_EVENT_MODE_AUTO_OCCUPANCY, NO_CAL_EVENT_MODE_AUTO_SUN, ChangeSource
from .helpers import alarm_state_as_enum, child_context

if TYPE_CHECKING:
    from .autoarming import AlarmArmer

_LOGGER = logging.getLogger(__name__)

# days as keyed in a Schedule, by datetime weekday
WEEKDAYS: list[str] = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
WEEK = dt.timedelta(days=7)


def _since_week_start(day: int, time: dt.time) -> dt.timedelta:
    return dt.timedelta(
        days=day, hours=time.hour, minutes=time.minute, seconds=time.second, microseconds=time.microsecond
    )


def longest_gap(periods: list[tuple[dt.timedelta, dt.timedelta]]) -> dt.timedelta:
    """Longest time between the weekly periods, including from the last of one week to the first of the next"""
    if not periods:
        return WEEK
    periods = sorted(periods)
    longest = dt.timedelta()
    latest_end: dt.timedelta = periods[0][1]
    for start, end in [*periods[1:], (periods[0][0] + WEEK, periods[0][1] + WEEK)]:
        longest = max(longest, start - latest_end)
        latest_end = max(latest_end, end)
    return longest


def next_boundary(periods: list[tuple[dt.timedelta, dt.timedelta]], now: dt.timedelta, on: bool) -> dt.timedelta | None:
    """When the weekly periods next turn off if on, or else on, with periods that run on from each other as one

    From the start of the week, so may be into the week after, and None if it never happens
    """
    fortnight = sorted((start + week, end + week) for week in (dt.timedelta(), WEEK) for start, end in periods)
    if not on:
        return next((start for start, _end in fortnight if start > now), None)
    latest_end: dt.timedelta | None = next((end for start, end in fortnight if start <= now <= end), None)
    if latest_end is None:
        return None
    for start, end in fortnight:
        # a period to midnight ends a microsecond before it
        if start <= latest_end + dt.timedelta.resolution:
            latest_end = max(latest_end, end)
    return latest_end if latest_end - now < WEEK else None


class TrackedTimeOfDay:
    """Generate alarm state changes for a Home Assistant Times of the Day sensor or Schedule

    The alarm is held at the sensor's or schedule's state for the period it is on, unless a calendar event is live
    """

    def __init__(
        self,
        entity_id: str,
        arming_state: AlarmControlPanelState,
        armer: AlarmArmer,
        hass: HomeAssistant,
    ) -> None:
        self.entity_id: str = entity_id
        self.name: str = entity_id
        self.arming_state: AlarmControlPanelState = arming_state
        self.armer: AlarmArmer = armer
        self.hass: HomeAssistant = hass
        self.active: bool = False
        self.ended_at: dt.datetime | None = None
        self.previous_state: AlarmControlPanelState | None = None
        self.listener: Callable[[], None] | None = None

    async def initialize(self) -> None:
        self.listener = async_track_state_change_event(self.hass, [self.entity_id], self.on_sensor_change)
        state: State | None = self.hass.states.get(self.entity_id)
        if state is not None and state.state == STATE_ON:
            self.active = True
            await self.start(state, None)
        _LOGGER.debug("AUTOARM Now tracking %s for %s", self.entity_id, self.arming_state)

    def shutdown(self) -> None:
        if self.listener:
            self.listener()
            self.listener = None

    async def schedule_periods(self) -> list[tuple[dt.timedelta, dt.timedelta]] | None:
        """Start and end of each period since the start of the week, or None if not a Schedule that can be read"""
        if split_entity_id(self.entity_id)[0] != "schedule":
            return None
        try:
            response: ServiceResponse = await self.hass.services.async_call(
                "schedule", "get_schedule", {ATTR_ENTITY_ID: self.entity_id}, blocking=True, return_response=True
            )
        except HomeAssistantError as e:
            _LOGGER.debug("AUTOARM Unable to read schedule %s: %s", self.entity_id, e)
            return None
        # a schedule that isn't there raises rather than being left out of the response
        schedule: Any = cast("dict[str, Any]", response)[self.entity_id]
        return [
            (_since_week_start(day, period["from"]), _since_week_start(day, period["to"]))
            for day, name in enumerate(WEEKDAYS)
            for period in schedule[name]
        ]

    async def next_change(self) -> dt.datetime | None:
        """When it's next due to turn off if on, or else on, or None if not known"""
        if split_entity_id(self.entity_id)[0] != "schedule":
            state: State | None = self.hass.states.get(self.entity_id)
            next_update: str | None = state.attributes.get("next_update") if state else None
            return dt_util.parse_datetime(next_update) if next_update else None
        # a Schedule's own next event can be midnight, even where it carries straight on into the next day
        periods = await self.schedule_periods()
        if periods is None:
            return None
        now: dt.datetime = dt_util.now()
        boundary = next_boundary(periods, _since_week_start(now.weekday(), now.time()), self.active)
        if boundary is None:
            return None
        if boundary.microseconds:
            boundary += dt.timedelta.resolution
        week_start = dt.datetime.combine(now.date() - dt.timedelta(days=now.weekday()), dt.time())
        return (week_start + boundary).replace(tzinfo=dt_util.get_default_time_zone())

    async def on_sensor_change(self, event: Event[EventStateChangedData]) -> None:
        new_state: State | None = event.data["new_state"]
        # a sensor that is off, unavailable or removed has no period
        is_on: bool = new_state is not None and new_state.state == STATE_ON
        if is_on == self.active:
            return
        self.active = is_on
        context: Context = child_context(event.context)
        if new_state is not None and is_on:
            await self.start(new_state, context)
        else:
            self.ended_at = dt_util.now()
            await self.end(context)
        # an edit to a schedule may not change its state, so picked up here
        await self.armer.check_bedtime_gaps()

    async def start(self, state: State, context: Context | None) -> None:
        _LOGGER.debug("AUTOARM Time of day %s turned on", self.entity_id)
        self.name = state.name
        self.previous_state = self.armer.armed_state()
        if self.armer.has_active_calendar_event():
            _LOGGER.info("AUTOARM Time of day %s on, leaving state to the live calendar event", self.entity_id)
            return
        await self.armer.arm(
            self.armer.time_of_day_state(self),
            source=ChangeSource.TOD,
            change_context={"caller": "time_of_day.start", "entity_id": self.entity_id, "summary": self.name},
            context=context,
        )

    def end_mode(self) -> str:
        """What to do when the period ends, auto resolved"""
        if self.arming_state == AlarmControlPanelState.DISARMED:
            end_mode: str = self.armer.calendar_disarmed_end_mode
        else:
            end_mode = self.armer.calendar_armed_end_mode
        if end_mode == NO_CAL_EVENT_MODE_AUTO:
            if self.arming_state == AlarmControlPanelState.ARMED_NIGHT:
                # bedtime is followed by whatever occupancy and the sun have it as, which sunrise then re-evaluates
                return NO_CAL_EVENT_MODE_AUTO_SUN
            # the period ends at a set time, so isn't left to be decided by whether the sun is up yet
            return NO_CAL_EVENT_MODE_AUTO_OCCUPANCY
        return end_mode

    async def end(self, context: Context) -> None:
        _LOGGER.debug("AUTOARM Time of day %s no longer on", self.entity_id)
        if self.armer.has_active_calendar_event():
            _LOGGER.debug("AUTOARM No action on times of day end since calendar event active")
            return
        if await self.armer.resume_time_of_day(context):
            return
        end_mode: str = self.end_mode()
        change_context: dict[str, Any] = {
            "caller": "time_of_day.end",
            "entity_id": self.entity_id,
            "summary": self.name,
            "no_event_mode": end_mode,
        }
        if end_mode == NO_CAL_EVENT_MODE_AUTO_SUN:
            context = self.armer.cause(ChangeSource.TOD, self.name, context, source_entity_id=self.entity_id)
            await self.armer.reset_armed_state(
                source=ChangeSource.TOD, context=context, change_context=change_context, force=True
            )
        elif end_mode == NO_CAL_EVENT_MODE_AUTO_OCCUPANCY:
            target_state = self.armer.occupancy_end_state(self.arming_state)
            _LOGGER.info("AUTOARM Times of day %s ended, and arming by occupancy to %s", self.entity_id, target_state)
            await self.armer.arm(target_state, source=ChangeSource.TOD, change_context=change_context, context=context)
        elif end_mode in AlarmControlPanelState:
            _LOGGER.info("AUTOARM Times of day %s ended, and returning to fixed state %s", self.entity_id, end_mode)
            await self.armer.arm(
                alarm_state_as_enum(end_mode), source=ChangeSource.TOD, change_context=change_context, context=context
            )
        else:
            _LOGGER.debug("AUTOARM Reinstate previous state on times of day end in manual mode")
            await self.armer.arm(
                self.previous_state, source=ChangeSource.TOD, change_context=change_context, context=context
            )
