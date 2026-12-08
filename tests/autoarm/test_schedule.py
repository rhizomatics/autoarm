"""Schedule helpers, as an alternative to Times of the Day sensors"""

import datetime as dt
from collections.abc import AsyncGenerator, Generator
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import patch

import homeassistant.util.dt as dt_util
import pytest
from homeassistant.components.alarm_control_panel.const import AlarmControlPanelState
from homeassistant.components.schedule import Schedule
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.entity_component import DATA_INSTANCES
from homeassistant.setup import async_setup_component

from custom_components.autoarm.config_flow import (
    CONF_CALENDAR_ENTITIES,
    CONF_OCCUPANCY_DEFAULT_DAY,
    CONF_OCCUPANCY_DEFAULT_NIGHT,
    CONF_PERSON_ENTITIES,
    CONF_USE_ALARM_SERVICE,
)
from custom_components.autoarm.const import CONF_ALARM_PANEL, DOMAIN, YAML_DATA_KEY, ChangeSource
from custom_components.autoarm.time_of_day import longest_gap
from tests.ha_testing import MockConfigEntry, async_fire_time_changed

if TYPE_CHECKING:
    from freezegun.api import FrozenDateTimeFactory

PANEL = "alarm_panel.testing"
BEDTIME = "schedule.bedtime"
WEEKDAY_MORNING: dict[str, str] = {"from": "00:00:00", "to": "07:00:00"}
EVENING: dict[str, str] = {"from": "23:00:00", "to": "24:00:00"}
# 23:00 to 07:00 from Sunday to Thursday night, then later at the weekend, and after midnight
WEEKEND_LIE_IN: dict[str, Any] = {
    "sunday": [{"from": "00:30:00", "to": "09:00:00"}, EVENING],
    **{day: [WEEKDAY_MORNING, EVENING] for day in ("monday", "tuesday", "wednesday", "thursday")},
    "friday": [WEEKDAY_MORNING],
    "saturday": [{"from": "00:30:00", "to": "09:00:00"}],
}
# the same with no bedtime on Friday and Saturday nights
WORK_NIGHTS: dict[str, Any] = {**WEEKEND_LIE_IN, "saturday": [], "sunday": [EVENING]}

NO_GAPS: dict[str, Any] = {day: [WEEKDAY_MORNING, EVENING] for day in WEEKEND_LIE_IN}

OPTIONS: dict[str, Any] = {
    CONF_CALENDAR_ENTITIES: [],
    CONF_PERSON_ENTITIES: ["person.tenant"],
    CONF_OCCUPANCY_DEFAULT_DAY: "disarmed",
    CONF_OCCUPANCY_DEFAULT_NIGHT: "armed_home",
    CONF_USE_ALARM_SERVICE: True,
    "time_of_day_armed_night": [BEDTIME],
}


@pytest.fixture(autouse=True)
def no_sun_listeners() -> Generator[None]:
    with (
        patch("custom_components.autoarm.autoarming.async_track_sunrise", return_value=lambda: None),
        patch("custom_components.autoarm.autoarming.async_track_sunset", return_value=lambda: None),
    ):
        yield


@pytest.fixture(autouse=True)
async def stop_schedules(hass: HomeAssistant) -> AsyncGenerator[None]:
    """Schedules leave a timer for their next change"""
    yield
    if component := hass.data.get(DATA_INSTANCES, {}).get("schedule"):
        for schedule in list(component.entities):
            await schedule.async_remove()


def _at(day: int, hour: int, minute: int = 0) -> dt.datetime:
    """A time in the week of Monday 12 October 2026"""
    return dt_util.as_utc(dt.datetime(2026, 10, day, hour, minute, tzinfo=dt_util.get_default_time_zone()))


async def _setup(
    hass: HomeAssistant, schedule: dict[str, Any] | None, bedtimes: list[str] | None = None
) -> MockConfigEntry:
    hass.states.async_set("person.tenant", "home")
    hass.states.async_set("sun.sun", "below_horizon")
    if schedule is not None:
        assert await async_setup_component(hass, "schedule", {"schedule": {"bedtime": {"name": "Bedtime", **schedule}}})
        await hass.async_block_till_done()
    hass.data[YAML_DATA_KEY] = {}
    options = {**OPTIONS, "time_of_day_armed_night": bedtimes or [BEDTIME]}
    entry = MockConfigEntry(domain=DOMAIN, title="Auto Arm", data={CONF_ALARM_PANEL: PANEL}, options=options)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _move_to(hass: HomeAssistant, freezer: FrozenDateTimeFactory, when: dt.datetime) -> None:
    freezer.move_to(when)
    async_fire_time_changed(hass, when)
    await hass.async_block_till_done()


def panel_state(hass: HomeAssistant) -> str | None:
    state = hass.states.get(PANEL)
    return state.state if state else None


async def test_schedule_holds_bedtime_across_midnight(
    hass: HomeAssistant, mock_notify: Any, freezer: FrozenDateTimeFactory
) -> None:
    """A Schedule's days are separate periods, that run on from each other at midnight"""
    freezer.move_to(_at(12, 22))
    entry = await _setup(hass, WEEKEND_LIE_IN)
    assert panel_state(hass) == AlarmControlPanelState.ARMED_HOME

    await _move_to(hass, freezer, _at(12, 23))
    assert panel_state(hass) == AlarmControlPanelState.ARMED_NIGHT
    assert entry.runtime_data.last_change.source == ChangeSource.TOD
    change = entry.runtime_data.last_change

    await _move_to(hass, freezer, _at(13, 0))
    assert panel_state(hass) == AlarmControlPanelState.ARMED_NIGHT
    assert entry.runtime_data.last_change is change

    hass.states.async_set("sun.sun", "above_horizon")
    await _move_to(hass, freezer, _at(13, 7))
    assert panel_state(hass) == AlarmControlPanelState.DISARMED


async def test_schedule_with_later_weekend_bedtime(
    hass: HomeAssistant, mock_notify: Any, freezer: FrozenDateTimeFactory
) -> None:
    """Friday's bedtime starts after midnight, so the evening is still one before bedtime"""
    freezer.move_to(_at(16, 23, 30))
    await _setup(hass, WEEKEND_LIE_IN)
    assert panel_state(hass) == AlarmControlPanelState.ARMED_HOME

    await _move_to(hass, freezer, _at(17, 0, 30))
    assert panel_state(hass) == AlarmControlPanelState.ARMED_NIGHT

    hass.states.async_set("sun.sun", "above_horizon")
    await _move_to(hass, freezer, _at(17, 7))
    assert panel_state(hass) == AlarmControlPanelState.ARMED_NIGHT
    await _move_to(hass, freezer, _at(17, 9))
    assert panel_state(hass) == AlarmControlPanelState.DISARMED


def _gap_issue(hass: HomeAssistant) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, "bedtime_schedule_gap")


async def test_schedule_skipping_nights_is_still_a_bedtime(
    hass: HomeAssistant, mock_notify: Any, freezer: FrozenDateTimeFactory
) -> None:
    """Handled as a Times of the Day sensor, with a warning that some nights have no bedtime"""
    freezer.move_to(_at(16, 18))
    await _setup(hass, WORK_NIGHTS)

    assert panel_state(hass) == AlarmControlPanelState.ARMED_HOME
    issue = _gap_issue(hass)
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.WARNING
    assert issue.translation_placeholders == {"schedules": "Bedtime"}


async def test_warning_stays_ignored(hass: HomeAssistant, mock_notify: Any) -> None:
    """Ignoring the warning in Repairs holds when Auto Arm is reloaded"""
    entry = await _setup(hass, WORK_NIGHTS)
    ir.async_ignore_issue(hass, DOMAIN, "bedtime_schedule_gap", True)

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    issue = _gap_issue(hass)
    assert issue is not None
    assert issue.dismissed_version is not None


async def test_warning_cleared_when_next_bedtime_starts(
    hass: HomeAssistant, mock_notify: Any, freezer: FrozenDateTimeFactory
) -> None:
    """Editing a Schedule doesn't always change its state, so its next start or end picks the edit up"""
    freezer.move_to(_at(12, 22))
    await _setup(hass, WORK_NIGHTS)
    assert _gap_issue(hass) is not None

    schedule = cast("Schedule", hass.data[DATA_INSTANCES]["schedule"].get_entity(BEDTIME))
    await schedule.async_update_config({"id": "bedtime", "name": "Bedtime", **NO_GAPS})
    await _move_to(hass, freezer, _at(12, 23))

    assert _gap_issue(hass) is None


async def test_no_warning_for_every_night(hass: HomeAssistant, mock_notify: Any) -> None:
    await _setup(hass, WEEKEND_LIE_IN)

    assert _gap_issue(hass) is None


async def test_no_warning_with_times_of_day_sensor_too(hass: HomeAssistant, mock_notify: Any) -> None:
    await _setup(hass, WORK_NIGHTS, bedtimes=[BEDTIME, "binary_sensor.bedtime"])

    assert _gap_issue(hass) is None


@pytest.mark.parametrize("schedule", [None, {}])
async def test_no_warning_without_a_schedule_to_read(
    hass: HomeAssistant, mock_notify: Any, schedule: dict[str, Any] | None
) -> None:
    """The schedule integration isn't there, or hasn't this schedule"""
    await _setup(hass, schedule, bedtimes=["schedule.gone"])

    assert _gap_issue(hass) is None


HOUR = dt.timedelta(hours=1)


@pytest.mark.parametrize(
    ("periods", "hours"),
    [
        ([], 168),
        ([(23, 31)], 160),
        ([(0, 168)], 0),
        # a day shift worker's bedtime, every day
        ([(24 * day + 9, 24 * day + 16) for day in range(7)], 17),
        # one period within another, and not in order
        ([(100, 110), (10, 90), (20, 30)], 68),
    ],
)
def test_longest_gap(periods: list[tuple[int, int]], hours: int) -> None:
    assert longest_gap([(start * HOUR, end * HOUR) for start, end in periods]) == hours * HOUR
