import asyncio
import datetime as dt
import sys
from collections.abc import AsyncGenerator
from typing import Any, cast
from unittest.mock import ANY, AsyncMock, patch

import homeassistant.util.dt as dt_util
import pytest
from homeassistant.components.alarm_control_panel.const import AlarmControlPanelState
from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.components.calendar.const import EVENT_END, EVENT_START
from homeassistant.const import CONF_ENTITY_ID
from homeassistant.helpers.entity_platform import EntityPlatform

from custom_components.autoarm.autoarming import AlarmArmer
from custom_components.autoarm.calendar_events import TrackedCalendar, TrackedCalendarEvent
from custom_components.autoarm.const import (
    CONF_CALENDAR_ARM_ONLY,
    CONF_CALENDAR_CONFIRM,
    CONF_CALENDAR_EVENT_STATES,
    CONF_CALENDAR_POLL_INTERVAL,
    ChangeSource,
)


@pytest.fixture
async def simple_tracked_calendar(
    local_calendar: CalendarEntity, calendar_platform: EntityPlatform, mock_armer_real_hass: AlarmArmer
) -> AsyncGenerator[TrackedCalendar]:
    uut = TrackedCalendar(
        mock_armer_real_hass.hass,
        {
            CONF_ENTITY_ID: local_calendar.entity_id,
            CONF_CALENDAR_POLL_INTERVAL: 10,
            CONF_CALENDAR_EVENT_STATES: {"armed_away": ["Away"], "armed_vacation": ["Holiday.*"]},
        },
        armer=mock_armer_real_hass,
        app_health_tracker=mock_armer_real_hass.app_health_tracker,
    )
    await uut.initialize(calendar_platform)
    yield uut
    uut.shutdown()


@pytest.fixture
async def calendar_with_holiday_event(
    simple_tracked_calendar: TrackedCalendar, local_calendar: CalendarEntity
) -> TrackedCalendar:
    await local_calendar.async_create_event(
        dtstart=dt_util.now() - dt.timedelta(minutes=2),
        dtend=dt_util.now() + dt.timedelta(minutes=2),
        summary="Holidays in Bahamas!!",
    )
    await simple_tracked_calendar.on_timed_poll(dt_util.now())
    return simple_tracked_calendar


async def test_calendar_finds_alarm_states(
    simple_tracked_calendar: TrackedCalendar, local_calendar: CalendarEntity
) -> None:
    await local_calendar.async_create_event(
        dtstart=dt_util.now() - dt.timedelta(minutes=2),
        dtend=dt_util.now() + dt.timedelta(minutes=2),
        description="Something is happening and ARMED_AWAY should be set",
    )
    await simple_tracked_calendar.on_timed_poll(dt_util.now())
    assert simple_tracked_calendar.has_active_event()
    tracked_event: TrackedCalendarEvent = next(i for i in simple_tracked_calendar.tracked_events.values())
    cast("AsyncMock", simple_tracked_calendar.armer.arm).assert_called_once_with(
        arming_state=AlarmControlPanelState.ARMED_AWAY,
        source=ChangeSource.CALENDAR,
        change_context={
            "caller": "calendar.on_calendar_event_start",
            "calendar_id": "calendar.testing_calendar",
            "event_id": tracked_event.id,
            "summary": tracked_event.event.summary,
            "recurring": False,
            "overridable_event": True,
        },
        context=ANY,
    )


async def test_calendar_bare_lifecycle(simple_tracked_calendar: TrackedCalendar) -> None:
    assert simple_tracked_calendar.enabled
    await simple_tracked_calendar.match_events()
    assert not simple_tracked_calendar.has_active_event()
    await simple_tracked_calendar.prune_events()
    simple_tracked_calendar.shutdown()
    assert not simple_tracked_calendar.enabled


async def test_calendar_tracks_event(
    calendar_with_holiday_event: TrackedCalendar,
    mock_armer_real_hass: AlarmArmer,
) -> None:
    assert calendar_with_holiday_event.has_active_event()
    assert len(calendar_with_holiday_event.tracked_events) == 1
    tracked_event: TrackedCalendarEvent = next(i for i in calendar_with_holiday_event.tracked_events.values())
    assert tracked_event is not None
    assert tracked_event.event.summary == "Holidays in Bahamas!!"
    await calendar_with_holiday_event.prune_events()
    assert calendar_with_holiday_event.has_active_event()
    await calendar_with_holiday_event.match_events()
    mock_armer_real_hass.arm.assert_called_once_with(  # type: ignore
        arming_state=AlarmControlPanelState.ARMED_VACATION,
        source=ChangeSource.CALENDAR,
        change_context={
            "caller": "calendar.on_calendar_event_start",
            "calendar_id": "calendar.testing_calendar",
            "event_id": tracked_event.id,
            "summary": tracked_event.event.summary,
            "recurring": False,
            "overridable_event": False,
        },
        context=ANY,
    )
    calendar_with_holiday_event.shutdown()
    assert not calendar_with_holiday_event.has_active_event()


async def test_calendar_prunes_events(
    simple_tracked_calendar: TrackedCalendar,
    local_calendar: CalendarEntity,
) -> None:
    await local_calendar.async_create_event(
        dtstart=dt_util.now() - dt.timedelta(minutes=20),
        dtend=dt_util.now() + dt.timedelta(seconds=2),
        summary="Holiday stopover",
    )
    await local_calendar.async_create_event(
        dtstart=dt_util.now() - dt.timedelta(minutes=2),
        dtend=dt_util.now() + dt.timedelta(days=14),
        summary="Holidays in Bahamas!!",
    )
    await simple_tracked_calendar.on_timed_poll(dt_util.now())
    assert simple_tracked_calendar.enabled
    await simple_tracked_calendar.prune_events()
    assert len(simple_tracked_calendar.tracked_events) == 2
    await asyncio.sleep(2)
    await simple_tracked_calendar.prune_events()
    assert len(simple_tracked_calendar.tracked_events) == 1
    assert next(i for i in simple_tracked_calendar.tracked_events.values()).event.summary == "Holidays in Bahamas!!"


async def test_calendar_follows_event_name_change_no_longer_in_scope(
    calendar_with_holiday_event: TrackedCalendar,
    local_calendar: CalendarEntity,
) -> None:
    existing_event: CalendarEvent = calendar_with_holiday_event.active_events()[0].event
    await local_calendar.async_update_event(
        existing_event.uid,  # type: ignore
        {
            EVENT_START: existing_event.start_datetime_local,
            EVENT_END: existing_event.end_datetime_local,
            "summary": "Cancelled holidays in Bahamas!!",
        },
    )
    await calendar_with_holiday_event.on_timed_poll(dt_util.now())
    assert not calendar_with_holiday_event.has_active_event()


async def test_calendar_follows_event_date_change_out_of_window(
    calendar_with_holiday_event: TrackedCalendar,
    local_calendar: CalendarEntity,
) -> None:
    existing_event: CalendarEvent = calendar_with_holiday_event.active_events()[0].event
    await local_calendar.async_update_event(
        existing_event.uid,  # type: ignore
        {
            EVENT_START: dt_util.now() + dt.timedelta(minutes=20),
            EVENT_END: dt_util.now() + dt.timedelta(minutes=25),
            "summary": "Holiday somewhere else",
        },
    )
    await calendar_with_holiday_event.on_timed_poll(dt_util.now())
    assert not calendar_with_holiday_event.has_active_event()
    assert not calendar_with_holiday_event.tracked_events


async def test_calendar_follows_event_date_change_within_window(
    calendar_with_holiday_event: TrackedCalendar,
    local_calendar: CalendarEntity,
) -> None:
    existing_event: CalendarEvent = calendar_with_holiday_event.active_events()[0].event
    await local_calendar.async_update_event(
        existing_event.uid,  # type: ignore
        {
            EVENT_START: dt_util.now() - dt.timedelta(minutes=1),
            EVENT_END: dt_util.now() + dt.timedelta(minutes=3),
            "summary": "Holiday somewhere else",
        },
    )
    await calendar_with_holiday_event.on_timed_poll(dt_util.now())
    tracker = next(iter(calendar_with_holiday_event.tracked_events.values()))
    assert tracker.event.summary == "Holiday somewhere else"
    assert calendar_with_holiday_event.has_active_event()


async def test_calendar_terminates_early(
    calendar_with_holiday_event: TrackedCalendar,
    local_calendar: CalendarEntity,
) -> None:
    existing_event: CalendarEvent = calendar_with_holiday_event.active_events()[0].event
    await local_calendar.async_update_event(
        existing_event.uid,  # type: ignore
        {
            EVENT_START: dt_util.now() - dt.timedelta(minutes=2),
            EVENT_END: dt_util.now() - dt.timedelta(seconds=5),
            "summary": existing_event.summary,
        },
    )
    await calendar_with_holiday_event.on_timed_poll(dt_util.now())
    assert not calendar_with_holiday_event.has_active_event()


async def test_calendar_event_end_auto_mode_forces_reset(
    calendar_with_holiday_event: TrackedCalendar, local_calendar: CalendarEntity, autoarmer: AlarmArmer
) -> None:
    tracked_event: TrackedCalendarEvent = next(iter(calendar_with_holiday_event.tracked_events.values()))
    tracked_event.armer = autoarmer

    await local_calendar.async_update_event(
        tracked_event.event.uid,  # type: ignore
        {
            EVENT_START: tracked_event.event.start_datetime_local,
            EVENT_END: dt_util.now() - dt.timedelta(seconds=1),
            "summary": "Cancelled holidays in Bahamas!!",
        },
    )
    await calendar_with_holiday_event.on_timed_poll(dt_util.now())

    await tracked_event.on_calendar_event_end(dt_util.now())
    assert autoarmer.status["last_calculation"].attributes["must_change_state"] == "True"
    assert autoarmer.armed_state() != AlarmControlPanelState.PENDING


async def test_calendar_follows_event_deleted(
    calendar_with_holiday_event: TrackedCalendar,
    local_calendar: CalendarEntity,
) -> None:
    uid: str = calendar_with_holiday_event.active_events()[0].event.uid  # type: ignore
    await local_calendar.async_delete_event(uid)
    await calendar_with_holiday_event.on_timed_poll(dt_util.now())
    assert not calendar_with_holiday_event.has_active_event()


async def test_calendar_event_end_handled_once(
    simple_tracked_calendar: TrackedCalendar, local_calendar: CalendarEntity
) -> None:
    await local_calendar.async_create_event(
        dtstart=dt_util.now() - dt.timedelta(minutes=2),
        dtend=dt_util.now() + dt.timedelta(seconds=1),
        summary="Holiday stopover",
    )
    await simple_tracked_calendar.on_timed_poll(dt_util.now())
    tracked_event: TrackedCalendarEvent = next(iter(simple_tracked_calendar.tracked_events.values()))
    with patch.object(tracked_event, "on_calendar_event_end") as mock_end:
        await asyncio.sleep(2)
        await simple_tracked_calendar.prune_events()
    mock_end.assert_awaited_once()
    assert not simple_tracked_calendar.tracked_events


async def test_calendar_deleted_event_started_by_listener_is_ended(
    simple_tracked_calendar: TrackedCalendar, local_calendar: CalendarEntity
) -> None:
    await local_calendar.async_create_event(
        dtstart=dt_util.now() + dt.timedelta(seconds=1),
        dtend=dt_util.now() + dt.timedelta(minutes=5),
        summary="Holiday stopover",
    )
    await simple_tracked_calendar.on_timed_poll(dt_util.now())
    tracked_event: TrackedCalendarEvent = next(iter(simple_tracked_calendar.tracked_events.values()))
    with patch.object(tracked_event, "on_calendar_event_end") as mock_end:
        await asyncio.sleep(2)
        assert tracked_event.is_current()
        await local_calendar.async_delete_event(tracked_event.event.uid)  # type: ignore
        await simple_tracked_calendar.on_timed_poll(dt_util.now())
    mock_end.assert_awaited_once()
    assert not simple_tracked_calendar.has_active_event()


async def test_calendar_shutdown_while_event_starting_leaves_no_listener(
    simple_tracked_calendar: TrackedCalendar, local_calendar: CalendarEntity
) -> None:
    """An unload while an event already underway is being started must not leave its end listener behind"""
    started: list[TrackedCalendarEvent] = []

    async def start_then_unload(tracked_event: TrackedCalendarEvent, _triggered_at: dt.datetime) -> None:
        started.append(tracked_event)
        simple_tracked_calendar.shutdown()

    with patch.object(TrackedCalendarEvent, "on_calendar_event_start", start_then_unload):
        await local_calendar.async_create_event(
            dtstart=dt_util.now() - dt.timedelta(minutes=5),
            dtend=dt_util.now() + dt.timedelta(minutes=30),
            summary="Holiday stopover",
        )
        # the calendar's state change starts tracking the event
        await simple_tracked_calendar.hass.async_block_till_done()
    assert len(started) == 1
    assert started[0].end_listener is None


async def test_calendar_poll_after_shutdown_tracks_nothing(
    simple_tracked_calendar: TrackedCalendar, local_calendar: CalendarEntity
) -> None:
    """A poll still queued behind the poll lock when the calendar is shut down must not track events again"""
    await local_calendar.async_create_event(
        dtstart=dt_util.now() + dt.timedelta(minutes=5),
        dtend=dt_util.now() + dt.timedelta(hours=1),
        summary="Holiday stopover",
    )
    await simple_tracked_calendar.hass.async_block_till_done()
    simple_tracked_calendar.shutdown()
    await simple_tracked_calendar.on_timed_poll(dt_util.now())
    assert not simple_tracked_calendar.tracked_events


@pytest.mark.skipif(sys.version_info < (3, 14, 2), reason="flaky with old home assistant")
async def test_calendar_prunes_ended_event_deleted_from_calendar(
    simple_tracked_calendar: TrackedCalendar, local_calendar: CalendarEntity
) -> None:
    await local_calendar.async_create_event(
        dtstart=dt_util.now() - dt.timedelta(minutes=2),
        dtend=dt_util.now() + dt.timedelta(seconds=1),
        summary="Holiday stopover",
    )
    await simple_tracked_calendar.on_timed_poll(dt_util.now())
    tracked_event: TrackedCalendarEvent = next(iter(simple_tracked_calendar.tracked_events.values()))
    await asyncio.sleep(2)
    await local_calendar.async_delete_event(tracked_event.event.uid)  # type: ignore
    await simple_tracked_calendar.prune_events()
    assert not simple_tracked_calendar.tracked_events


async def test_calendar_polls_on_calendar_state_change(
    simple_tracked_calendar: TrackedCalendar, local_calendar: CalendarEntity, mock_armer_real_hass: AlarmArmer
) -> None:
    # no explicit poll - creating an in-progress event changes the calendar entity state
    await local_calendar.async_create_event(
        dtstart=dt_util.now() - dt.timedelta(minutes=2),
        dtend=dt_util.now() + dt.timedelta(minutes=2),
        summary="Holidays in Bahamas!!",
    )
    await mock_armer_real_hass.hass.async_block_till_done()
    assert simple_tracked_calendar.has_active_event()
    mock_armer_real_hass.arm.assert_called_once()  # type: ignore


async def test_calendar_overlapping_polls_prune_event_once(
    simple_tracked_calendar: TrackedCalendar, local_calendar: CalendarEntity
) -> None:
    await local_calendar.async_create_event(
        dtstart=dt_util.now() - dt.timedelta(minutes=2),
        dtend=dt_util.now() + dt.timedelta(seconds=1),
        summary="Holiday stopover",
    )
    await simple_tracked_calendar.on_timed_poll(dt_util.now())
    await asyncio.sleep(2)
    real_get_events = local_calendar.async_get_events

    async def slow_get_events(*args: Any) -> list[CalendarEvent]:
        # yield like a network calendar would, so both polls interleave
        events = await real_get_events(*args)
        await asyncio.sleep(0.1)
        return events

    local_calendar.async_get_events = slow_get_events  # type: ignore
    await asyncio.gather(
        simple_tracked_calendar.on_timed_poll(dt_util.now()), simple_tracked_calendar.on_timed_poll(dt_util.now())
    )
    assert not simple_tracked_calendar.tracked_events


@pytest.mark.parametrize("summary", ["armed_vacation", "Boat trip ARMED_VACATION", "Armed_Vacation on boat"])
def test_calendar_matches_state_name_in_any_case(simple_tracked_calendar: TrackedCalendar, summary: str) -> None:
    assert simple_tracked_calendar.match_event(summary, None) == "armed_vacation"
    assert simple_tracked_calendar.match_event(None, summary) == "armed_vacation"


@pytest.mark.parametrize("summary", ["Farming day", "Pending ARMING", "triggered", "rearmed_vacationer"])
def test_calendar_ignores_transient_states_and_partial_names(
    simple_tracked_calendar: TrackedCalendar, summary: str
) -> None:
    assert simple_tracked_calendar.match_event(summary, None) is None


async def test_calendar_confirms_event_added_far_ahead(
    simple_tracked_calendar: TrackedCalendar, local_calendar: CalendarEntity, mock_armer_real_hass: AlarmArmer
) -> None:
    start = dt_util.now() + dt.timedelta(days=400)
    await local_calendar.async_create_event(dtstart=start, dtend=start + dt.timedelta(days=7), summary="armed_vacation")
    await local_calendar.async_create_event(dtstart=start, dtend=start + dt.timedelta(hours=2), summary="Birthday")
    await simple_tracked_calendar.on_timed_poll(dt_util.now())
    mock_armer_real_hass.notifier.notify.assert_called_once_with(  # type: ignore
        ChangeSource.CALENDAR,
        from_state=ANY,
        message=f"armed_vacation ({start:%Y-%m-%d %H:%M}) will set the alarm to Armed vacation",
        title="Alarm calendar change",
        source_name="armed_vacation",
        source_entity_id=local_calendar.entity_id,
    )


async def test_calendar_no_confirmation_for_events_already_there_at_startup(
    local_calendar: CalendarEntity, calendar_platform: EntityPlatform, mock_armer_real_hass: AlarmArmer
) -> None:
    start = dt_util.now() + dt.timedelta(days=3)
    await local_calendar.async_create_event(dtstart=start, dtend=start + dt.timedelta(days=7), summary="Holiday at sea")
    uut = TrackedCalendar(
        mock_armer_real_hass.hass,
        {CONF_ENTITY_ID: local_calendar.entity_id, CONF_CALENDAR_EVENT_STATES: {"armed_vacation": ["Holiday.*"]}},
        armer=mock_armer_real_hass,
        app_health_tracker=mock_armer_real_hass.app_health_tracker,
    )
    await uut.initialize(calendar_platform)
    await uut.on_timed_poll(dt_util.now())
    mock_armer_real_hass.notifier.notify.assert_not_called()  # type: ignore
    uut.shutdown()


async def test_calendar_confirms_edits_in_and_out_and_deletion(
    simple_tracked_calendar: TrackedCalendar, local_calendar: CalendarEntity, mock_armer_real_hass: AlarmArmer
) -> None:
    start = dt_util.now() + dt.timedelta(days=10)
    end = start + dt.timedelta(days=2)
    await local_calendar.async_create_event(dtstart=start, dtend=end, summary="Birthday on Boat")
    await simple_tracked_calendar.on_timed_poll(dt_util.now())
    notify = cast("AsyncMock", mock_armer_real_hass.notifier).notify
    notify.assert_not_called()
    uid: str = (await local_calendar.async_get_events(mock_armer_real_hass.hass, start, end))[0].uid  # type: ignore

    when = f"{start:%Y-%m-%d %H:%M}"
    for summary, message in (
        (
            "Birthday on Boat armed_vacation",
            f"Birthday on Boat armed_vacation ({when}) will set the alarm to Armed vacation",
        ),
        ("Birthday on Boat armed_away", f"Birthday on Boat armed_away ({when}) will set the alarm to Armed away"),
        ("Birthday on Boat", f"Birthday on Boat ({when}) will no longer set the alarm to Armed away"),
        ("Birthday on Boat ARMED_AWAY", f"Birthday on Boat ARMED_AWAY ({when}) will set the alarm to Armed away"),
    ):
        notify.reset_mock()
        await local_calendar.async_update_event(uid, {EVENT_START: start, EVENT_END: end, "summary": summary})
        await simple_tracked_calendar.on_timed_poll(dt_util.now())
        assert notify.call_args.kwargs["message"] == message
        notify.assert_called_once()

    notify.reset_mock()
    await local_calendar.async_delete_event(uid)
    await simple_tracked_calendar.on_timed_poll(dt_util.now())
    assert notify.call_args.kwargs["message"] == (
        f"Birthday on Boat ARMED_AWAY ({when}) was removed, and will no longer set the alarm to Armed away"
    )


async def test_calendar_no_removal_confirmation_when_event_ends(
    calendar_with_holiday_event: TrackedCalendar, mock_armer_real_hass: AlarmArmer
) -> None:
    mock_armer_real_hass.notifier.notify.reset_mock()  # type: ignore
    with patch("homeassistant.util.dt.now", return_value=dt_util.now() + dt.timedelta(minutes=5)):
        await calendar_with_holiday_event.confirm_changes()
    mock_armer_real_hass.notifier.notify.assert_not_called()  # type: ignore


async def test_calendar_no_confirmation_when_switched_off(
    local_calendar: CalendarEntity, calendar_platform: EntityPlatform, mock_armer_real_hass: AlarmArmer
) -> None:
    uut = TrackedCalendar(
        mock_armer_real_hass.hass,
        {CONF_ENTITY_ID: local_calendar.entity_id, CONF_CALENDAR_EVENT_STATES: {}, CONF_CALENDAR_CONFIRM: False},
        armer=mock_armer_real_hass,
        app_health_tracker=mock_armer_real_hass.app_health_tracker,
    )
    await uut.initialize(calendar_platform)
    start = dt_util.now() + dt.timedelta(days=3)
    await local_calendar.async_create_event(dtstart=start, dtend=start + dt.timedelta(days=7), summary="armed_vacation")
    await uut.on_timed_poll(dt_util.now())
    mock_armer_real_hass.notifier.notify.assert_not_called()  # type: ignore
    assert uut.known_events is None
    uut.shutdown()


async def test_calendar_follows_state_change_of_live_event(
    calendar_with_holiday_event: TrackedCalendar, local_calendar: CalendarEntity, mock_armer_real_hass: AlarmArmer
) -> None:
    tracked: TrackedCalendarEvent = calendar_with_holiday_event.active_events()[0]
    mock_armer_real_hass.arm.reset_mock()  # type: ignore
    await local_calendar.async_update_event(
        tracked.event.uid,  # type: ignore
        {
            EVENT_START: tracked.event.start_datetime_local,
            EVENT_END: tracked.event.end_datetime_local,
            "summary": "Away",
        },
    )
    await calendar_with_holiday_event.on_timed_poll(dt_util.now())

    assert calendar_with_holiday_event.active_events()[0].arming_state == AlarmControlPanelState.ARMED_AWAY
    mock_armer_real_hass.arm.assert_called_once()  # type: ignore
    assert mock_armer_real_hass.arm.call_args.kwargs["arming_state"] == AlarmControlPanelState.ARMED_AWAY  # type: ignore


async def test_calendar_follows_state_change_of_pending_event(
    simple_tracked_calendar: TrackedCalendar, local_calendar: CalendarEntity, mock_armer_real_hass: AlarmArmer
) -> None:
    start = dt_util.now() + dt.timedelta(minutes=5)
    await local_calendar.async_create_event(dtstart=start, dtend=start + dt.timedelta(hours=1), summary="Holiday")
    await simple_tracked_calendar.on_timed_poll(dt_util.now())
    tracked: TrackedCalendarEvent = next(iter(simple_tracked_calendar.tracked_events.values()))
    assert tracked.arming_state == AlarmControlPanelState.ARMED_VACATION

    await local_calendar.async_update_event(
        tracked.event.uid,  # type: ignore
        {EVENT_START: start, EVENT_END: start + dt.timedelta(hours=1), "summary": "Away"},
    )
    await simple_tracked_calendar.on_timed_poll(dt_util.now())

    assert tracked.arming_state == AlarmControlPanelState.ARMED_AWAY  # type: ignore[comparison-overlap]
    assert tracked.track_status == "pending"
    cast("AsyncMock", mock_armer_real_hass.arm).assert_not_called()


@pytest.mark.parametrize(
    ("summary", "state"),
    [
        ("ARMED_AWAY", "armed_away"),
        ("Holiday in Spain", "armed_vacation"),
        ("Disarmed for the cleaner", None),
        ("armed_home", None),
        ("ARMED_NIGHT", None),
        ("armed_custom_bypass", None),
        ("Birthday", None),
    ],
)
async def test_arm_only_calendar_cannot_lower_protection(
    local_calendar: CalendarEntity, mock_armer_real_hass: AlarmArmer, summary: str, state: str | None
) -> None:
    uut = TrackedCalendar(
        mock_armer_real_hass.hass,
        {
            CONF_ENTITY_ID: local_calendar.entity_id,
            CONF_CALENDAR_EVENT_STATES: {"armed_vacation": ["Holiday.*"], "disarmed": ["Disarmed"]},
            CONF_CALENDAR_ARM_ONLY: True,
        },
        armer=mock_armer_real_hass,
        app_health_tracker=mock_armer_real_hass.app_health_tracker,
    )
    assert uut.match_event(summary, None) == state
    assert uut.match_event(None, summary) == state


async def test_arm_only_calendar_ignores_disarm_event(
    local_calendar: CalendarEntity, calendar_platform: EntityPlatform, mock_armer_real_hass: AlarmArmer
) -> None:
    uut = TrackedCalendar(
        mock_armer_real_hass.hass,
        {CONF_ENTITY_ID: local_calendar.entity_id, CONF_CALENDAR_EVENT_STATES: {}, CONF_CALENDAR_ARM_ONLY: True},
        armer=mock_armer_real_hass,
        app_health_tracker=mock_armer_real_hass.app_health_tracker,
    )
    await uut.initialize(calendar_platform)
    await local_calendar.async_create_event(
        dtstart=dt_util.now() - dt.timedelta(minutes=2),
        dtend=dt_util.now() + dt.timedelta(minutes=2),
        summary="Party, alarm DISARMED",
    )
    await uut.on_timed_poll(dt_util.now())

    assert not uut.has_active_event()
    cast("AsyncMock", mock_armer_real_hass.arm).assert_not_called()
    cast("AsyncMock", mock_armer_real_hass.notifier).notify.assert_not_called()
    uut.shutdown()
