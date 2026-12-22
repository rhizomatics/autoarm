"""When the alarm is next expected to change, as said in notifications, and left out where it can't be relied on"""

import asyncio
import datetime as dt
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import homeassistant.util.dt as dt_util
import pytest
from homeassistant.components.alarm_control_panel.const import AlarmControlPanelState
from homeassistant.components.calendar import CalendarEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_component import DATA_INSTANCES
from homeassistant.setup import async_setup_component

from custom_components.autoarm import next_change
from custom_components.autoarm.autoarming import AlarmArmer
from custom_components.autoarm.config_flow import (
    CONF_CALENDAR_ARMED_END_MODE,
    CONF_CALENDAR_DISARMED_END_MODE,
    CONF_CALENDAR_ENTITIES,
    CONF_NOTIFY_ACTION,
    CONF_NOTIFY_ENABLED,
    CONF_OCCUPANCY_DEFAULT_DAY,
    CONF_OCCUPANCY_DEFAULT_NIGHT,
    CONF_PERSON_ENTITIES,
    CONF_UNOCCUPIED_DELAY,
    CONF_USE_ALARM_SERVICE,
)
from custom_components.autoarm.const import CONF_ALARM_PANEL, CONF_TRANSITIONS, DOMAIN, YAML_DATA_KEY
from custom_components.autoarm.next_change import NextChange, predict_next_change
from custom_components.autoarm.time_of_day import next_boundary
from tests.ha_testing import MockConfigEntry, async_fire_time_changed

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory

PANEL = "alarm_panel.testing"
BEDTIME = "binary_sensor.bedtime"
SCHEDULE = "schedule.bedtime"
CALENDAR = "calendar.testing_calendar"
DISARMED = AlarmControlPanelState.DISARMED
ARMED_HOME = AlarmControlPanelState.ARMED_HOME
ARMED_NIGHT = AlarmControlPanelState.ARMED_NIGHT
ARMED_AWAY = AlarmControlPanelState.ARMED_AWAY
ARMED_VACATION = AlarmControlPanelState.ARMED_VACATION
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

OPTIONS: dict[str, Any] = {
    CONF_UNOCCUPIED_DELAY: 0,
    CONF_CALENDAR_ENTITIES: [],
    CONF_PERSON_ENTITIES: ["person.tenant"],
    CONF_OCCUPANCY_DEFAULT_DAY: "disarmed",
    CONF_OCCUPANCY_DEFAULT_NIGHT: "armed_home",
    CONF_USE_ALARM_SERVICE: True,
    CONF_NOTIFY_ENABLED: True,
    CONF_NOTIFY_ACTION: "notify.supernotify",
}


@pytest.fixture(autouse=True)
def no_sun_listeners() -> Generator[None]:
    with (
        patch("custom_components.autoarm.autoarming.async_track_sunrise", return_value=lambda: None),
        patch("custom_components.autoarm.autoarming.async_track_sunset", return_value=lambda: None),
    ):
        yield


@pytest.fixture(autouse=True)
async def stop_timers(hass: HomeAssistant) -> AsyncGenerator[None]:
    """Schedules and Times of the Day sensors leave a timer for their next change"""
    yield
    for domain in ("schedule", "binary_sensor"):
        if component := hass.data.get(DATA_INSTANCES, {}).get(domain):
            for entity in list(component.entities):
                await entity.async_remove()


def _at(day: int, hour: int, minute: int = 0) -> dt.datetime:
    """A time in the week of Monday 12 October 2026, when the sun is up from about 07:00 to 18:20

    Not for test parameters, as they are made before the time zone is set
    """
    return dt.datetime(2026, 10, day, hour, minute, tzinfo=dt_util.get_default_time_zone())


async def _move_to(hass: HomeAssistant, freezer: FrozenDateTimeFactory, when: dt.datetime) -> None:
    freezer.move_to(when)
    hass.states.async_set("sun.sun", "above_horizon" if 7 <= when.hour < 18 else "below_horizon")
    async_fire_time_changed(hass, when)
    await hass.async_block_till_done()


async def _setup(
    hass: HomeAssistant,
    options: dict[str, Any] | None = None,
    yaml_config: dict[str, Any] | None = None,
    person: str = "home",
) -> AlarmArmer:
    hass.states.async_set("person.tenant", person)
    hass.states.async_set("sun.sun", "above_horizon" if 7 <= dt_util.now().hour < 18 else "below_horizon")
    hass.data[YAML_DATA_KEY] = yaml_config or {}
    entry = MockConfigEntry(
        domain=DOMAIN, title="Auto Arm", data={CONF_ALARM_PANEL: PANEL}, options={**OPTIONS, **(options or {})}
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    armer: AlarmArmer = entry.runtime_data
    return armer


def _period(hass: HomeAssistant, entity_id: str, state: str, next_update: dt.datetime | None) -> None:
    """A Times of the Day sensor"""
    hass.states.async_set(entity_id, state, {"next_update": next_update.isoformat()} if next_update else {})


async def _event(calendar: CalendarEntity, summary: str, start: dt.datetime, end: dt.datetime) -> None:
    await calendar.async_create_event(dtstart=start, dtend=end, summary=summary)


def panel_state(hass: HomeAssistant) -> str | None:
    state = hass.states.get(PANEL)
    return state.state if state else None


async def _predict(armer: AlarmArmer) -> NextChange | None:
    return await predict_next_change(armer, armer.armed_state())


async def _assert_comes_true(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, armer: AlarmArmer, at: dt.datetime, state: str
) -> None:
    """Predicted, still in the state it started from a minute before, and then as predicted"""
    state_before = panel_state(hass)
    assert await _predict(armer) == NextChange(at, AlarmControlPanelState(state))
    await _move_to(hass, freezer, at - dt.timedelta(minutes=1))
    assert panel_state(hass) == state_before
    # a calendar event is still live at the very moment it ends
    await _move_to(hass, freezer, at + dt.timedelta(seconds=1))
    assert panel_state(hass) == state


def _hours(*periods: tuple[float, float]) -> list[tuple[dt.timedelta, dt.timedelta]]:
    return [(dt.timedelta(hours=start), dt.timedelta(hours=end)) for start, end in periods]


@pytest.mark.parametrize(
    ("periods", "now", "on", "expected"),
    [
        (_hours((23, 31)), 25, True, 31),
        (_hours((23, 24), (24, 31)), 23, True, 31),
        (_hours((23, 24), (25, 31)), 23, True, 24),
        # the end of Sunday runs on into Monday
        (_hours((0, 7), (167, 168)), 167, True, 175),
        (_hours((23, 31)), 12, False, 23),
        (_hours((23, 31)), 100, False, 191),
        # always on, never on, and on when the schedule doesn't have it so
        (_hours((0, 168)), 12, True, None),
        ([], 12, False, None),
        (_hours((23, 31)), 12, True, None),
    ],
)
def test_next_boundary(
    periods: list[tuple[dt.timedelta, dt.timedelta]], now: float, on: bool, expected: float | None
) -> None:
    result = next_boundary(periods, dt.timedelta(hours=now), on)

    assert result == (None if expected is None else dt.timedelta(hours=expected))


@pytest.mark.parametrize(
    ("ends", "person", "expected"),
    [
        ("08:00", "home", "disarmed"),
        # still dark, so the state for after bedtime
        ("05:30", "home", "armed_home"),
    ],
)
async def test_bedtime_schedule_across_midnight(
    hass: HomeAssistant, mock_notify: Any, freezer: FrozenDateTimeFactory, ends: str, person: str, expected: str
) -> None:
    """Notified as lasting till morning, though to a Schedule midnight is the end of one period and start of another"""
    freezer.move_to(_at(12, 22))
    days = {day: [{"from": "00:00", "to": ends}, {"from": "23:00", "to": "24:00"}] for day in WEEKDAYS}
    assert await async_setup_component(hass, "schedule", {"schedule": {"bedtime": {"name": "Bedtime", **days}}})
    armer = await _setup(hass, {"time_of_day_armed_night": [SCHEDULE]}, person=person)
    assert panel_state(hass) == ARMED_HOME

    await _move_to(hass, freezer, _at(12, 23))

    state_name = {"disarmed": "Disarmed", "armed_home": "Armed home"}[expected]
    assert mock_notify.calls[-1].data["message"] == (
        "Alarm state changed from Armed home to Armed night by Bedtime schedule."
        f" Expected to change to {state_name} at {ends}"
    )
    hour, minute = ends.split(":")
    await _assert_comes_true(hass, freezer, armer, _at(13, int(hour), int(minute)), expected)
    # nothing more is known to be on its way
    assert mock_notify.calls[-1].data["message"] == (
        f"Alarm state changed from Armed night to {state_name} by Bedtime schedule"
    )


async def test_bedtime_from_times_of_the_day_sensor(
    hass: HomeAssistant, mock_notify: Any, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(_at(12, 22))
    config = {"platform": "tod", "name": "Bedtime", "after": "23:00", "before": "08:00"}
    assert await async_setup_component(hass, "binary_sensor", {"binary_sensor": [config]})
    await hass.async_block_till_done()
    armer = await _setup(hass, {"time_of_day_armed_night": [BEDTIME]})
    assert await _predict(armer) is None

    await _move_to(hass, freezer, _at(12, 23))

    assert panel_state(hass) == ARMED_NIGHT
    await _assert_comes_true(hass, freezer, armer, _at(13, 8), DISARMED)


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        (ARMED_AWAY, DISARMED),
        # already as the end of bedtime will have it
        (DISARMED, None),
        # not states to be waiting for the end of bedtime in
        (AlarmControlPanelState.TRIGGERED, None),
        (AlarmControlPanelState.ARMING, None),
    ],
)
async def test_changed_by_hand_during_bedtime(
    hass: HomeAssistant,
    mock_notify: Any,
    freezer: FrozenDateTimeFactory,
    current: AlarmControlPanelState,
    expected: AlarmControlPanelState | None,
) -> None:
    freezer.move_to(_at(13, 1))
    _period(hass, BEDTIME, "on", _at(13, 8))
    armer = await _setup(hass, {"time_of_day_armed_night": [BEDTIME]})
    hass.states.async_set(PANEL, current)
    await hass.async_block_till_done()

    assert await _predict(armer) == (NextChange(_at(13, 8), expected) if expected else None)


async def test_everyone_out_has_no_expected_change(
    hass: HomeAssistant, mock_notify: Any, freezer: FrozenDateTimeFactory
) -> None:
    """Armed away until someone comes home, whenever that is"""
    freezer.move_to(_at(13, 1))
    _period(hass, BEDTIME, "on", _at(13, 8))
    armer = await _setup(hass, {"time_of_day_armed_night": [BEDTIME]}, person="not_home")
    hass.states.async_set(PANEL, ARMED_AWAY)
    await hass.async_block_till_done()

    assert await _predict(armer) is None


@pytest.mark.parametrize("next_update", [None, (12, 23)])
async def test_period_with_unknown_end(
    hass: HomeAssistant, mock_notify: Any, freezer: FrozenDateTimeFactory, next_update: tuple[int, int] | None
) -> None:
    freezer.move_to(_at(13, 1))
    _period(hass, BEDTIME, "on", _at(*next_update) if next_update else None)
    armer = await _setup(hass, {"time_of_day_armed_night": [BEDTIME]})

    assert panel_state(hass) == ARMED_NIGHT
    assert await _predict(armer) is None


@pytest.mark.parametrize(
    ("other_state", "other_change", "known"),
    [
        ("off", 9, True),
        ("off", 6, False),
        ("off", 8, False),
        ("off", None, False),
        ("on", 9, False),
    ],
)
async def test_other_time_of_day(
    hass: HomeAssistant,
    mock_notify: Any,
    freezer: FrozenDateTimeFactory,
    other_state: str,
    other_change: int | None,
    known: bool,
) -> None:
    """Only relied on if no other sensor changes first, or has a say in what follows"""
    freezer.move_to(_at(13, 1))
    _period(hass, BEDTIME, "on", _at(13, 8))
    _period(hass, "binary_sensor.work", other_state, _at(13, other_change) if other_change else None)
    armer = await _setup(hass, {"time_of_day_armed_night": [BEDTIME], "time_of_day_armed_away": ["binary_sensor.work"]})

    assert (await predict_next_change(armer, ARMED_NIGHT) is not None) is known


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ({}, None),
        # the conditions aren't used by these
        ({CONF_CALENDAR_ARMED_END_MODE: "armed_home"}, ARMED_HOME),
        ({CONF_CALENDAR_ARMED_END_MODE: "auto_occupancy"}, DISARMED),
    ],
)
async def test_custom_transitions(
    hass: HomeAssistant,
    mock_notify: Any,
    freezer: FrozenDateTimeFactory,
    options: dict[str, Any],
    expected: AlarmControlPanelState | None,
) -> None:
    """Conditions of the user's own can depend on anything at all"""
    freezer.move_to(_at(13, 1))
    _period(hass, BEDTIME, "on", _at(13, 8))
    transitions = {"armed_home": {"conditions": "{{ is_state('light.hall', 'on') }}"}}
    armer = await _setup(
        hass, {"time_of_day_armed_night": [BEDTIME], **options}, yaml_config={CONF_TRANSITIONS: transitions}
    )

    result = await predict_next_change(armer, ARMED_NIGHT)

    assert (result.state if result else None) == expected


async def test_delayed_change_on_its_way(hass: HomeAssistant, mock_notify: Any, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(_at(13, 1))
    _period(hass, BEDTIME, "on", _at(13, 8))
    armer = await _setup(hass, {"time_of_day_armed_night": [BEDTIME]})
    assert await _predict(armer) is not None

    armer.schedule_state(dt_util.now() + dt.timedelta(minutes=2), ARMED_AWAY, None)

    assert await _predict(armer) is None


@pytest.mark.parametrize(
    ("start", "end", "known"),
    [
        # not to be tracked till nearer the time
        ((6, 0), (7, 0), False),
        ((8, 0), (10, 0), False),
        # may decide what follows bedtime, as an event that ended today
        ((0, 15), (0, 30), False),
        ((11, 0), (12, 0), True),
    ],
)
async def test_bedtime_with_calendar_event(
    local_calendar: CalendarEntity,
    hass: HomeAssistant,
    mock_notify: Any,
    freezer: FrozenDateTimeFactory,
    start: tuple[int, int],
    end: tuple[int, int],
    known: bool,
) -> None:
    freezer.move_to(_at(13, 1))
    _period(hass, BEDTIME, "on", _at(13, 8))
    await _event(local_calendar, "armed_away", _at(13, *start), _at(13, *end))
    await _event(local_calendar, "Dentist", _at(13, 5), _at(13, 6))
    armer = await _setup(hass, {"time_of_day_armed_night": [BEDTIME], CONF_CALENDAR_ENTITIES: [CALENDAR]})

    assert (await _predict(armer) is not None) is known


@pytest.mark.parametrize(
    ("summary", "options", "expected"),
    [
        ("disarmed", {CONF_CALENDAR_DISARMED_END_MODE: "armed_night"}, ARMED_NIGHT),
        ("disarmed", {CONF_CALENDAR_DISARMED_END_MODE: "manual"}, ARMED_VACATION),
        ("disarmed", {CONF_CALENDAR_DISARMED_END_MODE: "auto_occupancy"}, ARMED_HOME),
        # day and night arming is left to the calendar on a day with an event like this
        ("disarmed", {}, ARMED_HOME),
        ("armed_night", {CONF_CALENDAR_ARMED_END_MODE: "auto_sun"}, DISARMED),
    ],
)
async def test_calendar_event_end(
    local_calendar: CalendarEntity,
    hass: HomeAssistant,
    mock_notify: Any,
    freezer: FrozenDateTimeFactory,
    summary: str,
    options: dict[str, Any],
    expected: AlarmControlPanelState,
) -> None:
    freezer.move_to(_at(13, 10))
    hass.states.async_set(PANEL, ARMED_VACATION)
    await _event(local_calendar, summary, _at(13, 9), _at(13, 14))
    armer = await _setup(hass, {CONF_CALENDAR_ENTITIES: [CALENDAR], **options})
    assert panel_state(hass) == summary

    await _assert_comes_true(hass, freezer, armer, _at(13, 14), expected)


async def test_calendar_event_ending_in_bedtime(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any, freezer: FrozenDateTimeFactory
) -> None:
    """Bedtime already on is what the end of the event goes back to"""
    freezer.move_to(_at(12, 23, 30))
    _period(hass, BEDTIME, "on", _at(13, 8))
    await _event(local_calendar, "disarmed", _at(12, 23), _at(13, 1))
    armer = await _setup(hass, {"time_of_day_armed_night": [BEDTIME], CONF_CALENDAR_ENTITIES: [CALENDAR]})
    assert panel_state(hass) == DISARMED

    await _assert_comes_true(hass, freezer, armer, _at(13, 1), ARMED_NIGHT)


async def test_calendar_event_ending_in_the_dark_before_or_after_bedtime(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(_at(12, 19))
    _period(hass, BEDTIME, "off", _at(12, 23))
    await _event(local_calendar, "disarmed", _at(12, 18), _at(12, 21))
    armer = await _setup(
        hass,
        {
            "time_of_day_armed_night": [BEDTIME],
            CONF_CALENDAR_ENTITIES: [CALENDAR],
            CONF_CALENDAR_DISARMED_END_MODE: "auto_sun",
        },
    )

    assert panel_state(hass) == DISARMED
    assert await _predict(armer) is None


async def test_overlapping_calendar_events(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(_at(13, 10))
    await _event(local_calendar, "disarmed", _at(13, 9), _at(13, 14))
    await _event(local_calendar, "armed_home", _at(13, 9), _at(13, 15))
    armer = await _setup(hass, {CONF_CALENDAR_ENTITIES: [CALENDAR]})

    assert await _predict(armer) is None


async def test_vacation_can_end_early_on_its_last_day(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any, freezer: FrozenDateTimeFactory
) -> None:
    """Coming home on the last day ends it, and before then its end is given with the date"""
    freezer.move_to(_at(12, 10))
    await _event(local_calendar, "armed_vacation", _at(12, 11), _at(14, 14))
    armer = await _setup(
        hass,
        {
            CONF_CALENDAR_ENTITIES: [CALENDAR],
            CONF_CALENDAR_ARMED_END_MODE: "armed_home",
        },
        person="not_home",
    )
    await _move_to(hass, freezer, _at(12, 11))
    # calendar changes are held for the grace period, in case there's another
    await _move_to(hass, freezer, _at(12, 11, 2))

    assert mock_notify.calls[-1].data["message"] == (
        "Alarm state changed from Armed away to Armed vacation by Calendar."
        " Expected to change to Armed home at 2026-10-14 14:00"
    )
    await _move_to(hass, freezer, _at(14, 9))
    assert panel_state(hass) == ARMED_VACATION
    assert await _predict(armer) is None


async def _calendar_error(*_args: Any, **_kwargs: Any) -> bool:
    raise HomeAssistantError("Calendar offline")


async def _calendar_unresponsive(*_args: Any, **_kwargs: Any) -> bool:
    await asyncio.Event().wait()
    return False


@pytest.mark.parametrize("unread", [_calendar_error, _calendar_unresponsive])
async def test_calendar_failure_leaves_notification_as_it_was(
    local_calendar: CalendarEntity,
    hass: HomeAssistant,
    mock_notify: Any,
    caplog: pytest.LogCaptureFixture,
    unread: Callable[..., Awaitable[bool]],
) -> None:
    """A calendar that can't be read, or not quickly, doesn't lose or hold up the notification

    On the real clock, as a timeout never comes on a stopped one
    """
    _period(hass, BEDTIME, "off", dt_util.now() + dt.timedelta(hours=1))
    armer = await _setup(hass, {"time_of_day_armed_night": [BEDTIME], CONF_CALENDAR_ENTITIES: [CALENDAR]})

    with (
        patch.object(armer.calendars[0], "has_other_event", unread),
        patch.object(next_change, "PREDICTION_TIMEOUT", 0.01),
    ):
        _period(hass, BEDTIME, "on", dt_util.now() + dt.timedelta(hours=6))
        await hass.async_block_till_done()

    assert panel_state(hass) == ARMED_NIGHT
    assert mock_notify.calls[-1].data["message"].endswith("to Armed night by bedtime Times of the Day sensor")
    assert "Unable to work out next change" in caplog.text
    assert armer.app_health_tracker.failures == 0
