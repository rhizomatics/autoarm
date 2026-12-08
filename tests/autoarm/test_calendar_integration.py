import asyncio
import datetime as dt
import re
from typing import TYPE_CHECKING, Any

import homeassistant.util.dt as dt_util
from homeassistant.components.alarm_control_panel.const import AlarmControlPanelState
from homeassistant.const import CONF_ENTITY_ID

from custom_components.autoarm.config_flow import (
    CONF_CALENDAR_ARMED_END_MODE,
    CONF_CALENDAR_DISARMED_END_MODE,
    CONF_CALENDAR_ENTITIES,
    CONF_CALENDAR_OCCUPANCY_ENDS_AWAY,
    CONF_CALENDAR_OCCUPANCY_OVERRIDE_STATES,
    CONF_NO_EVENT_MODE,
    CONF_OCCUPANCY_DEFAULT_DAY,
    CONF_OCCUPANCY_DEFAULT_NIGHT,
    CONF_PERSON_ENTITIES,
    CONF_SUNRISE_TRIGGER,
    CONF_UNOCCUPIED_DELAY,
    CONF_USE_ALARM_SERVICE,
)
from custom_components.autoarm.const import (
    CONF_ALARM_PANEL,
    CONF_CALENDAR_CONTROL,
    CONF_CALENDAR_EVENT_STATES,
    CONF_CALENDAR_NO_EVENT,
    CONF_CALENDAR_POLL_INTERVAL,
    CONF_CALENDARS,
    DOMAIN,
    TRIGGER_OFF,
    TRIGGER_ON,
    YAML_DATA_KEY,
    ChangeSource,
)
from tests.ha_testing import MockConfigEntry

if TYPE_CHECKING:
    from homeassistant.components.calendar import CalendarEvent
from homeassistant.components.calendar import CalendarEntity
from homeassistant.core import HomeAssistant, State

YAML_CONFIG: dict[str, Any] = {
    CONF_CALENDAR_CONTROL: {
        CONF_CALENDAR_NO_EVENT: "auto",
        CONF_CALENDARS: [
            {
                CONF_ENTITY_ID: "calendar.testing_calendar",
                CONF_CALENDAR_POLL_INTERVAL: 10,
                CONF_CALENDAR_EVENT_STATES: {
                    "armed_away": [re.compile(r"Away")],
                    "armed_vacation": [re.compile(r"Holiday.*")],
                },
            }
        ],
    },
}

ENTRY_DATA: dict[str, Any] = {CONF_ALARM_PANEL: "alarm_panel.testing"}
ENTRY_OPTIONS: dict[str, Any] = {
    # leaving home is acted on straight away
    CONF_UNOCCUPIED_DELAY: 0,
    CONF_CALENDAR_ENTITIES: ["calendar.testing_calendar"],
    CONF_PERSON_ENTITIES: ["person.house_owner", "person.tenant"],
    CONF_OCCUPANCY_DEFAULT_DAY: "armed_home",
    CONF_OCCUPANCY_DEFAULT_NIGHT: None,
    CONF_NO_EVENT_MODE: "auto",
    CONF_USE_ALARM_SERVICE: True,
}


async def _setup_entry(
    hass: HomeAssistant,
    yaml_config: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
) -> MockConfigEntry:
    hass.data[YAML_DATA_KEY] = yaml_config or YAML_CONFIG
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Auto Arm",
        data=ENTRY_DATA,
        options=options or ENTRY_OPTIONS,
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def panel_state(hass: HomeAssistant) -> AlarmControlPanelState | None:
    state = hass.states.get("alarm_panel.testing")
    if state is None:
        return None
    if state.state in AlarmControlPanelState:
        return AlarmControlPanelState(state.state)
    return None


async def test_fragile_calendar_fixture(local_calendar: CalendarEntity, hass: HomeAssistant) -> None:
    await hass.services.async_call(
        "calendar",
        "create_event",
        {
            "start_date_time": "2020-10-10T18:00:00+00:00",
            "end_date_time": "2020-10-10T23:00:00+00:00",
            "summary": "Arming Party",
            "location": "Test Location",
        },
        target={"entity_id": "calendar.testing_calendar"},
        blocking=True,
    )
    await hass.async_block_till_done()

    events: list[CalendarEvent] = await local_calendar.async_get_events(
        hass=hass,
        start_date=dt.datetime(2020, 10, 10, 9, 0, 0, tzinfo=dt.UTC),
        end_date=dt.datetime(2020, 10, 10, 23, 59, 59, tzinfo=dt.UTC),
    )
    assert len(events) == 1
    assert events[0].summary == "Arming Party"


async def test_calendar_live_event(local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any) -> None:
    start_of_day = dt_util.start_of_local_day()
    end_of_day = start_of_day + dt.timedelta(days=1) - dt.timedelta(seconds=1)
    await local_calendar.async_create_event(
        dtstart=start_of_day,
        dtend=end_of_day,
        summary="Holidays in Bahamas!!",
    )
    hass.states.async_set("alarm_panel.testing", "armed_away")
    await _setup_entry(hass)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_VACATION
    last_event: State | None = hass.states.get("sensor.autoarm_last_calendar_event")
    assert last_event is not None
    assert last_event.attributes["calendar"] == "calendar.testing_calendar"
    assert last_event.attributes["summary"] == "Holidays in Bahamas!!"


async def test_calendar_dead_events(local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any) -> None:
    await local_calendar.async_create_event(
        dtstart=dt_util.now() - dt.timedelta(hours=1),
        dtend=dt_util.now() - dt.timedelta(seconds=1),
        summary="Holidays in Bahamas was great!!",
    )
    await local_calendar.async_create_event(
        dtstart=dt_util.now() + dt.timedelta(minutes=2),
        dtend=dt_util.now() + dt.timedelta(minutes=10),
        summary="Holidays in Bahamas will be amazing!!",
    )
    hass.states.async_set("alarm_panel.testing", "armed_away")
    await _setup_entry(hass)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_AWAY


async def test_calendar_near_future_event(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    start = dt_util.now() + dt.timedelta(seconds=2)
    end = start + dt.timedelta(days=1) - dt.timedelta(seconds=1)
    await local_calendar.async_create_event(
        dtstart=start,
        dtend=end,
        summary="Holidays in Bahamas!!",
    )
    hass.states.async_set("alarm_panel.testing", "armed_away")
    await _setup_entry(hass)
    await asyncio.sleep(2)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_VACATION


async def test_calendar_event_ending_shortly(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    hass.states.async_set("person.tenant", "home", {"friendly_name": "Jill"})

    start: dt.datetime = dt_util.start_of_local_day()
    end: dt.datetime = dt_util.now() + dt.timedelta(seconds=2)
    await local_calendar.async_create_event(
        dtstart=start,
        dtend=end,
        summary="Holidays in Bahamas!!",
    )
    hass.states.async_set("alarm_panel.testing", "armed_away")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_ARMED_END_MODE] = "auto_sun"
    await _setup_entry(hass, options=local_options)
    assert panel_state(hass) == AlarmControlPanelState.ARMED_VACATION
    await asyncio.sleep(3)

    assert panel_state(hass) in (AlarmControlPanelState.ARMED_HOME, AlarmControlPanelState.ARMED_NIGHT)


async def test_auto_event_ending_by_occupancy_when_sun_triggers_inactive(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    """Sun triggers default to off on days with an armed night event, so auto ignores night and disarms."""
    hass.states.async_set("person.tenant", "home")
    hass.states.async_set("sun.sun", "below_horizon")
    start: dt.datetime = dt_util.start_of_local_day()
    end: dt.datetime = dt_util.now() + dt.timedelta(seconds=2)
    await local_calendar.async_create_event(dtstart=start, dtend=end, summary="ARMED_NIGHT")
    hass.states.async_set("alarm_panel.testing", "armed_away")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_ARMED_END_MODE] = "auto"
    await _setup_entry(hass, options=local_options)
    assert panel_state(hass) == AlarmControlPanelState.ARMED_NIGHT
    await asyncio.sleep(3)

    assert panel_state(hass) == AlarmControlPanelState.DISARMED


async def test_auto_event_ending_by_occupancy_and_sun_after_away_event(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    """An away event doesn't replace day and night arming, so sun triggers stay on and auto arms for the night."""
    hass.states.async_set("person.tenant", "home")
    hass.states.async_set("sun.sun", "below_horizon")
    start: dt.datetime = dt_util.start_of_local_day()
    end: dt.datetime = dt_util.now() + dt.timedelta(seconds=2)
    await local_calendar.async_create_event(dtstart=start, dtend=end, summary="Away")
    hass.states.async_set("alarm_panel.testing", "disarmed")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_ARMED_END_MODE] = "auto"
    await _setup_entry(hass, options=local_options)
    assert panel_state(hass) == AlarmControlPanelState.ARMED_AWAY
    await asyncio.sleep(3)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_NIGHT


async def test_startup_at_night_after_away_event_ended_today(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    """Restarting after dark, on a day an away event ended, arms for the night rather than staying disarmed."""
    hass.states.async_set("person.tenant", "home")
    hass.states.async_set("sun.sun", "below_horizon")
    end: dt.datetime = dt_util.now() - dt.timedelta(seconds=5)
    await local_calendar.async_create_event(dtstart=end - dt.timedelta(days=1), dtend=end, summary="Away")
    hass.states.async_set("alarm_panel.testing", "disarmed")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_ARMED_END_MODE] = "auto"
    await _setup_entry(hass, options=local_options)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_NIGHT


async def test_auto_event_ending_by_occupancy_and_sun_when_sun_trigger_active(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    """With the sunrise trigger on, auto works the state out from day and night too, so arms for the night."""
    hass.states.async_set("person.tenant", "home")
    hass.states.async_set("sun.sun", "below_horizon")
    start: dt.datetime = dt_util.start_of_local_day()
    end: dt.datetime = dt_util.now() + dt.timedelta(seconds=2)
    await local_calendar.async_create_event(dtstart=start, dtend=end, summary="Holidays in Bahamas!!")
    hass.states.async_set("alarm_panel.testing", "armed_away")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_ARMED_END_MODE] = "auto"
    local_options[CONF_SUNRISE_TRIGGER] = TRIGGER_ON
    await _setup_entry(hass, options=local_options)
    assert panel_state(hass) == AlarmControlPanelState.ARMED_VACATION
    await asyncio.sleep(3)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_NIGHT


async def test_armed_event_ending_by_occupancy_disarms(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    """Occupancy only, so disarms even at night, when occupancy and diurnal would arm for the night."""
    hass.states.async_set("person.tenant", "home")
    hass.states.async_set("sun.sun", "below_horizon")
    start: dt.datetime = dt_util.start_of_local_day()
    end: dt.datetime = dt_util.now() + dt.timedelta(seconds=2)
    await local_calendar.async_create_event(dtstart=start, dtend=end, summary="Holidays in Bahamas!!")
    hass.states.async_set("alarm_panel.testing", "armed_away")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_ARMED_END_MODE] = "auto_occupancy"
    await _setup_entry(hass, options=local_options)
    assert panel_state(hass) == AlarmControlPanelState.ARMED_VACATION
    await asyncio.sleep(3)

    assert panel_state(hass) == AlarmControlPanelState.DISARMED


async def test_armed_event_ending_by_occupancy_arms_away_when_empty(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    hass.states.async_set("person.tenant", "not_home")
    hass.states.async_set("person.house_owner", "not_home")
    start: dt.datetime = dt_util.start_of_local_day()
    end: dt.datetime = dt_util.now() + dt.timedelta(seconds=2)
    await local_calendar.async_create_event(dtstart=start, dtend=end, summary="Holidays in Bahamas!!")
    hass.states.async_set("alarm_panel.testing", "armed_away")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_ARMED_END_MODE] = "auto_occupancy"
    await _setup_entry(hass, options=local_options)
    assert panel_state(hass) == AlarmControlPanelState.ARMED_VACATION
    await asyncio.sleep(3)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_AWAY


async def test_disarmed_event_ending_by_occupancy_arms_home(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    """Occupancy only, so arms home even at night, when occupancy and diurnal would arm for the night."""
    hass.states.async_set("person.tenant", "home")
    hass.states.async_set("sun.sun", "below_horizon")
    start: dt.datetime = dt_util.start_of_local_day()
    end: dt.datetime = dt_util.now() + dt.timedelta(seconds=2)
    await local_calendar.async_create_event(dtstart=start, dtend=end, summary="DISARMED for cleaning")
    hass.states.async_set("alarm_panel.testing", "armed_away")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_DISARMED_END_MODE] = "auto_occupancy"
    await _setup_entry(hass, options=local_options)
    assert panel_state(hass) == AlarmControlPanelState.DISARMED
    await asyncio.sleep(3)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_HOME


async def test_disarmed_event_ending_by_occupancy_arms_away_when_empty(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    hass.states.async_set("person.tenant", "not_home")
    hass.states.async_set("person.house_owner", "not_home")
    start: dt.datetime = dt_util.start_of_local_day()
    end: dt.datetime = dt_util.now() + dt.timedelta(seconds=2)
    await local_calendar.async_create_event(dtstart=start, dtend=end, summary="DISARMED for cleaning")
    hass.states.async_set("alarm_panel.testing", "armed_away")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_DISARMED_END_MODE] = "auto_occupancy"
    await _setup_entry(hass, options=local_options)
    assert panel_state(hass) == AlarmControlPanelState.DISARMED
    await asyncio.sleep(3)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_AWAY


async def test_event_ending_uses_the_mode_for_its_kind(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    hass.states.async_set("person.tenant", "home")
    start: dt.datetime = dt_util.start_of_local_day()
    end: dt.datetime = dt_util.now() + dt.timedelta(seconds=2)
    await local_calendar.async_create_event(dtstart=start, dtend=end, summary="DISARMED for cleaning")
    hass.states.async_set("alarm_panel.testing", "armed_away")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_ARMED_END_MODE] = "disarmed"
    local_options[CONF_CALENDAR_DISARMED_END_MODE] = "armed_away"
    await _setup_entry(hass, options=local_options)
    assert panel_state(hass) == AlarmControlPanelState.DISARMED
    await asyncio.sleep(3)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_AWAY


async def test_calendar_event_ending_fixed_mode(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    hass.states.async_set("person.tenant", "home", {"friendly_name": "Jill"})

    start = dt_util.start_of_local_day()
    end = dt_util.now() + dt.timedelta(seconds=2)
    await local_calendar.async_create_event(
        dtstart=start,
        dtend=end,
        summary="Holidays in Bahamas!!",
    )
    hass.states.async_set("alarm_panel.testing", "armed_away")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_NO_EVENT_MODE] = "disarmed"
    await _setup_entry(hass, options=local_options)
    assert panel_state(hass) == AlarmControlPanelState.ARMED_VACATION
    await asyncio.sleep(3)

    assert panel_state(hass) == AlarmControlPanelState.DISARMED


async def test_calendar_event_ending_manual_mode(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    hass.states.async_set("person.tenant", "home", {"friendly_name": "Jill"})

    start: dt.datetime = dt_util.start_of_local_day()
    end: dt.datetime = dt_util.now() + dt.timedelta(seconds=2)
    await local_calendar.async_create_event(
        dtstart=start,
        dtend=end,
        summary="Holidays in Bahamas!!",
    )
    hass.states.async_set("alarm_panel.testing", "armed_away")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_NO_EVENT_MODE] = "manual"
    await _setup_entry(hass, options=local_options)
    assert panel_state(hass) == AlarmControlPanelState.ARMED_VACATION
    await asyncio.sleep(3)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_AWAY


async def test_sunrise_trigger_auto_off_on_day_with_calendar_event(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    """A disarmed event later today is enough to switch sunrise off, even though it's not active yet."""
    start = dt_util.now() + dt.timedelta(hours=6)
    end = start + dt.timedelta(hours=1)
    await local_calendar.async_create_event(dtstart=start, dtend=end, summary="DISARMED")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_NO_EVENT_MODE] = "disarmed"
    entry = await _setup_entry(hass, options=local_options)
    armer = entry.runtime_data

    hass.states.async_set("alarm_panel.testing", "armed_night")
    await hass.async_block_till_done()
    armer.interventions = []

    await armer.on_sunrise()
    await hass.async_block_till_done()

    assert panel_state(hass) == AlarmControlPanelState.ARMED_NIGHT


async def test_sunrise_trigger_auto_on_day_with_away_calendar_event(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    """An away event later today leaves sunrise on, as it doesn't replace day and night arming."""
    hass.states.async_set("person.tenant", "home")
    start = dt_util.now() + dt.timedelta(hours=6)
    end = start + dt.timedelta(hours=1)
    await local_calendar.async_create_event(dtstart=start, dtend=end, summary="Away")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_NO_EVENT_MODE] = "disarmed"
    entry = await _setup_entry(hass, options=local_options)
    armer = entry.runtime_data

    hass.states.async_set("sun.sun", "above_horizon")
    hass.states.async_set("alarm_panel.testing", "armed_night")
    await hass.async_block_till_done()
    armer.interventions = []

    await armer.on_sunrise()
    await hass.async_block_till_done()

    assert panel_state(hass) == AlarmControlPanelState.ARMED_HOME


async def test_sunrise_trigger_auto_on_day_without_calendar_event(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    """With no calendar event today, sunrise re-evaluates as if there were no calendars, ignoring end modes."""
    assert local_calendar
    hass.states.async_set("person.tenant", "home")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_NO_EVENT_MODE] = "disarmed"
    entry = await _setup_entry(hass, options=local_options)
    armer = entry.runtime_data

    hass.states.async_set("sun.sun", "above_horizon")
    hass.states.async_set("alarm_panel.testing", "armed_night")
    await hass.async_block_till_done()
    armer.interventions = []

    await armer.on_sunrise()
    await hass.async_block_till_done()

    assert panel_state(hass) == AlarmControlPanelState.ARMED_HOME


async def test_sunrise_trigger_off_ignores_sunrise(hass: HomeAssistant, mock_notify: Any) -> None:
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_NO_EVENT_MODE] = "disarmed"
    local_options[CONF_SUNRISE_TRIGGER] = TRIGGER_OFF
    entry = await _setup_entry(hass, options=local_options)
    armer = entry.runtime_data

    hass.states.async_set("alarm_panel.testing", "armed_night")
    await hass.async_block_till_done()
    armer.interventions = []

    await armer.on_sunrise()
    await hass.async_block_till_done()

    assert panel_state(hass) == AlarmControlPanelState.ARMED_NIGHT


async def test_calendar_multiple_calendars(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    start_of_day: dt.datetime = dt_util.start_of_local_day()
    end_of_day: dt.datetime = start_of_day + dt.timedelta(days=1) - dt.timedelta(seconds=1)
    await local_calendar.async_create_event(
        dtstart=start_of_day,
        dtend=end_of_day,
        summary="Holidays in Bahamas!!",
    )
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_ENTITIES] = ["calendar.testing_calendar", "calendar.google", "calendar.workday"]

    hass.states.async_set("alarm_panel.testing", "armed_away")
    await _setup_entry(hass, options=local_options)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_VACATION


async def test_calendar_occupancy_override_blocked(local_calendar: CalendarEntity, hass: HomeAssistant) -> None:
    """Occupancy changes are blocked when the calendar state is not in the override list."""
    start_of_day = dt_util.start_of_local_day()
    end_of_day = start_of_day + dt.timedelta(days=1) - dt.timedelta(seconds=1)
    await local_calendar.async_create_event(
        dtstart=start_of_day,
        dtend=end_of_day,
        summary="Away",  # maps to armed_away via YAML_CONFIG
    )
    hass.states.async_set("person.house_owner", "not_home", {"friendly_name": "Bob"})
    hass.states.async_set("person.tenant", "not_home", {"friendly_name": "Jill"})
    local_options = ENTRY_OPTIONS.copy()
    # armed_away is NOT in the override list — occupancy cannot override it
    local_options[CONF_CALENDAR_OCCUPANCY_OVERRIDE_STATES] = ["disarmed", "armed_home", "armed_night"]
    # nor end it, though this is its last day
    local_options[CONF_CALENDAR_OCCUPANCY_ENDS_AWAY] = False
    await _setup_entry(hass, options=local_options)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_AWAY

    # Person arriving home should not override the active calendar armed_away event
    hass.states.async_set("person.house_owner", "home", {"friendly_name": "Bob"})
    await hass.async_block_till_done()

    assert panel_state(hass) == AlarmControlPanelState.ARMED_AWAY


async def test_calendar_occupancy_override_allowed(local_calendar: CalendarEntity, hass: HomeAssistant) -> None:
    """reset_armed_state proceeds (not ignored) when calendar state is in the occupancy override list."""
    start_of_day = dt_util.start_of_local_day()
    end_of_day = start_of_day + dt.timedelta(days=1) - dt.timedelta(seconds=1)
    await local_calendar.async_create_event(
        dtstart=start_of_day,
        dtend=end_of_day,
        rrule="FREQ=DAILY;COUNT=10",
        summary="Away",  # maps to armed_away via YAML_CONFIG
    )
    hass.states.async_set("person.house_owner", "not_home", {"friendly_name": "Bob"})
    hass.states.async_set("person.tenant", "not_home", {"friendly_name": "Jill"})
    local_options = ENTRY_OPTIONS.copy()
    # armed_away IS in the override list — occupancy resets are not blocked
    local_options[CONF_CALENDAR_OCCUPANCY_OVERRIDE_STATES] = ["disarmed", "armed_home", "armed_night", "armed_away"]
    # otherwise the arrival ends the event, as each day is the last day of a daily event
    local_options[CONF_CALENDAR_OCCUPANCY_ENDS_AWAY] = False
    await _setup_entry(hass, options=local_options)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_AWAY

    # Person arrives home — occupancy change triggers reset_armed_state(OCCUPANCY)
    hass.states.async_set("person.house_owner", "home", {"friendly_name": "Bob"})
    await hass.async_block_till_done()

    # The reset was NOT blocked — reset_decision is "no_change" (proceeded but determine_state returned None
    # since default transitions require autoarm.computed which is False during a calendar event),
    # not "ignore_for_active_calendar_event".
    last_calc = hass.states.get("sensor.autoarm_last_calculation")
    assert last_calc is not None
    assert last_calc.attributes["source"] == "occupancy"
    assert last_calc.attributes["reset_decision"] == "no_change"


async def test_coming_home_ends_away_event_on_its_last_day(local_calendar: CalendarEntity, hass: HomeAssistant) -> None:
    """By default, an arrival on the day a one-off away event ends finishes the event there and then."""
    start_of_day = dt_util.start_of_local_day()
    await local_calendar.async_create_event(
        dtstart=start_of_day, dtend=start_of_day + dt.timedelta(days=1) - dt.timedelta(seconds=1), summary="Away"
    )
    hass.states.async_set("person.house_owner", "not_home", {"friendly_name": "Bob"})
    hass.states.async_set("person.tenant", "not_home", {"friendly_name": "Jill"})
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_ARMED_END_MODE] = "auto_occupancy"
    entry = await _setup_entry(hass, options=local_options)
    armer = entry.runtime_data
    assert panel_state(hass) == AlarmControlPanelState.ARMED_AWAY

    hass.states.async_set("person.house_owner", "home", {"friendly_name": "Bob"})
    await hass.async_block_till_done()

    assert panel_state(hass) == AlarmControlPanelState.DISARMED
    assert not armer.has_active_calendar_event()
    last_calc = hass.states.get("sensor.autoarm_last_calculation")
    assert last_calc is not None
    assert last_calc.attributes["reset_decision"] == "end_calendar_event_for_occupancy"

    # the event is still live in the calendar, and polls must not start it again
    for _ in range(2):
        await armer.calendars[0].on_timed_poll(dt_util.now())
        await hass.async_block_till_done()
    assert panel_state(hass) == AlarmControlPanelState.DISARMED
    assert not armer.has_active_calendar_event()


async def test_only_an_arrival_ends_away_event_on_its_last_day(
    local_calendar: CalendarEntity, hass: HomeAssistant
) -> None:
    """Someone always reported as home, such as without location sharing, doesn't end the event, only a real arrival."""
    start_of_day = dt_util.start_of_local_day()
    await local_calendar.async_create_event(
        dtstart=start_of_day, dtend=start_of_day + dt.timedelta(days=1) - dt.timedelta(seconds=1), summary="Away"
    )
    hass.states.async_set("person.house_owner", "home", {"friendly_name": "Bob"})
    hass.states.async_set("person.tenant", "not_home", {"friendly_name": "Jill"})
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_ARMED_END_MODE] = "auto_occupancy"
    entry = await _setup_entry(hass, options=local_options)
    assert panel_state(hass) == AlarmControlPanelState.ARMED_AWAY

    # occupancy changes that aren't an arrival, while the house counts as occupied
    for state in ("work", "unavailable", "home", "not_home"):
        hass.states.async_set("person.tenant", state, {"friendly_name": "Jill"})
        await hass.async_block_till_done()
        assert panel_state(hass) == AlarmControlPanelState.ARMED_AWAY
    assert entry.runtime_data.has_active_calendar_event()

    hass.states.async_set("person.tenant", "home", {"friendly_name": "Jill"})
    await hass.async_block_till_done()

    assert panel_state(hass) == AlarmControlPanelState.DISARMED
    assert not entry.runtime_data.has_active_calendar_event()


async def test_coming_home_ends_all_day_vacation_event_on_its_last_day(
    local_calendar: CalendarEntity, hass: HomeAssistant
) -> None:
    """An all day event's last day is the day before the midnight it ends at."""
    today: dt.date = dt_util.now().date()
    await local_calendar.async_create_event(
        dtstart=today - dt.timedelta(days=1), dtend=today + dt.timedelta(days=1), summary="Holidays in Bahamas!!"
    )
    hass.states.async_set("person.house_owner", "not_home", {"friendly_name": "Bob"})
    hass.states.async_set("person.tenant", "not_home", {"friendly_name": "Jill"})
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_OCCUPANCY_ENDS_AWAY] = True
    local_options[CONF_CALENDAR_ARMED_END_MODE] = "auto_occupancy"
    await _setup_entry(hass, options=local_options)
    assert panel_state(hass) == AlarmControlPanelState.ARMED_VACATION

    hass.states.async_set("person.house_owner", "home", {"friendly_name": "Bob"})
    await hass.async_block_till_done()

    assert panel_state(hass) == AlarmControlPanelState.DISARMED


async def test_coming_home_leaves_vacation_event_before_its_last_day(
    local_calendar: CalendarEntity, hass: HomeAssistant
) -> None:
    """Even with the option on, an arrival before the event's last day leaves the event in control."""
    start_of_day = dt_util.start_of_local_day()
    await local_calendar.async_create_event(
        dtstart=start_of_day, dtend=start_of_day + dt.timedelta(days=2), summary="Holidays in Bahamas!!"
    )
    hass.states.async_set("person.house_owner", "not_home", {"friendly_name": "Bob"})
    hass.states.async_set("person.tenant", "not_home", {"friendly_name": "Jill"})
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_OCCUPANCY_ENDS_AWAY] = True
    entry = await _setup_entry(hass, options=local_options)
    assert panel_state(hass) == AlarmControlPanelState.ARMED_VACATION

    hass.states.async_set("person.house_owner", "home", {"friendly_name": "Bob"})
    await hass.async_block_till_done()

    assert panel_state(hass) == AlarmControlPanelState.ARMED_VACATION
    assert entry.runtime_data.has_active_calendar_event()


async def test_calendar_manual_mode_blocks_occupancy_reset(local_calendar: CalendarEntity, hass: HomeAssistant) -> None:
    """After an event has ended today, in manual mode, occupancy resets are ignored."""
    await local_calendar.async_create_event(
        dtstart=dt_util.now() - dt.timedelta(hours=2), dtend=dt_util.now() - dt.timedelta(minutes=1), summary="Away"
    )
    hass.states.async_set("person.house_owner", "home", {"friendly_name": "Bob"})
    hass.states.async_set("alarm_panel.testing", "armed_home")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_NO_EVENT_MODE] = "manual"
    await _setup_entry(hass, options=local_options)

    # Person leaves — occupancy change should be blocked by manual mode
    hass.states.async_set("person.house_owner", "not_home", {"friendly_name": "Bob"})
    await hass.async_block_till_done()

    last_calc = hass.states.get("sensor.autoarm_last_calculation")
    assert last_calc is not None
    assert last_calc.attributes.get("reset_decision") == "ignore_for_calendar_manual_default"


async def test_calendar_manual_mode_ignored_without_calendar_activity_today(
    local_calendar: CalendarEntity, hass: HomeAssistant
) -> None:
    """With no calendar event today, resets work as if there were no calendars, whatever the end modes."""
    assert local_calendar
    hass.states.async_set("person.house_owner", "home", {"friendly_name": "Bob"})
    hass.states.async_set("alarm_panel.testing", "armed_home")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_NO_EVENT_MODE] = "manual"
    await _setup_entry(hass, options=local_options)

    hass.states.async_set("person.house_owner", "not_home", {"friendly_name": "Bob"})
    await hass.async_block_till_done()

    assert panel_state(hass) == AlarmControlPanelState.ARMED_AWAY


async def test_reset_during_live_event_returns_to_its_state(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    """A manual change during an event survives automatic resets, but a reset button goes back to the event's state."""
    start_of_day = dt_util.start_of_local_day()
    await local_calendar.async_create_event(
        dtstart=start_of_day, dtend=start_of_day + dt.timedelta(days=1) - dt.timedelta(seconds=1), summary="Holiday"
    )
    entry = await _setup_entry(hass)
    armer = entry.runtime_data
    assert panel_state(hass) == AlarmControlPanelState.ARMED_VACATION

    hass.states.async_set("alarm_panel.testing", "disarmed")
    await hass.async_block_till_done()
    await armer.reset_armed_state(source=ChangeSource.SUNRISE)
    assert panel_state(hass) == AlarmControlPanelState.DISARMED

    await armer.reset_armed_state(intervention=armer.record_intervention(source=ChangeSource.BUTTON, state=None))
    await hass.async_block_till_done()
    assert panel_state(hass) == AlarmControlPanelState.ARMED_VACATION


async def test_reset_after_event_ended_today_uses_its_end_mode(
    local_calendar: CalendarEntity, hass: HomeAssistant, mock_notify: Any
) -> None:
    """A reset after a disarmed event ended today follows the disarmed end mode, here occupancy only."""
    await local_calendar.async_create_event(
        dtstart=dt_util.now() - dt.timedelta(hours=2),
        dtend=dt_util.now() - dt.timedelta(minutes=1),
        summary="DISARMED for cleaning",
    )
    hass.states.async_set("person.tenant", "home")
    hass.states.async_set("sun.sun", "below_horizon")
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_DISARMED_END_MODE] = "auto_occupancy"
    entry = await _setup_entry(hass, options=local_options)
    armer = entry.runtime_data

    hass.states.async_set("alarm_panel.testing", "disarmed")
    await hass.async_block_till_done()
    await armer.reset_armed_state(intervention=armer.record_intervention(source=ChangeSource.BUTTON, state=None))
    await hass.async_block_till_done()

    # occupancy only, so home rather than night
    assert panel_state(hass) == AlarmControlPanelState.ARMED_HOME


async def test_calendar_event_start_not_occupied_uses_armed_away(
    local_calendar: CalendarEntity, hass: HomeAssistant
) -> None:
    """Calendar event with overridable state arms to armed_away when nobody is home."""
    start_of_day = dt_util.start_of_local_day()
    end_of_day = start_of_day + dt.timedelta(days=1) - dt.timedelta(seconds=1)
    custom_yaml: dict[str, Any] = {
        CONF_CALENDAR_CONTROL: {
            CONF_CALENDAR_NO_EVENT: "auto",
            CONF_CALENDARS: [
                {
                    CONF_ENTITY_ID: "calendar.testing_calendar",
                    CONF_CALENDAR_POLL_INTERVAL: 10,
                    CONF_CALENDAR_EVENT_STATES: {
                        "armed_home": [re.compile(r"Home")],
                    },
                }
            ],
        },
    }
    await local_calendar.async_create_event(
        dtstart=start_of_day,
        dtend=end_of_day,
        rrule="FREQ=DAILY;COUNT=10",
        summary="Home",  # maps to armed_home, which IS in override list
    )
    hass.states.async_set("alarm_panel.testing", "armed_away")
    hass.states.async_set("person.house_owner", "not_home", {"friendly_name": "Bob"})
    hass.states.async_set("person.tenant", "not_home", {"friendly_name": "Jill"})
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_OCCUPANCY_OVERRIDE_STATES] = ["disarmed", "armed_home", "armed_night"]
    await _setup_entry(hass, yaml_config=custom_yaml, options=local_options)

    # Nobody home → should arm to armed_away despite calendar saying armed_home
    assert panel_state(hass) == AlarmControlPanelState.ARMED_AWAY


async def test_calendar_event_start_occupied_uses_occupancy_defaults(
    local_calendar: CalendarEntity, hass: HomeAssistant
) -> None:
    """Calendar event with overridable state doesn't override occupancy set state when someone is home."""
    start_of_day = dt_util.start_of_local_day()
    end_of_day = start_of_day + dt.timedelta(days=1) - dt.timedelta(seconds=1)
    custom_yaml: dict[str, Any] = {
        CONF_CALENDAR_CONTROL: {
            CONF_CALENDAR_NO_EVENT: "auto",
            CONF_CALENDARS: [
                {
                    CONF_ENTITY_ID: "calendar.testing_calendar",
                    CONF_CALENDAR_POLL_INTERVAL: 10,
                    CONF_CALENDAR_EVENT_STATES: {
                        "armed_away": [re.compile(r"Armed Away")],
                    },
                }
            ],
        },
    }
    await local_calendar.async_create_event(
        dtstart=start_of_day,
        dtend=end_of_day,
        rrule="FREQ=DAILY;COUNT=10",
        summary="Armed Away",  # maps to disarmed, which IS in override list
    )

    hass.states.async_set("alarm_panel.testing", "armed_home")
    hass.states.async_set("person.house_owner", "home", {"friendly_name": "Bob"})
    hass.states.async_set("person.tenant", "home", {"friendly_name": "Jill"})
    local_options = ENTRY_OPTIONS.copy()
    local_options[CONF_CALENDAR_OCCUPANCY_OVERRIDE_STATES] = ["disarmed", "armed_home", "armed_night", "armed_away"]
    local_options[CONF_OCCUPANCY_DEFAULT_DAY] = "armed_home"
    await _setup_entry(hass, yaml_config=custom_yaml, options=local_options)

    # Someone home during day → should arm to armed_home (occupancy default) not disarmed
    assert panel_state(hass) == AlarmControlPanelState.ARMED_HOME
