"""The Auto Arm integration"""

import datetime as dt
import logging
from dataclasses import dataclass
from enum import StrEnum, auto
from typing import Any

from homeassistant.components.alarm_control_panel.const import AlarmControlPanelState
from homeassistant.components.calendar import CalendarEvent
from homeassistant.const import (
    CONF_ACTION,
    CONF_ACTIONS,
    CONF_ALIAS,
    CONF_CONDITIONS,
    CONF_DELAY_TIME,
    CONF_ENTITY_ID,
    CONF_SERVICE,
    CONF_TARGET,
    STATE_HOME,
    STATE_NOT_HOME,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.util.hass_dict import HassKey

from .compat import vol

_LOGGER = logging.getLogger(__name__)

DOMAIN = "autoarm"
YAML_DATA_KEY: HassKey[ConfigType] = HassKey(f"{DOMAIN}_yaml")
SIGNAL_STATUS_UPDATED = f"{DOMAIN}_status_updated"
# fired when AutoArm acts on its own, so the logbook can show what caused its changes
EVENT_TRIGGERED = f"{DOMAIN}_triggered"

ATTR_ACTION = "action"
ATTR_RESET = "reset"
CONF_DATA = "data"
CONF_NOTIFY = "notify"
CONF_ALARM_PANEL = "alarm_panel"
CONF_ALARM_STATES = "alarm_states"

ALARM_STATES = [k.lower() for k in AlarmControlPanelState.__members__]
PUBLIC_ALARM_STATES = [s for s in ALARM_STATES if s not in ("pending", "triggered", "arming", "disarming")]
# the Frigate integration's profile select option for no profile, where cameras run on their base config
FRIGATE_NO_PROFILE = "none"

# auto is auto_sun if a sunrise or sunset trigger is active today, otherwise auto_occupancy
NO_CAL_EVENT_MODE_AUTO = "auto"
# recalculates from occupancy and day/night
NO_CAL_EVENT_MODE_AUTO_SUN = "auto_sun"
NO_CAL_EVENT_MODE_AUTO_OCCUPANCY = "auto_occupancy"
NO_CAL_EVENT_MODE_MANUAL = "manual"
NO_CAL_EVENT_OPTIONS: list[str] = [
    NO_CAL_EVENT_MODE_AUTO,
    NO_CAL_EVENT_MODE_AUTO_SUN,
    NO_CAL_EVENT_MODE_AUTO_OCCUPANCY,
    NO_CAL_EVENT_MODE_MANUAL,
    *ALARM_STATES,
]
CALENDAR_END_MODE_OPTIONS: list[str] = [
    NO_CAL_EVENT_MODE_AUTO,
    NO_CAL_EVENT_MODE_AUTO_SUN,
    NO_CAL_EVENT_MODE_AUTO_OCCUPANCY,
    NO_CAL_EVENT_MODE_MANUAL,
    *PUBLIC_ALARM_STATES,
]

TRIGGER_ON = "on"
TRIGGER_OFF = "off"
# on, except on days with a calendar event for a state that stands in for day and night arming
TRIGGER_AUTO = "auto"
SUN_TRIGGER_OPTIONS: list[str] = [TRIGGER_AUTO, TRIGGER_ON, TRIGGER_OFF]
# calendar events for these states replace day and night arming, the others run alongside it
DIURNAL_CALENDAR_STATES: list[str] = ["disarmed", "armed_home", "armed_night"]

CONF_SUPERNOTIFY = "supernotify"
CONF_SCENARIO = "scenario"
CONF_SOURCE = "source"
CONF_STATE = "state"
NOTIFY_COMMON = "common"
NOTIFY_QUIET = "quiet"
NOTIFY_NORMAL = "normal"
NOTIFY_CATEGORIES = [NOTIFY_COMMON, NOTIFY_QUIET, NOTIFY_NORMAL]

NOTIFY_DEF_SCHEMA = vol.Schema({
    vol.Optional(CONF_SERVICE): cv.service,
    vol.Optional(CONF_SUPERNOTIFY): cv.boolean,
    vol.Required(CONF_SUPERNOTIFY, default=True): cv.boolean,
    vol.Optional(CONF_TARGET): vol.All(cv.ensure_list, [str]),
    vol.Optional(CONF_SOURCE): vol.All(cv.ensure_list, [str]),
    vol.Optional(CONF_STATE): vol.All(cv.ensure_list, [vol.In(ALARM_STATES)]),
    vol.Optional(CONF_SCENARIO, default=[]): vol.All(cv.ensure_list, [str]),
    vol.Optional(CONF_DATA): dict,
})


SUPERNOTIFY_ACTION = "supernotify.notify"
SUPERNOTIFY_LEGACY_ACTION = "notify.supernotify"
SUPERNOTIFY_PRIORITIES: list[str] = ["critical", "high", "medium", "low", "minimum"]
# titles are translated when sent, from the mobile_action selector in translations json
SUPERNOTIFY_MOBILE_ACTIONS: list[dict[str, str]] = [
    {CONF_ACTION: "ALARM_PANEL_DISARM", "icon": "sfsymbols:bell.slash"},
    {CONF_ACTION: "ALARM_PANEL_RESET", "icon": "sfsymbols:bell"},
    {CONF_ACTION: "ALARM_PANEL_AWAY", "icon": "sfsymbols:airplane"},
]
MOBILE_ACTIONS: list[str] = [mobile_action[CONF_ACTION] for mobile_action in SUPERNOTIFY_MOBILE_ACTIONS]
# actions that would do nothing with the alarm already in that state
MOBILE_ACTION_STATES: dict[str, AlarmControlPanelState] = {
    "ALARM_PANEL_DISARM": AlarmControlPanelState.DISARMED,
    "ALARM_PANEL_AWAY": AlarmControlPanelState.ARMED_AWAY,
}


def _apply_notify_defaults(config: dict[str, Any]) -> dict[str, Any]:
    """Apply defaults for known notify profiles."""
    if not config:
        config = config or {}
        # backward compatible with old fixed pair profiles
        config.setdefault(NOTIFY_QUIET, {CONF_STATE: PUBLIC_ALARM_STATES})
        config.setdefault(NOTIFY_NORMAL, {CONF_STATE: PUBLIC_ALARM_STATES})
    sources: list[str] = [
        s for profile in config.values() for s in profile.get(CONF_SOURCE, []) if not profile.get(CONF_STATE)
    ]

    if NOTIFY_QUIET in config:
        if not config[NOTIFY_QUIET].get(CONF_SOURCE):
            config[NOTIFY_QUIET][CONF_SOURCE] = [
                v
                for v in [
                    ChangeSource.ALARM_PANEL,
                    ChangeSource.BUTTON,
                    ChangeSource.CALENDAR,
                    ChangeSource.TOD,
                    ChangeSource.SUNRISE,
                    ChangeSource.SUNSET,
                ]
                if v not in sources
            ]

    config.setdefault(NOTIFY_COMMON, {})
    config[NOTIFY_COMMON].setdefault(CONF_DATA, {})
    config[NOTIFY_COMMON].setdefault(CONF_SERVICE, "notify.send_message")

    if config[NOTIFY_COMMON].get(CONF_SUPERNOTIFY) is None:
        config[NOTIFY_COMMON][CONF_SUPERNOTIFY] = (
            any(config[NOTIFY_COMMON][CONF_SERVICE].endswith(v) for v in ("supernotify", "supernotifier"))
            or config[NOTIFY_COMMON][CONF_SERVICE] == SUPERNOTIFY_ACTION
        )
    if config[NOTIFY_COMMON].get(CONF_SUPERNOTIFY) and CONF_ACTIONS not in config[NOTIFY_COMMON][CONF_DATA]:
        config[NOTIFY_COMMON][CONF_DATA][CONF_ACTIONS] = SUPERNOTIFY_MOBILE_ACTIONS
    return config


NOTIFY_SCHEMA = vol.All(vol.Schema({cv.string: NOTIFY_DEF_SCHEMA}), _apply_notify_defaults)

DEFAULT_CALENDAR_MAPPINGS = {
    AlarmControlPanelState.ARMED_AWAY: "Away",
    AlarmControlPanelState.DISARMED: "Disarmed",
    AlarmControlPanelState.ARMED_HOME: "Home",
    AlarmControlPanelState.ARMED_VACATION: ["Vacation", "Holiday"],
    AlarmControlPanelState.ARMED_NIGHT: "Night",
}

# ENTRY_NOTIFICATION_ALL = "ALL"
# ENTRY_NOTIFICATION_NONE = "NONE"
# ENTRY_NOTIFICATION_MATCHED = "MATCHED"
# ENTRY_NOTIFICATION_CHOICES = (ENTRY_NOTIFICATION_ALL, ENTRY_NOTIFICATION_MATCHED, ENTRY_NOTIFICATION_NONE)

CONF_CALENDAR_CONTROL = "calendar_control"
CONF_CALENDARS = "calendars"
CONF_CALENDAR_POLL_INTERVAL = "poll_interval"
CONF_CALENDAR_CONFIRM = "confirm_changes"
CONF_CALENDAR_ARM_ONLY = "arm_only"
# all an arm-only calendar can set, as none of these lower protection, whatever the state before
ARM_ONLY_STATES: list[str] = ["armed_away", "armed_vacation"]
CONF_CALENDAR_EVENT_STATES = "state_patterns"
CONF_CALENDAR_NO_EVENT = "no_event_mode"
CONF_CALENDAR_ARMED_END = "armed_end_mode"
CONF_CALENDAR_DISARMED_END = "disarmed_end_mode"
CONF_CALENDAR_ENTRY_NOTIFICATIONS = "entry_notifications"
CONF_CALENDAR_REMINDER_NOTIFICATIONS = "reminders"
CONF_CALENDAR_NOTIFY_GRACE = "notify_grace_period"
DEFAULT_CALENDAR_NOTIFY_GRACE = dt.timedelta(seconds=60)

CALENDAR_SCHEMA = vol.Schema({
    vol.Required(CONF_ENTITY_ID): cv.entity_id,
    vol.Optional(CONF_ALIAS): cv.string,
    vol.Optional(CONF_CALENDAR_POLL_INTERVAL, default=15): cv.positive_int,
    # vol.Optional(CONF_CALENDAR_ENTRY_NOTIFICATIONS): vol.In(ENTRY_NOTIFICATION_CHOICES),
    # vol.Optional(CONF_CALENDAR_REMINDER_NOTIFICATIONS, default={}): {
    #     vol.In(ALARM_STATES): vol.All(cv.ensure_list, [cv.time_period])},
    vol.Optional(CONF_CALENDAR_EVENT_STATES, default=DEFAULT_CALENDAR_MAPPINGS): {
        vol.In(ALARM_STATES): vol.All(cv.ensure_list, [cv.is_regex])
    },
})
CALENDAR_CONTROL_SCHEMA = vol.Schema({
    vol.Optional(CONF_CALENDAR_NO_EVENT, default=NO_CAL_EVENT_MODE_AUTO): vol.All(
        vol.Lower, vol.In(NO_CAL_EVENT_OPTIONS)
    ),
    # override no_event_mode for events of one kind ending
    vol.Optional(CONF_CALENDAR_ARMED_END): vol.All(vol.Lower, vol.In(NO_CAL_EVENT_OPTIONS)),
    vol.Optional(CONF_CALENDAR_DISARMED_END): vol.All(vol.Lower, vol.In(NO_CAL_EVENT_OPTIONS)),
    vol.Optional(CONF_CALENDARS, default=[]): vol.All(cv.ensure_list, [CALENDAR_SCHEMA]),
    vol.Optional(CONF_CALENDAR_NOTIFY_GRACE, default=DEFAULT_CALENDAR_NOTIFY_GRACE): vol.All(
        cv.time_period, cv.positive_timedelta
    ),
})

CONF_TRANSITIONS = "transitions"
TRANSITION_SCHEMA = vol.Schema({
    vol.Optional(CONF_ALIAS): cv.string,
    vol.Required(CONF_CONDITIONS): cv.CONDITIONS_SCHEMA,
})

CONF_BUTTONS = "buttons"
BUTTON_OPTIONS = [ATTR_RESET, *ALARM_STATES]
BUTTON_SCHEMA = vol.Schema({
    vol.Optional(CONF_ALIAS): cv.string,
    vol.Optional(CONF_DELAY_TIME): vol.All(cv.time_period, cv.positive_timedelta),
    vol.Required(CONF_ENTITY_ID): vol.All(cv.ensure_list, [cv.entity_id]),
})

CONF_RATE_LIMIT = "rate_limit"
CONF_RATE_LIMIT_CALLS = "max_calls"
CONF_RATE_LIMIT_PERIOD = "period"
RATE_LIMIT_SCHEMA = vol.Schema({
    vol.Optional(CONF_RATE_LIMIT_PERIOD): vol.All(cv.time_period, cv.positive_timedelta),
    vol.Optional(CONF_RATE_LIMIT_CALLS): cv.positive_int,
})

CONF_OCCUPANCY = "occupancy"
CONF_DAY = "day"
CONF_NIGHT = "night"
CONF_OCCUPANCY_DEFAULT = "default_state"
OCCUPANCY_SCHEMA = vol.Schema({
    vol.Optional(CONF_ENTITY_ID): vol.All(cv.ensure_list, [cv.entity_id]),
    vol.Optional(CONF_OCCUPANCY_DEFAULT): {vol.In([CONF_DAY, CONF_NIGHT]): vol.In(ALARM_STATES)},
    vol.Optional(CONF_DELAY_TIME): {
        vol.In([STATE_HOME, STATE_NOT_HOME]): vol.All(cv.time_period, cv.positive_timedelta)
    },
})

CONF_DIURNAL = "diurnal"
CONF_SUNRISE = "sunrise"
CONF_SUNSET = "sunset"
CONF_EARLIEST = "earliest"
CONF_LATEST = "latest"

DIURNAL_TIME_SCHEMA = vol.Schema({
    vol.Optional(CONF_EARLIEST): cv.time,
    vol.Optional(CONF_LATEST): cv.time,
})

CONFIG_SCHEMA = vol.Schema(
    {
        DOMAIN: vol.Schema({
            vol.Optional(CONF_ALARM_PANEL): vol.Schema({
                vol.Optional(CONF_ALIAS): cv.string,
                vol.Required(CONF_ENTITY_ID): cv.entity_id,
            }),
            vol.Optional(CONF_DIURNAL): vol.Schema({
                vol.Optional(CONF_SUNRISE): DIURNAL_TIME_SCHEMA,
                vol.Optional(CONF_SUNSET): DIURNAL_TIME_SCHEMA,
            }),
            vol.Optional(CONF_TRANSITIONS): {vol.In(ALARM_STATES): TRANSITION_SCHEMA},
            vol.Optional(CONF_CALENDAR_CONTROL): CALENDAR_CONTROL_SCHEMA,
            vol.Optional(CONF_BUTTONS): {vol.In(BUTTON_OPTIONS): BUTTON_SCHEMA},
            vol.Optional(CONF_OCCUPANCY): OCCUPANCY_SCHEMA,
            # deprecated, replaced by the Supernotify integration in the options, to be removed with Home Assistant 2027.4
            vol.Optional(CONF_NOTIFY): NOTIFY_SCHEMA,
            vol.Optional(CONF_RATE_LIMIT): RATE_LIMIT_SCHEMA,
        })
    },
    extra=vol.ALLOW_EXTRA,  # validation fails without this by trying to include all of HASS config
)

# The occupied state for the night is for the evening before bedtime, with another for after bedtime,
# and if nothing is going to set armed night for a bedtime then the night is armed night
NIGHT_STATE_TEMPLATE = (
    "{% set night_state = 'armed_night' if not autoarm.programmed_bedtime else"
    " (autoarm.occupied_after_bedtime_state if autoarm.after_bedtime else autoarm.occupied_nighttime_state) %}"
)
DEFAULT_TRANSITIONS: dict[str, str | list[str]] = {
    "disarmed": [
        "{{ autoarm.computed and autoarm.occupied}}",
        (
            NIGHT_STATE_TEMPLATE + "{{ (autoarm.day and autoarm.occupied_daytime_state == 'disarmed') or"
            " (autoarm.night and night_state == 'disarmed') }}"
        ),
    ],
    "armed_home": [
        "{{ autoarm.computed }}",
        (
            NIGHT_STATE_TEMPLATE
            + "{{ (autoarm.day and autoarm.occupied and autoarm.occupied_daytime_state == 'armed_home') or"
            " ( autoarm.night and autoarm.occupied and night_state == 'armed_home' ) or"
            " ( autoarm.day and autoarm.occupied is none ) }}"
        ),
    ],
    "armed_night": [
        "{{ autoarm.computed }}",
        (
            NIGHT_STATE_TEMPLATE + "{{ ( autoarm.night and autoarm.occupied and night_state == 'armed_night' ) or "
            " ( autoarm.night and autoarm.occupied is none )}}"
        ),
    ],
    "armed_away": "{{ autoarm.computed and not autoarm.occupied and autoarm.occupied is not none}}",
    "armed_vacation": "{{ autoarm.vacation }}",
}


@dataclass
class ConditionVariables:
    """Field with sub-fields added to the template context of Transition Conditions"""

    occupied: bool | None
    unoccupied: bool | None
    night: bool
    state: AlarmControlPanelState
    occupied_defaults: dict[str, AlarmControlPanelState]
    calendar_event: CalendarEvent | None = None
    at_home: list[str] | None = None
    not_home: list[str] | None = None
    # a bedtime sensor is on, or an armed night calendar event is live
    bedtime: bool = False
    # bedtime has ended since the sun last set
    after_bedtime: bool = False
    # there is a bedtime sensor, or a calendar event today, to set armed night
    programmed_bedtime: bool = True
    occupied_after_bedtime: AlarmControlPanelState = AlarmControlPanelState.ARMED_HOME

    def as_dict(self) -> ConfigType:
        """Generate the field to be exposed in the context, stringifying alarm states"""
        return {
            "daytime": not self.night,
            "occupied": self.occupied,
            "at_home": self.at_home or [],
            "not_home": self.not_home or [],
            "vacation": self.state == AlarmControlPanelState.ARMED_VACATION,
            "night": self.night,
            "day": not self.night,
            "bedtime": self.bedtime,
            "after_bedtime": self.after_bedtime,
            "programmed_bedtime": self.programmed_bedtime,
            "bypass": self.state == AlarmControlPanelState.ARMED_CUSTOM_BYPASS,
            "manual": self.state in (AlarmControlPanelState.ARMED_VACATION, AlarmControlPanelState.ARMED_CUSTOM_BYPASS),
            "calendar_event": self.calendar_event,
            "state": str(self.state),
            "occupied_daytime_state": str(self.occupied_defaults.get(CONF_DAY, AlarmControlPanelState.DISARMED)),
            "occupied_nighttime_state": str(self.occupied_defaults.get(CONF_NIGHT, AlarmControlPanelState.ARMED_NIGHT)),
            "occupied_after_bedtime_state": str(self.occupied_after_bedtime),
            "disarmed": self.state == AlarmControlPanelState.DISARMED,
            "computed": not self.calendar_event
            and self.state not in (AlarmControlPanelState.ARMED_VACATION, AlarmControlPanelState.ARMED_CUSTOM_BYPASS),
        }


class ChangeSource(StrEnum):
    """Enumeration of all the known ways to trigger a state change"""

    CALENDAR = auto()
    TOD = auto()
    MOBILE = auto()
    OCCUPANCY = auto()
    ALARM_PANEL = auto()
    BUTTON = auto()
    ACTION = auto()
    SUNRISE = auto()
    SUNSET = auto()
    ZOMBIFICATION = auto()
    VOICE = auto()
    STARTUP = auto()
    UNKNOWN = auto()


# the kinds of change that can each be given their own Supernotify priority in the options
NOTIFY_PRIORITY_SOURCES: dict[str, list[ChangeSource]] = {
    "scheduled": [ChangeSource.TOD, ChangeSource.CALENDAR, ChangeSource.SUNRISE, ChangeSource.SUNSET],
    "occupancy": [ChangeSource.OCCUPANCY],
    "manual": [ChangeSource.ALARM_PANEL, ChangeSource.BUTTON, ChangeSource.MOBILE, ChangeSource.VOICE],
}
NOTIFY_PRIORITY_DEFAULTS: dict[str, str] = {"scheduled": "low", "occupancy": "medium", "manual": "medium"}
