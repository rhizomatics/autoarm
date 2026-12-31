import datetime as dt
import re
from collections.abc import AsyncGenerator, Generator
from typing import TYPE_CHECKING, Any, override
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from homeassistant.components.alarm_control_panel.const import DOMAIN as ALARM_PANEL_DOMAIN
from homeassistant.components.calendar import CalendarEntity, CalendarEntityFeature, CalendarEvent
from homeassistant.components.notify.legacy import BaseNotificationService
from homeassistant.const import CONF_NAME, EVENT_COMPONENT_LOADED
from homeassistant.core import Event, HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import DependencyError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_platform
from homeassistant.setup import EventComponentLoaded, async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.autoarm.autoarming import AlarmArmer
from custom_components.autoarm.config_flow import (
    CONF_CALENDAR_ENTITIES,
    CONF_NO_EVENT_MODE,
    CONF_OCCUPANCY_DEFAULT_DAY,
    CONF_OCCUPANCY_DEFAULT_NIGHT,
    CONF_PERSON_ENTITIES,
    CONF_USE_ALARM_SERVICE,
    DEFAULT_CALENDAR_OCCUPANCY_OVERRIDE_STATES,
)
from custom_components.autoarm.const import CONF_ALARM_PANEL, DOMAIN, YAML_DATA_KEY
from custom_components.autoarm.hass_api import HomeAssistantAPI
from custom_components.autoarm.helpers import AppHealthTracker
from custom_components.autoarm.notifier import Notifier
from tests.ha_testing import AsyncMock, MockConfigEntry

if TYPE_CHECKING:
    from homeassistant.helpers.typing import ConfigType

TEST_PANEL = "alarm_control_panel.test_panel"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: Any) -> None:
    """Enable custom integrations in all tests."""
    return


PANEL_ACTIONS = (
    "alarm_arm_away",
    "alarm_arm_home",
    "alarm_arm_night",
    "alarm_arm_vacation",
    "alarm_arm_custom_bypass",
    "alarm_disarm",
)


@pytest.fixture(autouse=True)
def panel_actions(hass: HomeAssistant) -> list[ServiceCall]:
    """Stand in for the alarm_control_panel actions, so AutoArm's default of using them works in tests.

    Panels that are only states are moved to the requested state, real panel entities, such as
    the manual one from the alarm_panel fixture, are asked to change as the real action would.
    Installed again when the alarm_control_panel component loads, since it registers its own actions.
    """
    calls: list[ServiceCall] = []

    async def handler(call: ServiceCall) -> None:
        calls.append(call)
        # DATA_COMPONENT is HassKey(DOMAIN), but only importable from const since HA 2026.3, use directly once py3.13 dropped
        component = hass.data.get(ALARM_PANEL_DOMAIN)
        for entity_id in cv.ensure_list(call.data["entity_id"]):
            entity = component.get_entity(entity_id) if component else None
            if entity is not None:
                await getattr(entity, f"async_{call.service}")(code=None)
            else:
                requested = call.service.replace("alarm_arm_", "armed_").replace("alarm_disarm", "disarmed")
                hass.states.async_set(entity_id, requested)

    @callback
    def install(event: Event[EventComponentLoaded] | None = None) -> None:
        if event is None or event.data["component"] == ALARM_PANEL_DOMAIN:
            for service in PANEL_ACTIONS:
                hass.services.async_register(ALARM_PANEL_DOMAIN, service, handler)

    install()
    hass.bus.async_listen(EVENT_COMPONENT_LOADED, install)
    return calls


@pytest.fixture(name="skip_notifications")
def skip_notifications_fixture() -> Generator[None, Any]:
    """Prevents HomeAssistant from attempting to create and dismiss persistent notifications.

    These calls would fail without this fixture since the persistent_notification
    integration is never loaded during a test.
    """
    with (
        patch("homeassistant.components.persistent_notification.async_create"),
        patch("homeassistant.components.persistent_notification.async_dismiss"),
    ):
        yield


@pytest.fixture
def hass_api(hass: HomeAssistant) -> HomeAssistantAPI:
    hass_api = HomeAssistantAPI(hass)
    return hass_api


class InMemoryCalendar(CalendarEntity):
    """A calendar of events, single or repeating daily, only held in memory

    Used rather than Home Assistant's local_calendar, which needs whichever version of the ical library that release of
    Home Assistant pins, and which isn't installed with the homeassistant package.
    """

    _attr_supported_features = (
        CalendarEntityFeature.CREATE_EVENT | CalendarEntityFeature.DELETE_EVENT | CalendarEntityFeature.UPDATE_EVENT
    )

    def __init__(self, name: str) -> None:
        self.entity_id = f"calendar.{name}"
        self._attr_name = name
        self._events: dict[str, list[CalendarEvent]] = {}

    @staticmethod
    def _occurrences(uid: str, event: dict[str, Any]) -> list[CalendarEvent]:
        """Each of the times an event happens, sharing a uid, as Home Assistant's calendars have them"""
        start, end, rrule = event["dtstart"], event["dtend"], event.get("rrule")
        if isinstance(start, dt.datetime):
            start, end = dt_util.as_local(start), dt_util.as_local(end)
        count = 1
        if rrule:
            daily = re.fullmatch(r"FREQ=DAILY;COUNT=(\d+)", rrule)
            assert daily, f"Only daily events with a count are supported in tests, not {rrule}"
            count = int(daily[1])
        return [
            CalendarEvent(
                start=start + dt.timedelta(days=day),
                end=end + dt.timedelta(days=day),
                summary=event.get("summary", ""),
                description=event.get("description"),
                location=event.get("location"),
                uid=uid,
                rrule=rrule,
                recurrence_id=f"{start + dt.timedelta(days=day):%Y%m%dT%H%M%S}" if rrule else None,
            )
            for day in range(count)
        ]

    def _between(self, start: dt.datetime, end: dt.datetime | None = None) -> list[CalendarEvent]:
        return sorted(
            (
                event
                for occurrences in self._events.values()
                for event in occurrences
                if event.end_datetime_local > start and (end is None or event.start_datetime_local < end)
            ),
            key=lambda event: event.start_datetime_local,
        )

    @property
    @override
    def event(self) -> CalendarEvent | None:
        return next(iter(self._between(dt_util.now())), None)

    @override
    async def async_get_events(
        self, hass: HomeAssistant, start_date: dt.datetime, end_date: dt.datetime
    ) -> list[CalendarEvent]:
        return self._between(start_date, end_date)

    @override
    async def async_create_event(self, **kwargs: Any) -> None:
        uid = str(uuid4())
        self._events[uid] = self._occurrences(uid, kwargs)
        self.async_write_ha_state()

    @override
    async def async_update_event(
        self, uid: str, event: dict[str, Any], recurrence_id: str | None = None, recurrence_range: str | None = None
    ) -> None:
        assert uid in self._events
        self._events[uid] = self._occurrences(uid, event)
        self.async_write_ha_state()

    @override
    async def async_delete_event(
        self, uid: str, recurrence_id: str | None = None, recurrence_range: str | None = None
    ) -> None:
        del self._events[uid]
        self.async_write_ha_state()


@pytest.fixture
async def local_calendar(calendar_platform: entity_platform.EntityPlatform) -> AsyncGenerator[CalendarEntity]:
    calendar = InMemoryCalendar("testing_calendar")
    await calendar_platform.async_add_entities([calendar])
    yield calendar
    # cancels its timers for events starting and ending
    await calendar.async_remove()


@pytest.fixture
async def alarm_panel(hass: HomeAssistant) -> Any:
    alarm_config: ConfigType = {
        ALARM_PANEL_DOMAIN: {"platform": "manual", CONF_NAME: "Testing", "code_arm_required": False, "arming_time": 0}
    }
    assert await async_setup_component(hass, ALARM_PANEL_DOMAIN, alarm_config)
    return alarm_config[ALARM_PANEL_DOMAIN][CONF_NAME]


@pytest.fixture
async def test_config_calendars(calendar_platform: entity_platform.EntityPlatform) -> None:
    await calendar_platform.async_add_entities([InMemoryCalendar("family_events"), InMemoryCalendar("alarm_control")])


@pytest.fixture
async def calendar_platform(hass: HomeAssistant) -> entity_platform.EntityPlatform:
    await async_setup_component(hass=hass, domain="calendar", config={})
    platforms: list[entity_platform.EntityPlatform] = entity_platform.async_get_platforms(hass, "calendar")
    if platforms:
        return platforms[0]
    raise DependencyError(["calendar"])


@pytest.fixture
def mock_armer_real_hass(hass: HomeAssistant) -> AlarmArmer:
    mocked: AlarmArmer = AsyncMock(spec=AlarmArmer)
    mocked.hass = hass
    mocked.app_health_tracker = Mock(spec=AppHealthTracker)
    # real notification text, with only the sending mocked
    mocked.notifier = Notifier(None, hass, mocked.app_health_tracker, None)
    mocked.notifier.notify = AsyncMock()  # type: ignore[method-assign]
    mocked.calendar_occupancy_override_states = DEFAULT_CALENDAR_OCCUPANCY_OVERRIDE_STATES
    mocked.occupied_defaults = {}
    return mocked


@pytest.fixture
async def autoarmer(hass: HomeAssistant) -> AsyncGenerator[AlarmArmer]:
    uut = AlarmArmer(hass, TEST_PANEL, occupancy={"entity_id": ["person.tester_bob"]})
    await uut.initialize()
    yield uut
    uut.shutdown()


@pytest.fixture
def day(hass: HomeAssistant) -> None:
    hass.states.async_set("sun.sun", "above_horizon")


@pytest.fixture
def night(hass: HomeAssistant) -> None:
    hass.states.async_set("sun.sun", "below_horizon")


@pytest.fixture
def occupied(hass: HomeAssistant) -> None:
    hass.states.async_set("person.tester_bob", "home")


@pytest.fixture
def unoccupied(hass: HomeAssistant) -> None:
    hass.states.async_set("person.tester_bob", "away")


class MockAction(BaseNotificationService):
    """A test class for notification services."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.calls: list[ServiceCall] = []

    async def async_handle(self, call: ServiceCall) -> None:
        self.calls.append(call)


@pytest.fixture
def mock_notify(hass: HomeAssistant) -> MockAction:
    mock_action: MockAction = MockAction()
    hass.services.async_register(
        "notify", "send_message", mock_action.async_handle, supports_response=SupportsResponse.NONE
    )
    hass.services.async_register(
        "notify", "supernotify", mock_action.async_handle, supports_response=SupportsResponse.NONE
    )

    return mock_action


@pytest.fixture
async def setup_autoarm(
    hass: HomeAssistant,
    mock_notify: MockAction,
) -> MockConfigEntry:
    """Set up autoarm via ConfigEntry with default test config."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Auto Arm",
        data={CONF_ALARM_PANEL: "alarm_panel.testing"},
        options={
            CONF_CALENDAR_ENTITIES: [],
            CONF_PERSON_ENTITIES: ["person.house_owner", "person.tenant"],
            CONF_OCCUPANCY_DEFAULT_DAY: "armed_home",
            CONF_OCCUPANCY_DEFAULT_NIGHT: None,
            CONF_NO_EVENT_MODE: "auto",
            CONF_USE_ALARM_SERVICE: True,
        },
    )
    entry.add_to_hass(hass)
    hass.data[YAML_DATA_KEY] = {}
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
