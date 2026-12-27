import asyncio
import datetime as dt
import json
import logging
import re
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any, cast

import homeassistant.util.dt as dt_util
from homeassistant.components.alarm_control_panel import CONF_DEFAULT_CODE
from homeassistant.components.alarm_control_panel.const import DOMAIN as ALARM_PANEL_DOMAIN
from homeassistant.components.alarm_control_panel.const import (
    AlarmControlPanelEntityStateAttribute,
    AlarmControlPanelState,
)
from homeassistant.components.calendar.const import DOMAIN as CALENDAR_DOMAIN
from homeassistant.components.sun.const import STATE_BELOW_HORIZON
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import (
    ATTR_CODE,
    ATTR_CODE_FORMAT,
    ATTR_ENTITY_ID,
    CONF_CONDITIONS,
    CONF_DELAY_TIME,
    CONF_ENTITY_ID,
    CONF_SERVICE,
    EVENT_HOMEASSISTANT_STOP,
    SERVICE_RELOAD,
    STATE_HOME,
    STATE_NOT_HOME,
    STATE_OFF,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import (
    Context,
    Event,
    EventStateChangedData,
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    State,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ConditionError, ConfigEntryNotReady, HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_platform
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_point_in_time,
    async_track_state_change_event,
    async_track_sunrise,
    async_track_sunset,
    async_track_time_change,
)
from homeassistant.helpers.reload import (
    async_integration_yaml_config,
)
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.sun import is_up
from homeassistant.helpers.typing import ConfigType

from custom_components.autoarm.hass_api import HomeAssistantAPI
from custom_components.autoarm.notifier import Notifier

from .calendar_events import TrackedCalendar, TrackedCalendarEvent
from .compat import vol
from .config_flow import (
    BUTTON_USES,
    CONF_CALENDAR_ARM_ONLY_ENTITIES,
    CONF_CALENDAR_ARMED_END_MODE,
    CONF_CALENDAR_CONFIRM_CHANGES,
    CONF_CALENDAR_DISARMED_END_MODE,
    CONF_CALENDAR_ENTITIES,
    CONF_CALENDAR_MATCH_RULES,
    CONF_CALENDAR_NOTIFY_GRACE_SECONDS,
    CONF_CALENDAR_OCCUPANCY_ENDS_AWAY,
    CONF_CALENDAR_OCCUPANCY_OVERRIDE_STATES,
    CONF_CALENDAR_POLL_MINUTES,
    CONF_FRIGATE_ENABLED,
    CONF_FRIGATE_PROFILE_ENTITY,
    CONF_MOBILE_ACTION_USERS,
    CONF_NO_EVENT_MODE,
    CONF_NOTIFY_ACTION,
    CONF_NOTIFY_CUSTOM_TARGET,
    CONF_NOTIFY_DATA,
    CONF_NOTIFY_DELIVERIES,
    CONF_NOTIFY_ENABLED,
    CONF_NOTIFY_TARGET,
    CONF_NOTIFY_TARGETS,
    CONF_OCCUPANCY_DEFAULT_AFTER_BEDTIME,
    CONF_OCCUPANCY_DEFAULT_DAY,
    CONF_OCCUPANCY_DEFAULT_NIGHT,
    CONF_OCCUPIED_DELAY,
    CONF_OCCUPIED_TRIGGER,
    CONF_PANEL_CODE,
    CONF_PERSON_ENTITIES,
    CONF_RATE_LIMIT_MAX_CALLS,
    CONF_RATE_LIMIT_SECONDS,
    CONF_RULE_CALENDAR,
    CONF_RULE_PATTERNS,
    CONF_RULE_STATE,
    CONF_SENTENCE_ARM,
    CONF_SENTENCE_DISARM,
    CONF_STATE_ACTION,
    CONF_SUNRISE_EARLIEST,
    CONF_SUNRISE_LATEST,
    CONF_SUNRISE_TRIGGER,
    CONF_SUNSET_EARLIEST,
    CONF_SUNSET_LATEST,
    CONF_SUNSET_TRIGGER,
    CONF_UNOCCUPIED_DELAY,
    CONF_UNOCCUPIED_TRIGGER,
    CONF_USE_ALARM_SERVICE,
    DEFAULT_CALENDAR_OCCUPANCY_OVERRIDE_STATES,
    DEFAULT_CALENDAR_POLL_MINUTES,
    DEFAULT_NOTIFY_ACTION,
    DEFAULT_OCCUPANCY_DELAYS,
    DEFAULT_RATE_LIMIT_MAX_CALLS,
    DEFAULT_RATE_LIMIT_SECONDS,
    FRIGATE_PROFILE_OPTIONS,
    TIME_OF_DAY_OPTIONS,
    button_delay_option,
    button_option,
    notify_priority_option,
)
from .const import (
    ATTR_RESET,
    CONF_ALARM_PANEL,
    CONF_BUTTONS,
    CONF_CALENDAR_ARM_ONLY,
    CONF_CALENDAR_ARMED_END,
    CONF_CALENDAR_CONFIRM,
    CONF_CALENDAR_CONTROL,
    CONF_CALENDAR_DISARMED_END,
    CONF_CALENDAR_EVENT_STATES,
    CONF_CALENDAR_NO_EVENT,
    CONF_CALENDAR_NOTIFY_GRACE,
    CONF_CALENDAR_POLL_INTERVAL,
    CONF_CALENDARS,
    CONF_DAY,
    CONF_DIURNAL,
    CONF_EARLIEST,
    CONF_LATEST,
    CONF_NIGHT,
    CONF_NOTIFY,
    CONF_OCCUPANCY,
    CONF_OCCUPANCY_DEFAULT,
    CONF_RATE_LIMIT,
    CONF_RATE_LIMIT_CALLS,
    CONF_RATE_LIMIT_PERIOD,
    CONF_SUNRISE,
    CONF_SUNSET,
    CONF_TRANSITIONS,
    CONFIG_SCHEMA,
    DEFAULT_CALENDAR_NOTIFY_GRACE,
    DEFAULT_TRANSITIONS,
    DIURNAL_CALENDAR_STATES,
    DOMAIN,
    FRIGATE_NO_PROFILE,
    MOBILE_ACTIONS,
    NO_CAL_EVENT_MODE_AUTO,
    NO_CAL_EVENT_MODE_AUTO_OCCUPANCY,
    NO_CAL_EVENT_MODE_AUTO_SUN,
    NO_CAL_EVENT_MODE_MANUAL,
    NOTIFY_COMMON,
    NOTIFY_PRIORITY_DEFAULTS,
    NOTIFY_SCHEMA,
    PUBLIC_ALARM_STATES,
    SIGNAL_STATUS_UPDATED,
    TRIGGER_AUTO,
    TRIGGER_OFF,
    YAML_DATA_KEY,
    ChangeSource,
    ConditionVariables,
)
from .crypto import async_decrypt
from .dashboard import async_setup_dashboard
from .frigate import async_track_frigate_profile, frigate_profile_selects
from .helpers import (
    AppHealthTracker,
    ExtendedExtendedJSONEncoder,
    Limiter,
    alarm_state_as_enum,
    child_context,
    deobjectify,
    safe_state,
)
from .next_change import predict_next_change
from .sentences import async_register_sentences
from .state_action import async_track_state_action
from .time_of_day import TrackedTimeOfDay, longest_gap

if TYPE_CHECKING:
    from collections.abc import Mapping

    from homeassistant.helpers.condition import ConditionsChecker

    ConditionCheckerType = ConditionsChecker

_LOGGER = logging.getLogger(__name__)

OVERRIDE_STATES = (AlarmControlPanelState.ARMED_VACATION, AlarmControlPanelState.ARMED_CUSTOM_BYPASS)
EPHEMERAL_STATES = (
    AlarmControlPanelState.PENDING,
    AlarmControlPanelState.ARMING,
    AlarmControlPanelState.DISARMING,
    AlarmControlPanelState.TRIGGERED,
)
ZOMBIE_STATES = ("unknown", "unavailable")
PANEL_CODE_ISSUE = "panel_code_required"
BEDTIME_GAP_ISSUE = "bedtime_schedule_gap"
BEDTIME_GAP_URL = "https://autoarm.rhizomatics.org.uk/automated_arming/#schedules"
# longer than this without a bedtime is likely to be a night missed, though may suit shift work
MAX_BEDTIME_GAP = dt.timedelta(hours=24)
YAML_NOTIFY_ISSUE = "yaml_notify_deprecated"
# options holding the seconds to wait after a person changes to each state
OCCUPANCY_DELAY_OPTIONS = {STATE_HOME: CONF_OCCUPIED_DELAY, STATE_NOT_HOME: CONF_UNOCCUPIED_DELAY}
NS_MOBILE_ACTIONS = "mobile_actions"
PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR, Platform.SWITCH]


# Map alarm states to alarm_control_panel service names.
# Using the standard service ensures integrations like Alarmo propagate
# arm commands to child areas (the master entity's async_alarm_arm_* method
# is called, which triggers internal area arm logic).
_STATE_TO_ALARM_SERVICE: dict[AlarmControlPanelState, str] = {
    AlarmControlPanelState.ARMED_AWAY: "alarm_arm_away",
    AlarmControlPanelState.ARMED_HOME: "alarm_arm_home",
    AlarmControlPanelState.ARMED_NIGHT: "alarm_arm_night",
    AlarmControlPanelState.ARMED_VACATION: "alarm_arm_vacation",
    AlarmControlPanelState.ARMED_CUSTOM_BYPASS: "alarm_arm_custom_bypass",
    AlarmControlPanelState.DISARMED: "alarm_disarm",
}


type AutoArmConfigEntry = ConfigEntry["AlarmArmer"]


@callback
def _check_yaml_notify_deprecated(hass: HomeAssistant, yaml_config: ConfigType) -> None:
    """The YAML notify section still works, but is replaced by the Supernotify integration in the options"""
    if CONF_NOTIFY in yaml_config:
        _LOGGER.warning(
            "AUTOARM The notify section of the YAML configuration is deprecated, replaced by deeper Supernotify"
            " integration in the options, and will be removed when Home Assistant 2027.4 is released"
        )
        ir.async_create_issue(
            hass,
            DOMAIN,
            YAML_NOTIFY_ISSUE,
            breaks_in_ha_version="2027.4.0",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=YAML_NOTIFY_ISSUE,
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, YAML_NOTIFY_ISSUE)


async def async_setup(
    hass: HomeAssistant,
    config: ConfigType,
) -> bool:
    _ = CONFIG_SCHEMA
    await async_setup_dashboard(hass)
    yaml_config: ConfigType = config.get(DOMAIN, {})
    if yaml_config or YAML_DATA_KEY not in hass.data:
        hass.data[YAML_DATA_KEY] = yaml_config
    _check_yaml_notify_deprecated(hass, yaml_config)

    has_alarm_panel = CONF_ALARM_PANEL in yaml_config
    existing_entries = hass.config_entries.async_entries(DOMAIN)

    if has_alarm_panel and not existing_entries:
        _LOGGER.info("AUTOARM Triggering import of YAML configuration to ConfigEntry")
        hass.async_create_task(
            hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_IMPORT}, data=yaml_config)
        )
    elif has_alarm_panel and existing_entries:
        _LOGGER.warning("AUTOARM YAML core config present but ConfigEntry already exists; ignoring YAML core settings")
        ir.async_create_issue(
            hass,
            DOMAIN,
            "yaml_core_config_deprecated",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="yaml_core_config_deprecated",
        )

    async def reload_service_handler(service_call: ServiceCall) -> None:
        """Reload yaml entities."""
        _LOGGER.info(
            "AUTOARM Reloading %s.%s component, data %s", service_call.domain, service_call.service, service_call.data
        )
        try:
            fresh_config = await async_integration_yaml_config(hass, DOMAIN)
        except HomeAssistantError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="reload_failed", translation_placeholders={"error": str(err)}
            ) from err
        if fresh_config is not None and DOMAIN in fresh_config:
            hass.data[YAML_DATA_KEY] = fresh_config[DOMAIN]
        else:
            hass.data[YAML_DATA_KEY] = {}
        _check_yaml_notify_deprecated(hass, hass.data[YAML_DATA_KEY])
        entries = hass.config_entries.async_entries(DOMAIN)
        for entry in entries:
            await hass.config_entries.async_reload(entry.entry_id)

    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_RELOAD,
        reload_service_handler,
    )

    def supplemental_action_enquire_configuration(_call: ServiceCall) -> ConfigType:
        entries = hass.config_entries.async_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_set_up")
        entry = entries[0]
        stashed_yaml = hass.data.get(YAML_DATA_KEY, {})
        data: ConfigType = {
            CONF_ALARM_PANEL: entry.data.get(CONF_ALARM_PANEL),
            CONF_DIURNAL: {
                CONF_SUNRISE: {
                    CONF_EARLIEST: entry.options.get(CONF_SUNRISE_EARLIEST),
                    CONF_LATEST: entry.options.get(CONF_SUNRISE_LATEST),
                },
                CONF_SUNSET: {
                    CONF_EARLIEST: entry.options.get(CONF_SUNSET_EARLIEST),
                    CONF_LATEST: entry.options.get(CONF_SUNSET_LATEST),
                },
            },
            CONF_CALENDAR_CONTROL: stashed_yaml.get(CONF_CALENDAR_CONTROL),
            CONF_BUTTONS: stashed_yaml.get(CONF_BUTTONS, {}),
            CONF_OCCUPANCY: {
                CONF_ENTITY_ID: entry.options.get(CONF_PERSON_ENTITIES, []),
                CONF_OCCUPANCY_DEFAULT: {
                    CONF_DAY: entry.options.get(CONF_OCCUPANCY_DEFAULT_DAY, "armed_home"),
                },
            },
            CONF_NOTIFY: {
                CONF_SERVICE: entry.options.get(CONF_NOTIFY_ACTION)
                or stashed_yaml.get(CONF_NOTIFY, {}).get(NOTIFY_COMMON, {}).get(CONF_SERVICE, DEFAULT_NOTIFY_ACTION),
                "targets": entry.options.get(CONF_NOTIFY_TARGETS, []),
                "data": entry.options.get(CONF_NOTIFY_DATA, {}),
                "profiles": stashed_yaml.get(CONF_NOTIFY, {}),
                "enabled": entry.options.get(CONF_NOTIFY_ENABLED, True),
            },
            CONF_RATE_LIMIT: _rate_limit_from_options(entry.options),
        }
        try:
            jsonized: str = json.dumps(obj=data, cls=ExtendedExtendedJSONEncoder)
            return cast("dict[str,Any]", json.loads(jsonized))
        except Exception as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="configuration_unavailable",
                translation_placeholders={"error": str(err)},
            ) from err

    # admin only, as the configuration has notification targets, such as phone numbers and email addresses
    async_register_admin_service(
        hass,
        DOMAIN,
        "enquire_configuration",
        supplemental_action_enquire_configuration,
        supports_response=SupportsResponse.ONLY,
    )

    async def reset_service(call: ServiceCall) -> ServiceResponse:
        entries: list[AutoArmConfigEntry] = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")
        armer = entries[0].runtime_data
        new_state = await armer.reset_armed_state(
            intervention=armer.record_intervention(source=ChangeSource.ACTION, state=None, context=call.context),
            context=call.context,
        )
        return {"change": new_state or "NO_CHANGE"}

    hass.services.async_register(
        DOMAIN,
        "reset_state",
        reset_service,
        supports_response=SupportsResponse.OPTIONAL,
    )

    return True


async def async_setup_entry(hass: HomeAssistant, entry: AutoArmConfigEntry) -> bool:
    """Set up Auto Arm from a config entry."""
    yaml_config: ConfigType = hass.data.get(YAML_DATA_KEY, {})
    _migrate_yaml_buttons(hass, entry, yaml_config)
    _migrate_yaml_delays_and_rate_limit(hass, entry, yaml_config)
    _migrate_yaml_calendar_control(hass, entry, yaml_config)
    try:
        panel_code: str | None = None
        if stored_code := entry.options.get(CONF_PANEL_CODE):
            panel_code = await async_decrypt(hass, stored_code)
        armer = _build_armer_from_entry(hass, entry, yaml_config, panel_code)
    except Exception as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key="setup_failed", translation_placeholders={"error": str(err)}
        ) from err
    entry.runtime_data = armer
    try:
        await armer.initialize()
    except Exception as err:
        # remove listeners set up before the failure, so the retry doesn't leave duplicates behind
        armer.shutdown()
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key="setup_failed", translation_placeholders={"error": str(err)}
        ) from err
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if remove_sentences := await async_register_sentences(
        hass,
        armer,
        arm=entry.options.get(CONF_SENTENCE_ARM, True),
        disarm=entry.options.get(CONF_SENTENCE_DISARM, False),
    ):
        entry.async_on_unload(remove_sentences)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: AutoArmConfigEntry) -> bool:
    """Migrate options from older config entry versions."""
    if entry.version > 1:
        return False
    if entry.minor_version < 2:
        options = dict(entry.options)
        no_event_mode = options.pop(CONF_NO_EVENT_MODE, NO_CAL_EVENT_MODE_AUTO)
        options.setdefault(CONF_CALENDAR_ARMED_END_MODE, no_event_mode)
        options.setdefault(CONF_CALENDAR_DISARMED_END_MODE, no_event_mode)
        hass.config_entries.async_update_entry(entry, options=options, minor_version=2)
        _LOGGER.info("AUTOARM Migrated config entry to 1.2, calendar end modes from %s", no_event_mode)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AutoArmConfigEntry) -> bool:
    """Unload Auto Arm config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    entry.runtime_data.shutdown()
    return unload_ok


async def _async_update_listener(hass: HomeAssistant, entry: AutoArmConfigEntry) -> None:
    """Handle options update by reloading the entry."""
    await hass.config_entries.async_reload(entry.entry_id)


def _build_armer_from_entry(
    hass: HomeAssistant, entry: AutoArmConfigEntry, yaml_config: ConfigType, panel_code: str | None = None
) -> AlarmArmer:
    """Build an AlarmArmer instance from ConfigEntry data/options merged with YAML."""
    migrate(hass)

    alarm_panel: str = entry.data[CONF_ALARM_PANEL]
    person_entities: list[str] = entry.options.get(CONF_PERSON_ENTITIES, [])
    calendar_entities: list[str] = entry.options.get(CONF_CALENDAR_ENTITIES, [])
    occupancy_default_day: str = entry.options.get(CONF_OCCUPANCY_DEFAULT_DAY, "disarmed")
    occupancy_default_night: str | None = entry.options.get(CONF_OCCUPANCY_DEFAULT_NIGHT, "armed_night")
    # entries are migrated off no_event_mode, but entries built directly, as in tests, may still carry it
    no_event_mode: str = entry.options.get(CONF_NO_EVENT_MODE, NO_CAL_EVENT_MODE_AUTO)

    # Build occupancy config
    occupancy_defaults: dict[str, str] = {CONF_DAY: occupancy_default_day}
    if occupancy_default_night:
        occupancy_defaults[CONF_NIGHT] = occupancy_default_night
    occupancy: ConfigType = {
        CONF_ENTITY_ID: person_entities,
        CONF_OCCUPANCY_DEFAULT: occupancy_defaults,
    }
    occupancy[CONF_DELAY_TIME] = {
        person_state: dt.timedelta(seconds=seconds)
        for person_state, option in OCCUPANCY_DELAY_OPTIONS.items()
        if (seconds := entry.options.get(option, DEFAULT_OCCUPANCY_DELAYS[option]))
    }

    # Build calendar config
    calendar_list: list[ConfigType] = [
        {
            CONF_ENTITY_ID: cal_entity_id,
            CONF_CALENDAR_POLL_INTERVAL: int(
                entry.options.get(CONF_CALENDAR_POLL_MINUTES, DEFAULT_CALENDAR_POLL_MINUTES)
            ),
            CONF_CALENDAR_EVENT_STATES: _calendar_state_patterns(entry.options, cal_entity_id),
            CONF_CALENDAR_CONFIRM: entry.options.get(CONF_CALENDAR_CONFIRM_CHANGES, True),
            CONF_CALENDAR_ARM_ONLY: cal_entity_id in entry.options.get(CONF_CALENDAR_ARM_ONLY_ENTITIES, []),
        }
        for cal_entity_id in calendar_entities
    ]

    time_of_day: dict[str, list[str]] = {
        state: entry.options.get(option, []) for option, state in TIME_OF_DAY_OPTIONS.items()
    }

    calendar_config: ConfigType = {}
    # Times of the Day sensors and Schedules share the calendar end modes
    if calendar_list or any(time_of_day.values()):
        calendar_config = {
            CONF_CALENDAR_ARMED_END: entry.options.get(CONF_CALENDAR_ARMED_END_MODE, no_event_mode),
            CONF_CALENDAR_DISARMED_END: entry.options.get(CONF_CALENDAR_DISARMED_END_MODE, no_event_mode),
            CONF_CALENDARS: calendar_list,
            CONF_CALENDAR_NOTIFY_GRACE: dt.timedelta(seconds=entry.options[CONF_CALENDAR_NOTIFY_GRACE_SECONDS])
            if CONF_CALENDAR_NOTIFY_GRACE_SECONDS in entry.options
            else DEFAULT_CALENDAR_NOTIFY_GRACE,
        }

    # Build notify config: service from options overrides YAML when explicitly set
    notify_profiles = yaml_config.get(CONF_NOTIFY) or NOTIFY_SCHEMA({})

    # Build diurnal cutoffs: options take priority, YAML is fallback
    yaml_diurnal = yaml_config.get(CONF_DIURNAL, {}) or {}
    yaml_sunrise = yaml_diurnal.get(CONF_SUNRISE, {}) or {}
    yaml_sunset = yaml_diurnal.get(CONF_SUNSET, {}) or {}

    def _parse_time(option_key: str, yaml_fallback: dt.time | None) -> dt.time | None:
        val = entry.options.get(option_key)
        if val is not None:
            return cv.time(val) if isinstance(val, str) else val
        return cv.time(yaml_fallback) if isinstance(yaml_fallback, str) else yaml_fallback

    return AlarmArmer(
        hass,
        alarm_panel=alarm_panel,
        sunrise_earliest=_parse_time(CONF_SUNRISE_EARLIEST, yaml_sunrise.get(CONF_EARLIEST)),
        sunrise_latest=_parse_time(CONF_SUNRISE_LATEST, yaml_sunrise.get(CONF_LATEST)),
        sunset_earliest=_parse_time(CONF_SUNSET_EARLIEST, yaml_sunset.get(CONF_EARLIEST)),
        sunset_latest=_parse_time(CONF_SUNSET_LATEST, yaml_sunset.get(CONF_LATEST)),
        sunrise_trigger=entry.options.get(CONF_SUNRISE_TRIGGER, TRIGGER_AUTO),
        sunset_trigger=entry.options.get(CONF_SUNSET_TRIGGER, TRIGGER_AUTO),
        occupied_after_bedtime=entry.options.get(CONF_OCCUPANCY_DEFAULT_AFTER_BEDTIME, "armed_home"),
        occupied_trigger=entry.options.get(CONF_OCCUPIED_TRIGGER, True),
        unoccupied_trigger=entry.options.get(CONF_UNOCCUPIED_TRIGGER, True),
        buttons=_buttons_from_options(entry.options),
        occupancy=occupancy,
        notify_profiles=notify_profiles,
        notify_enabled=entry.options.get(CONF_NOTIFY_ENABLED, False),
        notify_action=entry.options.get(CONF_NOTIFY_ACTION),
        notify_targets=entry.options.get(CONF_NOTIFY_TARGETS, []),
        notify_target=entry.options.get(CONF_NOTIFY_TARGET),
        notify_custom_target=entry.options.get(CONF_NOTIFY_CUSTOM_TARGET),
        notify_deliveries=entry.options.get(CONF_NOTIFY_DELIVERIES),
        notify_priorities={
            kind: entry.options.get(notify_priority_option(kind), default)
            for kind, default in NOTIFY_PRIORITY_DEFAULTS.items()
        },
        notify_data=entry.options.get(CONF_NOTIFY_DATA, {}),
        rate_limit=_rate_limit_from_options(entry.options),
        calendar_config=calendar_config,
        time_of_day=time_of_day,
        transitions=yaml_config.get(CONF_TRANSITIONS),
        calendar_occupancy_override_states=entry.options.get(
            CONF_CALENDAR_OCCUPANCY_OVERRIDE_STATES, DEFAULT_CALENDAR_OCCUPANCY_OVERRIDE_STATES
        ),
        calendar_occupancy_ends_away=entry.options.get(CONF_CALENDAR_OCCUPANCY_ENDS_AWAY, True),
        # entries from before the option existed keep setting the state directly
        use_alarm_service=entry.options.get(CONF_USE_ALARM_SERVICE, False),
        panel_code=panel_code,
        frigate_profile_entity=_frigate_profile_entity(hass, entry.options),
        # states never saved in the options are left out, to be matched by name
        frigate_profiles={
            state: entry.options[option] or FRIGATE_NO_PROFILE
            for option, state in FRIGATE_PROFILE_OPTIONS.items()
            if option in entry.options
        },
        state_action=entry.options.get(CONF_STATE_ACTION),
        mobile_action_users=entry.options.get(CONF_MOBILE_ACTION_USERS),
    )


def _frigate_profile_entity(hass: HomeAssistant, options: Mapping[str, Any]) -> str | None:
    """The profile select chosen in the options, or else Frigate's own, when Frigate profiles are on"""
    if not options.get(CONF_FRIGATE_ENABLED):
        return None
    if selected := options.get(CONF_FRIGATE_PROFILE_ENTITY):
        return cast("str", selected)
    selects = frigate_profile_selects(hass)
    if not selects:
        _LOGGER.warning("AUTOARM Frigate profiles on, but no Frigate profile select found")
        return None
    if len(selects) > 1:
        _LOGGER.warning(
            "AUTOARM Using Frigate profile select %s, choose another in the options from %s", selects[0], selects
        )
    return selects[0]


def _buttons_from_options(options: Mapping[str, Any]) -> dict[str, ConfigType]:
    """Buttons as they are in YAML, an entity list and optional delay for a reset and for each alarm state"""
    buttons: dict[str, ConfigType] = {}
    for use in BUTTON_USES:
        if entity_ids := options.get(button_option(use)):
            buttons[use] = {CONF_ENTITY_ID: entity_ids}
            if delay := options.get(button_delay_option(use)):
                buttons[use][CONF_DELAY_TIME] = dt.timedelta(seconds=delay)
    return buttons


def _migrate_yaml_buttons(hass: HomeAssistant, entry: AutoArmConfigEntry, yaml_config: ConfigType) -> None:
    """Copy buttons from YAML into the options, the first time round, where they can then be changed"""
    yaml_buttons: dict[str, ConfigType] = yaml_config.get(CONF_BUTTONS) or {}
    if not yaml_buttons or any(button_option(use) in entry.options for use in BUTTON_USES):
        return
    options: dict[str, Any] = dict(entry.options)
    for use, button_config in yaml_buttons.items():
        delay: dt.timedelta | None = button_config.get(CONF_DELAY_TIME)
        options[button_option(str(use))] = list(button_config.get(CONF_ENTITY_ID, []))
        options[button_delay_option(str(use))] = int(delay.total_seconds()) if delay else 0
    _LOGGER.info("AUTOARM Migrated buttons from YAML to the options: %s", ", ".join(str(use) for use in yaml_buttons))
    hass.config_entries.async_update_entry(entry, options=options)


def _migrate_yaml_delays_and_rate_limit(
    hass: HomeAssistant, entry: AutoArmConfigEntry, yaml_config: ConfigType
) -> None:
    """Copy the occupancy delays and rate limit from YAML into the options, the first time round"""
    yaml_delays: dict[str, dt.timedelta] = (yaml_config.get(CONF_OCCUPANCY) or {}).get(CONF_DELAY_TIME) or {}
    yaml_rate_limit: ConfigType = yaml_config.get(CONF_RATE_LIMIT) or {}
    found: dict[str, int] = {
        option: int(yaml_delays[person_state].total_seconds())
        for person_state, option in OCCUPANCY_DELAY_OPTIONS.items()
        if person_state in yaml_delays
    }
    if CONF_RATE_LIMIT_PERIOD in yaml_rate_limit:
        found[CONF_RATE_LIMIT_SECONDS] = int(yaml_rate_limit[CONF_RATE_LIMIT_PERIOD].total_seconds())
    if CONF_RATE_LIMIT_CALLS in yaml_rate_limit:
        found[CONF_RATE_LIMIT_MAX_CALLS] = yaml_rate_limit[CONF_RATE_LIMIT_CALLS]
    migrated: dict[str, int] = {option: value for option, value in found.items() if option not in entry.options}
    if migrated:
        _LOGGER.info("AUTOARM Migrated from YAML to the options: %s", migrated)
        hass.config_entries.async_update_entry(entry, options={**entry.options, **migrated})


def _migrate_yaml_calendar_control(hass: HomeAssistant, entry: AutoArmConfigEntry, yaml_config: ConfigType) -> None:
    """Copy the calendar match rules, poll interval and notify grace period from YAML into the options, the first time round"""
    yaml_calendar_control: ConfigType = yaml_config.get(CONF_CALENDAR_CONTROL) or {}
    yaml_calendars: list[ConfigType] = yaml_calendar_control.get(CONF_CALENDARS) or []
    default_patterns: dict[str, list[str]] = _pattern_strings(_validated_default_calendar_mappings())
    found: dict[str, Any] = {}
    rules: list[dict[str, Any]] = [
        {CONF_RULE_CALENDAR: calendar[CONF_ENTITY_ID], CONF_RULE_STATE: state, CONF_RULE_PATTERNS: patterns}
        for calendar in yaml_calendars
        # one without any state patterns of its own has been given the defaults, and keeps on getting them
        if (state_patterns := _pattern_strings(calendar.get(CONF_CALENDAR_EVENT_STATES) or {})) != default_patterns
        for state, patterns in state_patterns.items()
        if state in PUBLIC_ALARM_STATES
    ]
    if rules:
        found[CONF_CALENDAR_MATCH_RULES] = rules
    if yaml_calendars:
        # one interval now for every calendar, so that of the calendar looked at most often
        found[CONF_CALENDAR_POLL_MINUTES] = min(
            calendar.get(CONF_CALENDAR_POLL_INTERVAL, DEFAULT_CALENDAR_POLL_MINUTES) for calendar in yaml_calendars
        )
    if CONF_CALENDAR_NOTIFY_GRACE in yaml_calendar_control:
        found[CONF_CALENDAR_NOTIFY_GRACE_SECONDS] = int(
            yaml_calendar_control[CONF_CALENDAR_NOTIFY_GRACE].total_seconds()
        )
    migrated: dict[str, Any] = {option: value for option, value in found.items() if option not in entry.options}
    if migrated:
        _LOGGER.info("AUTOARM Migrated calendar control from YAML to the options: %s", migrated)
        hass.config_entries.async_update_entry(entry, options={**entry.options, **migrated})


def _pattern_strings(state_patterns: Mapping[Any, Any]) -> dict[str, list[str]]:
    """State patterns from YAML as they are held in the options, with plain strings"""
    return {
        str(state): [
            pattern.pattern if isinstance(pattern, re.Pattern) else str(pattern) for pattern in cv.ensure_list(patterns)
        ]
        for state, patterns in state_patterns.items()
    }


def _calendar_state_patterns(options: Mapping[str, Any], calendar_entity_id: str) -> dict[str, list[str]]:
    """Patterns by alarm state from the match rules for a calendar, or the defaults if it has no rules"""
    state_patterns: dict[str, list[str]] = {}
    for rule in options.get(CONF_CALENDAR_MATCH_RULES, []):
        if rule[CONF_RULE_CALENDAR] == calendar_entity_id:
            state_patterns.setdefault(rule[CONF_RULE_STATE], []).extend(rule[CONF_RULE_PATTERNS])
    return state_patterns or _pattern_strings(_validated_default_calendar_mappings())


def _rate_limit_from_options(options: Mapping[str, Any]) -> ConfigType:
    """Rate limit as it is in YAML"""
    return {
        CONF_RATE_LIMIT_PERIOD: dt.timedelta(seconds=options.get(CONF_RATE_LIMIT_SECONDS, DEFAULT_RATE_LIMIT_SECONDS)),
        CONF_RATE_LIMIT_CALLS: int(options.get(CONF_RATE_LIMIT_MAX_CALLS, DEFAULT_RATE_LIMIT_MAX_CALLS)),
    }


def _validated_default_calendar_mappings() -> dict[str, list[re.Pattern[str]]]:
    """Build default calendar event state mappings with compiled regex patterns.

    Mirrors the schema validation that CALENDAR_SCHEMA applies (ensure_list + is_regex).
    """
    from .const import DEFAULT_CALENDAR_MAPPINGS

    result: dict[str, list[re.Pattern[str]]] = {}
    for state, patterns in DEFAULT_CALENDAR_MAPPINGS.items():
        state_str = str(state)
        if isinstance(patterns, str):
            patterns = [patterns]
        result[state_str] = [re.compile(p) if isinstance(p, str) else p for p in patterns]
    return result


def migrate(hass: HomeAssistant) -> None:
    for entity_id in (
        "autoarm.configured",
        "autoarm.last_calendar_event",
        "autoarm.last_intervention",
        "autoarm.initialized",
        "autoarm.last_calculation",
    ):
        try:
            if hass.states.get(entity_id):
                _LOGGER.info("AUTOARM Migration removing legacy entity_id: %s", entity_id)
                hass.states.async_remove(entity_id)
        except Exception as e:
            _LOGGER.warning("AUTOARM Migration fail for %s:%s", entity_id, e)


def unlisten(listener: Callable[[], None] | None) -> None:
    if listener:
        try:
            listener()
        except Exception as e:
            _LOGGER.debug("AUTOARM Failure closing listener %s: %s", listener, e)


@dataclass
class Intervention:
    """Record of a manual intervention, such as a button push, mobile action or alarm panel change"""

    created_at: dt.datetime
    source: ChangeSource
    state: AlarmControlPanelState | None

    def as_dict(self) -> dict[str, str | None]:
        return {
            "created_at": self.created_at.isoformat(),
            "source": str(self.source),
            "state": str(self.state) if self.state is not None else None,
        }


@dataclass
class StateChange:
    """Record of a state change made by AutoArm, so it can be explained later"""

    created_at: dt.datetime
    source: ChangeSource | None
    from_state: AlarmControlPanelState | None
    to_state: AlarmControlPanelState
    context: dict[str, Any]
    occupied: bool | None
    night: bool
    bedtime: bool


@dataclass
class StatusReport:
    """Latest value of one of the AutoArm status entities"""

    value: Any
    attributes: dict[str, Any]


@dataclass
class AlarmStateWithAttributes:
    state: AlarmControlPanelState
    source: ChangeSource
    attributes: dict[str, str]


class AlarmArmer:
    def __init__(
        self,
        hass: HomeAssistant,
        alarm_panel: str,
        buttons: dict[str, ConfigType] | None = None,
        occupancy: ConfigType | None = None,
        actions: list[str] | None = None,
        notify_enabled: bool = True,
        notify_action: str | None = None,
        notify_targets: list[str] | None = None,
        notify_data: ConfigType | None = None,
        notify_target: ConfigType | None = None,
        notify_custom_target: list[str] | None = None,
        notify_deliveries: list[str] | None = None,
        notify_priorities: dict[str, str] | None = None,
        notify_profiles: ConfigType | None = None,
        sunrise_earliest: dt.time | None = None,
        sunrise_latest: dt.time | None = None,
        sunset_earliest: dt.time | None = None,
        sunset_latest: dt.time | None = None,
        sunrise_trigger: str = TRIGGER_AUTO,
        sunset_trigger: str = TRIGGER_AUTO,
        occupied_after_bedtime: str = "armed_home",
        occupied_trigger: bool = True,
        unoccupied_trigger: bool = True,
        rate_limit: ConfigType | None = None,
        calendar_config: ConfigType | None = None,
        time_of_day: dict[str, list[str]] | None = None,
        transitions: dict[str, dict[str, list[ConfigType]]] | None = None,
        calendar_occupancy_override_states: list[str] | None = None,
        calendar_occupancy_ends_away: bool = True,
        use_alarm_service: bool = True,
        panel_code: str | None = None,
        frigate_profile_entity: str | None = None,
        frigate_profiles: dict[str, str] | None = None,
        state_action: list[dict[str, Any]] | None = None,
        mobile_action_users: list[str] | None = None,
    ) -> None:
        occupancy = occupancy or {}
        rate_limit = rate_limit or {}

        self.hass: HomeAssistant = hass
        self.app_health_tracker: AppHealthTracker = AppHealthTracker(hass)
        if notify_enabled and not notify_profiles and not notify_action:
            _LOGGER.warning("AUTOARM Notification disabled - no config")
            notify_enabled = False
        if notify_enabled:
            self.notifier: Notifier | None = Notifier(
                notify_profiles,
                hass,
                self.app_health_tracker,
                notify_action,
                notify_targets,
                notify_data,
                notify_target,
                notify_custom_target,
                notify_deliveries,
                notify_priorities,
                next_change=partial(predict_next_change, self),
            )
        else:
            self.notifier = None
        self.local_tz = dt_util.get_time_zone(self.hass.config.time_zone)
        calendar_config = calendar_config or {}
        self.calendar_configs: list[ConfigType] = calendar_config.get(CONF_CALENDARS, []) or []
        self.calendars: list[TrackedCalendar] = []
        no_event_mode: str = calendar_config.get(CONF_CALENDAR_NO_EVENT, NO_CAL_EVENT_MODE_AUTO)
        self.calendar_armed_end_mode: str = calendar_config.get(CONF_CALENDAR_ARMED_END) or no_event_mode
        self.calendar_disarmed_end_mode: str = calendar_config.get(CONF_CALENDAR_DISARMED_END) or no_event_mode
        self.calendar_notify_grace_period: dt.timedelta = calendar_config.get(
            CONF_CALENDAR_NOTIFY_GRACE, DEFAULT_CALENDAR_NOTIFY_GRACE
        )
        self.calendar_occupancy_override_states: list[str] = (
            calendar_occupancy_override_states
            if calendar_occupancy_override_states is not None
            else DEFAULT_CALENDAR_OCCUPANCY_OVERRIDE_STATES
        )
        self.calendar_occupancy_ends_away: bool = calendar_occupancy_ends_away
        # when someone was last seen to come home, rather than only being reported as home
        self.last_arrival: dt.datetime | None = None
        # Times of the Day sensor and Schedule entity ids by the alarm state they set while on
        self.time_of_day_config: dict[str, list[str]] = time_of_day or {}
        self.time_of_day: list[TrackedTimeOfDay] = []
        # a sensor or schedule for armed night is a bedtime, so armed night is for bedtime rather than darkness
        self.has_bedtime: bool = bool(self.time_of_day_config.get(AlarmControlPanelState.ARMED_NIGHT))
        # state for the dark between bedtime ending and sunrise, when occupied
        self.occupied_after_bedtime: AlarmControlPanelState = AlarmControlPanelState(occupied_after_bedtime)
        self.alarm_panel: str = alarm_panel
        self.sunrise_earliest: dt.time | None = sunrise_earliest
        self.sunrise_latest: dt.time | None = sunrise_latest
        self.sunset_earliest: dt.time | None = sunset_earliest
        self.sunset_latest: dt.time | None = sunset_latest
        self.sunrise_trigger: str = sunrise_trigger
        self.sunset_trigger: str = sunset_trigger
        self.occupied_trigger: bool = occupied_trigger
        self.unoccupied_trigger: bool = unoccupied_trigger
        self.occupants: list[str] = occupancy.get(CONF_ENTITY_ID, [])
        self.occupied_defaults: dict[str, AlarmControlPanelState] = occupancy.get(
            CONF_OCCUPANCY_DEFAULT, {CONF_DAY: AlarmControlPanelState.ARMED_HOME}
        )
        self.occupied_delay: dict[str, dt.timedelta] = occupancy.get(CONF_DELAY_TIME, {})
        self.buttons: ConfigType = buttons or {}

        self.actions: list[str] = actions or []
        self.unsubscribes: list[Callable[[], None]] = []
        self.button_device: dict[str, str] = {}
        self.arming_in_progress: asyncio.Event = asyncio.Event()
        # change state with alarm_control_panel actions rather than setting it, for panels like Alarmo
        self.use_alarm_service: bool = use_alarm_service
        # given to the alarm panel's actions, and kept out of logs, events and diagnostics
        self._panel_code: str | None = panel_code
        # select entity for the Frigate profile, and the profile for each alarm state
        self.frigate_profile_entity: str | None = frigate_profile_entity
        self.frigate_profiles: dict[str, str] = frigate_profiles or {}
        self.state_action: list[dict[str, Any]] = state_action or []
        # anyone able to fire a mobile app event could otherwise change the alarm, as the code isn't asked for
        self.mobile_action_users: set[str] = set(mobile_action_users or [])
        # state the panel is being moved to by its actions, so the change isn't mistaken for a manual one
        self._service_target: AlarmControlPanelState | None = None
        self.last_change: StateChange | None = None
        # when a delayed arm was asked for, and the state it will set, until it's done
        self.pending_arm: tuple[dt.datetime, AlarmControlPanelState] | None = None
        self.stop_listener: Callable[[], None] | None = None
        # coalesces calendar-triggered notifications that land within calendar_notify_grace_period of each other
        self._calendar_notify_cancel: Callable[[], None] | None = None
        self._calendar_notify_from_state: AlarmControlPanelState | None = None

        self.rate_limiter: Limiter = Limiter(
            window=rate_limit.get(CONF_RATE_LIMIT_PERIOD, dt.timedelta(seconds=60)),
            max_calls=rate_limit.get(CONF_RATE_LIMIT_CALLS, 5),
        )

        self.hass_api: HomeAssistantAPI = HomeAssistantAPI(hass)
        self.transitions: dict[AlarmControlPanelState, ConditionCheckerType] = {}
        self.transition_config: dict[str, dict[str, list[ConfigType]]] = transitions or {}
        # the user's own conditions can depend on anything, so what they'll come to later can't be known
        self.has_custom_transitions: bool = bool(transitions)

        self.interventions: list[Intervention] = []
        self.intervention_ttl: int = 60
        self.status: dict[str, StatusReport] = {}

    async def initialize(self) -> None:
        """Async initialization"""
        _LOGGER.info(
            "AUTOARM occupied=%s, state=%s, calendars=%s", self.is_occupied(), self.armed_state(), len(self.calendars)
        )

        self.initialize_alarm_panel()
        await self.initialize_frigate()
        await self.initialize_state_action()
        await self.initialize_calendar()
        await self.initialize_time_of_day()
        await self.initialize_logic()
        self.initialize_diurnal()
        self.initialize_occupancy()
        self.initialize_buttons()
        self.initialize_integration()
        self.initialize_housekeeping()
        self.initialize_home_assistant()
        await self.initialize_sun_earliest()

        await self.reset_armed_state(source=ChangeSource.STARTUP)

        _LOGGER.info("AUTOARM Initialized, state: %s", self.armed_state())

    async def initialize_sun_earliest(self) -> None:
        """Schedule a morning or evening still to come today

        Where the sun got there before the earliest time, its own sunrise or sunset has already been and gone
        """
        now = dt_util.now()
        if self.is_sun_down():
            if (
                self.sunset_earliest
                and now.time() < self.sunset_earliest
                and self._has_sunset_passed_today(now)
                and await self.sun_trigger_active(sunrise=False)
            ):
                _LOGGER.info("AUTOARM Evening still to come at sunset earliest: %s", self.sunset_earliest)
                self.schedule_state(
                    dt.datetime.combine(now.date(), self.sunset_earliest, tzinfo=now.tzinfo),
                    intervention=None,
                    state=None,
                    source=ChangeSource.SUNSET,
                )
        elif (
            self.sunrise_earliest
            and now.time() < self.sunrise_earliest
            and self._has_sunrise_occurred_today(now)
            and await self.sun_trigger_active(sunrise=True)
        ):
            _LOGGER.info("AUTOARM Morning still to come at sunrise earliest: %s", self.sunrise_earliest)
            self.schedule_state(
                dt.datetime.combine(now.date(), self.sunrise_earliest, tzinfo=now.tzinfo),
                intervention=None,
                state=None,
                source=ChangeSource.SUNRISE,
            )

    def initialize_home_assistant(self) -> None:
        self.stop_listener = self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self.async_shutdown)
        self.app_health_tracker.app_initialized()

    def initialize_integration(self) -> None:
        self.unsubscribes.append(self.hass.bus.async_listen("mobile_app_notification_action", self.on_mobile_action))

    def initialize_alarm_panel(self) -> None:
        """Set up automation for Home Assistant alarm panel

        See https://www.home-assistant.io/integrations/alarm_control_panel/

        Succeeds even if control panel has not yet started, listener will pick up events when it does
        """
        self.unsubscribes.append(async_track_state_change_event(self.hass, [self.alarm_panel], self.on_panel_change))
        self.check_panel_code()
        _LOGGER.debug("AUTOARM Auto-arming %s", self.alarm_panel)

    async def initialize_frigate(self) -> None:
        if self.frigate_profile_entity:
            self.unsubscribes.append(
                await async_track_frigate_profile(
                    self.hass, self.alarm_panel, self.frigate_profile_entity, self.frigate_profiles
                )
            )
            _LOGGER.debug("AUTOARM Frigate profiles via %s: %s", self.frigate_profile_entity, self.frigate_profiles)

    async def initialize_state_action(self) -> None:
        if self.state_action and (
            unsubscribe := await async_track_state_action(
                self.hass, self.alarm_panel, self.state_action, self.app_health_tracker
            )
        ):
            self.unsubscribes.append(unsubscribe)

    def check_panel_code(self) -> None:
        """Raise a repair when the alarm panel's actions want a code, and there isn't one to give them

        A default code set for the alarm panel entity in Home Assistant does as well as one set in AutoArm
        """
        panel: State | None = self.hass.states.get(self.alarm_panel)
        if panel is None:
            return
        wants_code: bool = bool(
            panel.attributes.get(AlarmControlPanelEntityStateAttribute.CODE_ARM_REQUIRED)
            or panel.attributes.get(ATTR_CODE_FORMAT)
        )
        if self.use_alarm_service and wants_code and not self._panel_code and not self.panel_default_code():
            self.hass_api.raise_issue(PANEL_CODE_ISSUE, PANEL_CODE_ISSUE, {"panel": self.alarm_panel})
        else:
            ir.async_delete_issue(self.hass, DOMAIN, PANEL_CODE_ISSUE)

    def panel_default_code(self) -> bool:
        entry: er.RegistryEntry | None = er.async_get(self.hass).async_get(self.alarm_panel)
        panel_options = entry.options.get(ALARM_PANEL_DOMAIN) if entry else None
        return bool(panel_options and panel_options.get(CONF_DEFAULT_CODE))

    def initialize_housekeeping(self) -> None:
        self.unsubscribes.append(
            async_track_time_change(
                self.hass,
                action=self.housekeeping,
                minute=0,
            )
        )

    def initialize_diurnal(self) -> None:
        # events API expects a function, however underlying HassJob is fine with coroutines
        self.unsubscribes.append(async_track_sunrise(self.hass, self.on_sunrise, None))  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
        self.unsubscribes.append(async_track_sunset(self.hass, self.on_sunset, None))  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
        if self.sunrise_latest:
            self.unsubscribes.append(
                async_track_time_change(
                    self.hass,
                    self.on_sunrise_latest,
                    hour=self.sunrise_latest.hour,
                    minute=self.sunrise_latest.minute,
                    second=self.sunrise_latest.second,
                )
            )
        if self.sunset_latest:
            self.unsubscribes.append(
                async_track_time_change(
                    self.hass,
                    self.on_sunset_latest,
                    hour=self.sunset_latest.hour,
                    minute=self.sunset_latest.minute,
                    second=self.sunset_latest.second,
                )
            )

    def initialize_occupancy(self) -> None:
        """Configure occupants, and listen for changes in their state"""
        if self.occupants:
            _LOGGER.info("AUTOARM Occupancy determined by %s", ",".join(self.occupants))
            self.unsubscribes.append(
                async_track_state_change_event(self.hass, self.occupants, self.on_occupancy_change)
            )
        else:
            _LOGGER.info("AUTOARM Occupancy not configured")

    def initialize_buttons(self) -> None:
        """Initialize (optional) physical alarm state control buttons"""

        def setup_button(state_name: str, button_entity: str, cb: Callable[..., Coroutine[Any, Any, None]]) -> None:
            self.button_device[state_name] = button_entity
            if self.button_device[state_name]:
                self.unsubscribes.append(async_track_state_change_event(self.hass, [button_entity], cb))

                _LOGGER.debug(
                    "AUTOARM Configured %s button for %s",
                    state_name,
                    self.button_device[state_name],
                )

        for button_use, button_config in self.buttons.items():
            delay: dt.timedelta | None = button_config.get(CONF_DELAY_TIME)
            for entity_id in button_config[CONF_ENTITY_ID]:
                if button_use == ATTR_RESET:
                    setup_button(ATTR_RESET, entity_id, partial(self.on_reset_button, delay))
                else:
                    setup_button(
                        button_use,
                        entity_id,
                        partial(self.on_alarm_state_button, AlarmControlPanelState(button_use), delay),
                    )

    async def initialize_calendar(self) -> None:
        """Configure calendar polling (optional)"""
        stage: str = "calendar"
        if not self.calendar_configs:
            return
        try:
            platforms: list[entity_platform.EntityPlatform] = entity_platform.async_get_platforms(
                self.hass, CALENDAR_DOMAIN
            )
            if platforms:
                platform: entity_platform.EntityPlatform = platforms[0]
            else:
                self.app_health_tracker.record_initialization_error(stage)
                _LOGGER.error("AUTOARM Calendar platform not available from Home Assistant")
                return
        except Exception as _e:
            self.app_health_tracker.record_initialization_error(stage)
            _LOGGER.exception("AUTOARM Unable to access calendar platform")
            return
        for calendar_config in self.calendar_configs:
            tracked_calendar = TrackedCalendar(self.hass, calendar_config, self, self.app_health_tracker)
            await tracked_calendar.initialize(platform)
            self.calendars.append(tracked_calendar)

    async def initialize_time_of_day(self) -> None:
        """Configure Times of the Day sensors and Schedules (optional), an alternative to calendar events"""
        for state_str, entity_ids in self.time_of_day_config.items():
            for entity_id in entity_ids:
                tracked = TrackedTimeOfDay(entity_id, AlarmControlPanelState(state_str), self, self.hass)
                self.time_of_day.append(tracked)
                await tracked.initialize()
        await self.check_bedtime_gaps()

    async def check_bedtime_gaps(self) -> None:
        """Warn of nights that may have no bedtime, as a Schedule can skip days, unlike a Times of the Day sensor"""
        periods: list[tuple[dt.timedelta, dt.timedelta]] = []
        names: list[str] = []
        for tod in self.time_of_day:
            if tod.arming_state != AlarmControlPanelState.ARMED_NIGHT:
                continue
            schedule_periods = await tod.schedule_periods()
            if schedule_periods is None:
                # there's a bedtime every day from a Times of the Day sensor, or it isn't known
                names.clear()
                break
            periods.extend(schedule_periods)
            state: State | None = self.hass.states.get(tod.entity_id)
            names.append(state.name if state else tod.entity_id)
        if names and longest_gap(periods) > MAX_BEDTIME_GAP:
            self.hass_api.raise_issue(
                BEDTIME_GAP_ISSUE, BEDTIME_GAP_ISSUE, {"schedules": ", ".join(names)}, learn_more_url=BEDTIME_GAP_URL
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, BEDTIME_GAP_ISSUE)

    async def initialize_logic(self) -> None:
        stage: str = "logic"
        for state_str, raw_condition in DEFAULT_TRANSITIONS.items():
            if state_str not in self.transition_config:
                _LOGGER.info("AUTOARM Defaulting transition condition for %s", state_str)
                self.transition_config[state_str] = {CONF_CONDITIONS: cv.CONDITIONS_SCHEMA(raw_condition)}

        for state_str, transition_config in self.transition_config.items():
            error: str = ""
            condition_config = transition_config.get(CONF_CONDITIONS)
            if condition_config is None:
                error = "Empty conditions"
                _LOGGER.warning(f"AUTOARM Found no conditions for {state_str} transition")
            else:
                try:
                    state = AlarmControlPanelState(state_str)
                    cond: ConditionCheckerType | None = await self.hass_api.build_condition(
                        condition_config, strict=True, validate=True, name=state_str
                    )

                    if cond:
                        # re-run without strict wrapper
                        cond.async_unload()
                        cond = await self.hass_api.build_condition(condition_config, name=state_str)
                    if cond:
                        _LOGGER.debug(f"AUTOARM Validated transition logic for {state_str}")
                        if (previous := self.transitions.get(state)) is not None:
                            previous.async_unload()
                        self.transitions[state] = cond
                    else:
                        _LOGGER.warning(f"AUTOARM Failed to validate transition logic for {state_str}")
                        error = "Condition validation failed"
                except ValueError as ve:
                    self.app_health_tracker.record_initialization_error(stage)
                    error = f"Invalid state {ve}"
                    _LOGGER.error(f"AUTOARM Invalid state in {state_str} transition - {ve}")
                except vol.Invalid as vi:
                    self.app_health_tracker.record_initialization_error(stage)
                    _LOGGER.error(f"AUTOARM Transition {state_str} conditions fails Home Assistant schema check {vi}")
                    error = f"Schema error {vi}"
                except ConditionError as ce:
                    _LOGGER.error(
                        f"AUTOARM Transition {state_str} conditions fails Home Assistant condition check {ce}"
                    )
                    if hasattr(ce, "message"):
                        error = str(ce.message)  # type: ignore[attr-defined,unused-ignore]
                    elif hasattr(ce, "error") and hasattr(ce.error, "message"):  # type: ignore[attr-defined,unused-ignore]
                        error = str(ce.error.message)  # type: ignore[attr-defined,unused-ignore]
                    else:
                        error = str(ce)
                except Exception as e:
                    self.app_health_tracker.record_initialization_error(stage)
                    _LOGGER.exception(
                        "AUTOARM Disabling transition %s with error validating %s", state_str, condition_config
                    )
                    error = f"Unknown exception {e}"
            if error:
                _LOGGER.warning(f"AUTOARM raising report issue for {error} on {state_str}")
                self.hass_api.raise_issue(
                    f"transition_condition_{state_str}",
                    is_fixable=False,
                    issue_key="transition_condition",
                    issue_map={"state": state_str, "error": error},
                    severity=ir.IssueSeverity.ERROR,
                )

    async def async_shutdown(self, _event: Event) -> None:
        _LOGGER.info("AUTOARM shut down event received")
        self.stop_listener = None
        self.shutdown()

    def shutdown(self) -> None:
        _LOGGER.info("AUTOARM shutting down")
        for calendar in self.calendars:
            calendar.shutdown()
        for tracked in self.time_of_day:
            tracked.shutdown()
        while self.transitions:
            self.transitions.popitem()[1].async_unload()
        while self.unsubscribes:
            unlisten(self.unsubscribes.pop())
        unlisten(self.stop_listener)
        self.stop_listener = None
        unlisten(self._calendar_notify_cancel)
        self._calendar_notify_cancel = None
        _LOGGER.info("AUTOARM shut down")

    def _debounce_calendar_notification(
        self,
        from_state: AlarmControlPanelState | None,
        to_state: AlarmControlPanelState,
        context: Context,
        change_context: dict[str, Any] | None = None,
    ) -> None:
        """Coalesce calendar-triggered notifications landing within calendar_notify_grace_period into one.

        Holds the earliest 'from' state across the run so a quick end-of-one-event/start-of-another
        pair, or several such changes in a row, is reported as a single net change - or silently
        dropped if the run doesn't end up changing anything.
        """
        if self._calendar_notify_cancel:
            unlisten(self._calendar_notify_cancel)
            self._calendar_notify_cancel = None
        else:
            self._calendar_notify_from_state = from_state
        held_from_state = self._calendar_notify_from_state

        async def _fire(_now: dt.datetime) -> None:
            self._calendar_notify_cancel = None
            self._calendar_notify_from_state = None
            if held_from_state == to_state:
                _LOGGER.debug("AUTOARM Coalesced calendar notification is a net no-op, skipping")
                return
            if self.notifier:
                # the calendar and event of the last change in the run
                await self.notifier.notify(
                    source=ChangeSource.CALENDAR,
                    from_state=held_from_state,
                    to_state=to_state,
                    context=context,
                    source_name=(change_context or {}).get("summary"),
                    source_entity_id=(change_context or {}).get("calendar_id"),
                )

        self._calendar_notify_cancel = async_track_point_in_time(
            self.hass, _fire, dt_util.now() + self.calendar_notify_grace_period
        )

    def active_calendar_event(self) -> TrackedCalendarEvent | None:
        events: list[TrackedCalendarEvent] = []
        for cal in self.calendars:
            events.extend(cal.active_events())
        if events:
            # TODO: consider sorting events to LIFO
            return events[0]
        return None

    def has_active_calendar_event(self) -> bool:
        return any(cal.has_active_event() for cal in self.calendars)

    def occupancy_ends_calendar_event(self, calendar_event: TrackedCalendarEvent) -> bool:
        """Someone coming home on the last day of an away or vacation event ends it, rather than waiting for its end time

        Only for an arrival seen that day during the event, as a person without location sharing can be home throughout
        """
        return (
            self.calendar_occupancy_ends_away
            and calendar_event.arming_state
            in (AlarmControlPanelState.ARMED_AWAY, AlarmControlPanelState.ARMED_VACATION)
            and calendar_event.ends_today()
            and self.is_occupied() is True
            and self.last_arrival is not None
            and self.last_arrival.date() == dt_util.now().date()
            and self.last_arrival >= calendar_event.event.start_datetime_local
        )

    def active_time_of_day(self) -> TrackedTimeOfDay | None:
        return next((tod for tod in self.time_of_day if tod.active), None)

    def is_bedtime(self) -> bool:
        """Is a bedtime sensor on, or an armed night calendar event live"""
        if any(tod.active for tod in self.time_of_day if tod.arming_state == AlarmControlPanelState.ARMED_NIGHT):
            return True
        calendar_event: TrackedCalendarEvent | None = self.active_calendar_event()
        return calendar_event is not None and calendar_event.arming_state == AlarmControlPanelState.ARMED_NIGHT

    def after_bedtime(self) -> bool:
        """Has bedtime ended since the sun last set, leaving the dark before sunrise rather than before bedtime"""
        bedtimes: list[TrackedTimeOfDay] = [
            tod for tod in self.time_of_day if tod.arming_state == AlarmControlPanelState.ARMED_NIGHT
        ]
        ended: list[dt.datetime] = [tod.ended_at for tod in bedtimes if tod.ended_at is not None]
        # not known after a restart, when the dark is taken to be before bedtime
        if not ended or any(tod.active for tod in bedtimes):
            return False
        sun: State | None = self.hass.states.get("sun.sun")
        return sun is None or max(ended) >= sun.last_changed

    def time_of_day_state(self, tod: TrackedTimeOfDay) -> AlarmControlPanelState:
        """State for a live Times of the Day sensor or Schedule, armed away instead if everyone is out and occupancy can override it"""
        if self.is_unoccupied() and str(tod.arming_state) in self.calendar_occupancy_override_states:
            return AlarmControlPanelState.ARMED_AWAY
        return tod.arming_state

    async def resume_time_of_day(self, context: Context | None = None) -> bool:
        """Go to the state of a live Times of the Day sensor or Schedule, once whatever took priority over it has ended"""
        tod: TrackedTimeOfDay | None = self.active_time_of_day()
        if tod is None:
            return False
        await self.arm(
            self.time_of_day_state(tod),
            source=ChangeSource.TOD,
            change_context={"caller": "resume_time_of_day", "entity_id": tod.entity_id, "summary": tod.name},
            context=context,
        )
        return True

    async def has_diurnal_calendar_event(self, day: dt.date | None = None) -> bool:
        """Is there a calendar event replacing day and night arming that starts, ends or spans the day, or else today"""
        day = day or dt_util.now().date()
        for cal in self.calendars:
            if await cal.has_event_on_day(day, DIURNAL_CALENDAR_STATES):
                return True
        return False

    async def sun_trigger_active(self, sunrise: bool, day: dt.date | None = None) -> bool:
        """Should a sunrise, or else a sunset, re-evaluate the armed state on the day, or else today"""
        trigger: str = self.sunrise_trigger if sunrise else self.sunset_trigger
        if trigger == TRIGGER_OFF:
            return False
        if trigger == TRIGGER_AUTO and self.calendars:
            return not await self.has_diurnal_calendar_event(day)
        return True

    async def armed_night_programmed(self, day: dt.date | None = None) -> bool:
        """Is there a bedtime sensor or schedule, or a calendar event on the day, or else today, to set armed night"""
        if self.has_bedtime:
            return True
        day = day or dt_util.now().date()
        for cal in self.calendars:
            if await cal.has_event_on_day(day, [AlarmControlPanelState.ARMED_NIGHT]):
                return True
        return False

    async def calendar_end_mode(self, ended_state: AlarmControlPanelState, day: dt.date | None = None) -> str:
        """What to do when a calendar event for this state ends on the day, or else today, with no other live, auto resolved"""
        if ended_state == AlarmControlPanelState.DISARMED:
            end_mode = self.calendar_disarmed_end_mode
        else:
            end_mode = self.calendar_armed_end_mode
        if end_mode == NO_CAL_EVENT_MODE_AUTO:
            if await self.sun_trigger_active(sunrise=True, day=day) or await self.sun_trigger_active(
                sunrise=False, day=day
            ):
                return NO_CAL_EVENT_MODE_AUTO_SUN
            return NO_CAL_EVENT_MODE_AUTO_OCCUPANCY
        return end_mode

    async def last_calendar_event_ended_today(self) -> AlarmControlPanelState | None:
        """State of the matching calendar event that most recently ended today, across all calendars"""
        latest: tuple[dt.datetime, AlarmControlPanelState] | None = None
        for cal in self.calendars:
            ended = await cal.last_event_ended_today()
            if ended and (latest is None or ended[0] > latest[0]):
                latest = ended
        return latest[1] if latest else None

    def occupancy_end_state(self, ended_state: AlarmControlPanelState) -> AlarmControlPanelState:
        """State after a calendar event ends, from occupancy alone, ignoring whether it's day or night"""
        unoccupied: bool | None = self.is_unoccupied()
        if ended_state == AlarmControlPanelState.DISARMED:
            return AlarmControlPanelState.ARMED_AWAY if unoccupied else AlarmControlPanelState.ARMED_HOME
        return AlarmControlPanelState.ARMED_AWAY if unoccupied else AlarmControlPanelState.DISARMED

    def is_occupied(self) -> bool | None:
        """Ternary - true at least one person entity has state home, false none of them, null if no occupants defined"""
        if self.occupants:
            return any(safe_state(self.hass.states.get(p)) == STATE_HOME for p in self.occupants)
        return None

    def at_home(self) -> list[str] | None:
        if self.occupants:
            return [p for p in self.occupants if safe_state(self.hass.states.get(p)) == STATE_HOME]
        return None

    def not_home(self) -> list[str] | None:
        if self.occupants:
            return [p for p in self.occupants if safe_state(self.hass.states.get(p)) != STATE_HOME]
        return None

    def is_unoccupied(self) -> bool | None:
        """Ternary - false at least one person entity has state home, true none of them, null if no occupants defined"""
        if self.occupants:
            return all(safe_state(self.hass.states.get(p)) != STATE_HOME for p in self.occupants)
        return None

    def is_sun_down(self) -> bool:
        return safe_state(self.hass.states.get("sun.sun")) == STATE_BELOW_HORIZON

    def is_night(self, at: dt.datetime | None = None) -> bool:
        """Is it between evening and morning, which are sunset and sunrise kept within their earliest and latest times

        For now, or else a local time still to come
        """
        sun_down: bool = self.is_sun_down() if at is None else not is_up(self.hass, dt_util.as_utc(at))
        now: dt.datetime = at or dt_util.now()
        if self._has_sunset_passed_today(now):
            if sun_down:
                # evening is still to come if the sun set before the earliest time
                return not (self.sunset_earliest and now.time() < self.sunset_earliest)
            return bool(self.sunset_latest and now.time() >= self.sunset_latest)
        if sun_down:
            # morning has come if the sun isn't up by the latest time
            return not (self.sunrise_latest and now.time() >= self.sunrise_latest)
        return bool(self.sunrise_earliest and now.time() < self.sunrise_earliest)

    def _has_sunset_passed_today(self, now: dt.datetime) -> bool:
        """Check if the sun has already set today (vs. yesterday, pre-dawn)."""
        return now.hour >= 12  # PM means today's sunset is relevant

    def _has_sunrise_occurred_today(self, now: dt.datetime) -> bool:
        """Check if the sun has already risen today (vs. not yet, pre-dawn)."""
        return now.hour < 12  # AM means today's sunrise is relevant

    def armed_state(self) -> AlarmControlPanelState:
        return self.panel_state()

    def panel_state(self) -> AlarmControlPanelState:
        raw_state: str | None = safe_state(self.hass.states.get(self.alarm_panel))
        alarm_state: AlarmControlPanelState | None = alarm_state_as_enum(raw_state)
        if alarm_state is None:
            _LOGGER.warning("AUTOARM No alarm state available - treating as PENDING")
            return AlarmControlPanelState.PENDING
        return alarm_state

    def _extract_event(
        self, event: Event[EventStateChangedData]
    ) -> tuple[str | None, str | None, str | None, dict[str, str]]:
        old = new = None
        new_attributes: dict[str, str] = {}
        entity_id = event.data.get("entity_id")
        old_obj = event.data.get("old_state")
        if old_obj:
            old = old_obj.state
        new_obj = event.data.get("new_state")
        if new_obj:
            new = new_obj.state
            new_attributes = new_obj.attributes
        return entity_id, old, new, new_attributes

    async def delayed_reset_armed_state(
        self, triggered_at: dt.datetime, requested_at: dt.datetime | None, **kwargs: Any
    ) -> None:
        _LOGGER.debug("AUTOARM delayed_arm at %s, requested_at: %s", triggered_at, requested_at)
        if self.is_intervention_since_request(requested_at):
            return
        await self.reset_armed_state(**kwargs)

    async def reset_armed_state(
        self,
        intervention: Intervention | None = None,
        source: ChangeSource | None = None,
        context: Context | None = None,
        change_context: dict[str, Any] | None = None,
        night: bool | None = None,
        force: bool = False,
    ) -> str | None:
        """Logic to automatically work out appropriate current armed state

        A change_context carries detail of whatever asked for the reset, such as its name, through to the change

        Forcing works the state out afresh, as if the panel had none, so it isn't held by the existing state

        Sunrise and sunset say whether it's night, as the sun entity may not have changed state yet
        """
        state: AlarmControlPanelState | None = None
        existing_state: AlarmControlPanelState | None = None
        must_change_state: bool = False
        last_state_intervention: Intervention | None = None
        active_calendar_event: TrackedCalendarEvent | None = None

        if source is None and intervention is not None:
            source = intervention.source
        _LOGGER.debug(
            "AUTOARM reset_armed_state(intervention=%s,source=%s)",
            intervention,
            source,
        )
        reset_decision: str = "no_change"
        try:
            existing_state = self.armed_state()
            state = existing_state
            # TODO: expose as config ( for manual disarm override ) and condition logic
            must_change_state = force or existing_state is None or existing_state == AlarmControlPanelState.PENDING
            if self.calendars:
                active_calendar_event = self.active_calendar_event()
                if active_calendar_event:
                    cal_state: AlarmControlPanelState = active_calendar_event.arming_state
                    if source == ChangeSource.OCCUPANCY and self.occupancy_ends_calendar_event(active_calendar_event):
                        _LOGGER.info("AUTOARM Ending %s calendar event on its last day, now someone is home", cal_state)
                        reset_decision = "end_calendar_event_for_occupancy"
                        # the event's end decides the new state, as it would at its end time
                        await active_calendar_event.end_early()
                        state = self.armed_state()
                        return state
                    if (
                        source == ChangeSource.OCCUPANCY
                        and cal_state is not None
                        and active_calendar_event.is_recurring()
                        and str(cal_state) in self.calendar_occupancy_override_states
                    ):
                        _LOGGER.debug(
                            "AUTOARM Allowing occupancy reset for recurring overridable calendar event %s", cal_state
                        )
                    elif intervention is None and not must_change_state:
                        # automatic resets leave the event's state, or a manual change made during it, alone
                        _LOGGER.debug("AUTOARM Ignoring reset while calendar event active")
                        reset_decision = "ignore_for_active_calendar_event"
                        return existing_state
                    else:
                        reset_decision = "reset_to_active_calendar_event"
                        state = await self.arm(
                            cal_state,
                            source=ChangeSource.CALENDAR,
                            change_context={
                                "reset_decision": reset_decision,
                                "summary": active_calendar_event.event.summary,
                                "caller": "reset_armed_state",
                            },
                            context=context,
                        )
                        return state
                elif not self.active_time_of_day():
                    ended_state: AlarmControlPanelState | None = await self.last_calendar_event_ended_today()
                    if ended_state is None:
                        _LOGGER.debug("AUTOARM No calendar event ended today, resetting as if there were no calendars")
                    else:
                        end_mode: str = await self.calendar_end_mode(ended_state)
                        target_state: AlarmControlPanelState | None = None
                        if end_mode == NO_CAL_EVENT_MODE_MANUAL:
                            _LOGGER.debug(
                                "AUTOARM Ignoring reset after a %s calendar event ended, in manual mode", ended_state
                            )
                            reset_decision = "ignore_for_calendar_manual_default"
                            return existing_state
                        if end_mode == NO_CAL_EVENT_MODE_AUTO_OCCUPANCY:
                            target_state = self.occupancy_end_state(ended_state)
                        elif end_mode in AlarmControlPanelState:
                            target_state = alarm_state_as_enum(end_mode)
                        if target_state is not None:
                            _LOGGER.debug("AUTOARM Reset after a %s calendar event ended, %s", ended_state, end_mode)
                            reset_decision = "reset_on_calendar_event_end"
                            state = await self.arm(
                                target_state,
                                source=ChangeSource.CALENDAR,
                                change_context={
                                    "reset_decision": reset_decision,
                                    "no_event_mode": end_mode,
                                    "caller": "reset_armed_state",
                                },
                                context=context,
                            )
                            return state
                        _LOGGER.debug(
                            "AUTOARM Reset after a %s calendar event ended, worked out automatically", ended_state
                        )

            active_time_of_day: TrackedTimeOfDay | None = None if active_calendar_event else self.active_time_of_day()
            if active_time_of_day:
                if intervention is None and source != ChangeSource.OCCUPANCY and not must_change_state:
                    # automatic resets leave the sensor's state, or a manual change made while it's on, alone
                    _LOGGER.debug("AUTOARM Ignoring reset while times of the day sensor on")
                    reset_decision = "ignore_for_active_time_of_day"
                    return existing_state
                reset_decision = "reset_to_active_time_of_day"
                state = await self.arm(
                    self.time_of_day_state(active_time_of_day),
                    source=ChangeSource.TOD,
                    change_context={
                        "reset_decision": reset_decision,
                        "entity_id": active_time_of_day.entity_id,
                        "summary": active_time_of_day.name,
                        "caller": "reset_armed_state",
                    },
                    context=context,
                )
                return state

            if (
                intervention
                or source in (ChangeSource.CALENDAR, ChangeSource.TOD, ChangeSource.OCCUPANCY)
                or must_change_state
                or (
                    self.is_unoccupied()
                    and state in (AlarmControlPanelState.DISARMED, AlarmControlPanelState.ARMED_HOME)
                )
            ):
                _LOGGER.debug("AUTOARM Ignoring previous interventions")
            else:
                last_state_intervention = self.last_state_intervention()
                if last_state_intervention:
                    _LOGGER.debug(
                        "AUTOARM Ignoring automated reset for %s set by %s at %s",
                        last_state_intervention.state,
                        last_state_intervention.source,
                        last_state_intervention.created_at,
                    )
                    reset_decision = "ignore_after_manual_intervention"
                    return existing_state
            state = self.determine_state(
                night,
                armed_night_programmed=await self.armed_night_programmed(),
                condition_state=AlarmControlPanelState.PENDING if force else None,
            )
            if state is not None and state != AlarmControlPanelState.PENDING and state != existing_state:
                reset_decision = "change_state"
                state = await self.arm(
                    state,
                    source=source,
                    change_context={
                        **(change_context or {}),
                        "reset_decision": reset_decision,
                        "caller": "reset_armed_state",
                    },
                    context=context,
                )

        finally:
            self.publish_status(
                "last_calculation",
                dt_util.now(),
                {
                    "changed": state is not None and state != existing_state,
                    "new_state": str(state),
                    "old_state": str(existing_state),
                    "source": f"deferred from {source}" if "deferred_from" in (change_context or {}) else str(source),
                    "active_calendar_event": deobjectify(active_calendar_event.event)
                    if active_calendar_event
                    else None,
                    "occupied": self.is_occupied(),
                    "night": self.is_night(),
                    "bedtime": self.is_bedtime(),
                    "must_change_state": str(must_change_state),
                    "last_state_intervention": deobjectify(last_state_intervention),
                    "intervention": intervention.as_dict() if intervention else None,
                    "reset_decision": reset_decision,
                },
                context=context,
            )

        return state

    def is_intervention_since_request(self, requested_at: dt.datetime | None) -> bool:
        if requested_at is not None and self.has_intervention_since(requested_at):
            _LOGGER.debug(
                "AUTOARM Cancelling delayed operation since subsequent manual action",
            )
            return True
        return False

    def determine_state(
        self,
        night: bool | None = None,
        armed_night_programmed: bool = True,
        condition_state: AlarmControlPanelState | None = None,
    ) -> AlarmControlPanelState | None:
        """Compute a new state using occupancy, sun and transition conditions

        A condition state stands in for the panel's own state in the conditions
        """
        active_calendar_event: TrackedCalendarEvent | None = self.active_calendar_event()
        night = self.is_night() if night is None else night
        condition_vars: ConditionVariables = ConditionVariables(
            occupied=self.is_occupied(),
            unoccupied=self.is_unoccupied(),
            night=night,
            state=condition_state or self.armed_state(),
            calendar_event=active_calendar_event.event if active_calendar_event else None,
            occupied_defaults=self.occupied_defaults,
            at_home=self.at_home(),
            not_home=self.not_home(),
            bedtime=self.is_bedtime(),
            after_bedtime=self.after_bedtime(),
            programmed_bedtime=armed_night_programmed,
            occupied_after_bedtime=self.occupied_after_bedtime,
        )
        return self.evaluate_transitions(condition_vars)

    def evaluate_transitions(self, condition_vars: ConditionVariables) -> AlarmControlPanelState | None:
        """First state with its transition conditions met"""
        evaluated_state: AlarmControlPanelState | None = None
        for state, checker in self.transitions.items():
            if self.hass_api.evaluate_condition(checker, condition_vars):
                _LOGGER.debug("AUTOARM Computed state as %s from condition", state)
                evaluated_state = state
                break
        if evaluated_state is None:
            return None
        return AlarmControlPanelState(evaluated_state)

    async def delayed_arm(self, triggered_at: dt.datetime, requested_at: dt.datetime | None, **kwargs: Any) -> None:
        _LOGGER.debug("AUTOARM delayed_arm at %s, requested_at: %s", triggered_at, requested_at)
        self.pending_arm = None
        if self.is_intervention_since_request(requested_at):
            return
        await self.arm(**kwargs)

    def pending_arm_state(self) -> AlarmControlPanelState | None:
        """State a delayed arm is still going to set, unless something since has called it off"""
        if self.pending_arm is None or self.has_intervention_since(self.pending_arm[0]):
            return None
        return self.pending_arm[1]

    async def arm(
        self,
        arming_state: AlarmControlPanelState | None,
        source: ChangeSource | None = None,
        change_context: dict[str, Any] | None = None,
        context: Context | None = None,
    ) -> AlarmControlPanelState | None:
        """Change alarm panel state

        Args:
        ----
            arming_state (str, optional): _description_. Defaults to None.
            source (str,optional): Source of the change, for example 'calendar' or 'button'
            change_context (dict,optional): Detailed context for the reason arm triggered
            context (Context,optional): Home Assistant context of whatever caused the change, new one if None

        Returns:
        -------
            str: New arming state

        """
        _LOGGER.debug("AUTOARM arm(arming_state=%s,source=%s,change_context=%s", arming_state, source, change_context)
        if arming_state is None:
            return None
        if self.armed_state() == arming_state:
            return None
        if self.arming_in_progress.is_set():
            _LOGGER.warning("AUTOARM arming already in progress, skipping for %s", source)
            return None
        if self.rate_limiter.triggered():
            _LOGGER.debug("AUTOARM Rate limit triggered by %s, skipping arm", source)
            return None
        # one context for the panel change, notification and event, so they can be traced together
        context = self.cause(
            source,
            (change_context or {}).get("summary"),
            context,
            deferred="deferred_from" in (change_context or {}),
            source_entity_id=(change_context or {}).get("entity_id"),
        )
        try:
            self.arming_in_progress.set()
            existing_state: AlarmControlPanelState | None = self.armed_state()
            if arming_state != existing_state:
                panel_state: State | None = self.hass.states.get(self.alarm_panel)

                service_name = _STATE_TO_ALARM_SERVICE.get(arming_state)
                # Only route through the standard alarm_control_panel service
                # when configured to, for panels such as Alarmo whose master entity
                # needs the service call to propagate arm commands to child
                # areas. For all other platforms (manual, built-in, etc.)
                # a direct state set is sufficient and avoids creating
                # lingering internal timers during tests.
                if service_name and self.use_alarm_service:
                    # Call the standard alarm_control_panel service so that
                    # integrations like Alarmo can propagate the arm command
                    # to child areas (master→area dispatch).
                    # the panel's state change may be seen after the action returns, so match on the state
                    self._service_target = arming_state
                    try:
                        service_data: dict[str, str] = {"entity_id": self.alarm_panel}
                        if self._panel_code:
                            service_data[ATTR_CODE] = self._panel_code
                        await self.hass.services.async_call(
                            "alarm_control_panel",
                            service_name,
                            service_data,
                            blocking=True,
                            context=context,
                        )
                    except Exception:
                        # Do NOT fall back to direct state set for Alarmo;
                        # bypassing alarmo leaves a stale state-machine entry
                        # on master_alarm that prevents Alarmo from re-registering
                        # the entity correctly on the next reload (causes _2 shadow).
                        self._service_target = None
                        _LOGGER.warning(
                            "AUTOARM Alarm panel service %s failed for %s (source=%s);"
                            " NOT setting state directly to avoid breaking the panel integration",
                            service_name,
                            self.alarm_panel,
                            source,
                        )
                        return None
                    # If the service call didn't actually change the state
                    # (silent failure), skip. Direct state set on alarmo would
                    # leave stale state entries that break the entity registry on
                    # the next reload (see exception branch above).
                    if self.panel_state() not in (arming_state, AlarmControlPanelState.ARMING):
                        self._service_target = None
                        _LOGGER.warning(
                            "AUTOARM Alarm panel service %s did not change state for %s (source=%s); leaving the panel to handle state",
                            service_name,
                            self.alarm_panel,
                            source,
                        )
                        return None
                elif self.use_alarm_service:
                    _LOGGER.warning(
                        "AUTOARM No alarm panel action for %s on %s (source=%s), leaving state unchanged",
                        arming_state,
                        self.alarm_panel,
                        source,
                    )
                    return None
                else:
                    # Not using the service, so set the state directly.
                    attrs: dict[str, Any] = {}
                    if panel_state:
                        attrs.update(panel_state.attributes)
                    attrs[AlarmControlPanelEntityStateAttribute.CHANGED_BY] = f"{DOMAIN}.{source}"
                    self.hass.states.async_set(
                        entity_id=self.alarm_panel,
                        new_state=str(arming_state),
                        attributes=attrs,
                        context=context,
                    )

                _LOGGER.info(
                    "AUTOARM Setting %s from %s to %s for %s", self.alarm_panel, existing_state, arming_state, source
                )
                if self.notifier and source and arming_state:
                    if source == ChangeSource.CALENDAR:
                        # calendar changes often come in pairs, such as one event ending right as
                        # another starts - coalesce those into a single net-change notification
                        self._debounce_calendar_notification(existing_state, arming_state, context, change_context)
                    else:
                        await self.notifier.notify(
                            source=source,
                            from_state=existing_state,
                            to_state=arming_state,
                            context=context,
                            source_name=(change_context or {}).get("summary"),
                            source_entity_id=(change_context or {}).get("entity_id"),
                        )

                self.last_change = StateChange(
                    created_at=dt_util.now(),
                    source=source,
                    from_state=existing_state,
                    to_state=arming_state,
                    context=change_context or {},
                    occupied=self.is_occupied(),
                    night=self.is_night(),
                    bedtime=self.is_bedtime(),
                )
                self.hass_api.fire_event(
                    event_name="change",
                    event_data={
                        "panel": self.alarm_panel,
                        "panel_state": panel_state,
                        "original_state": existing_state,
                        "new_state": arming_state,
                        "change_source": source,
                        "occupied": self.is_occupied(),
                        "night": self.is_night(),
                        "context": change_context or {},
                    },
                    context=context,
                )
                return arming_state
            _LOGGER.debug("AUTOARM Skipping arm for %s, as %s already %s", source, self.alarm_panel, arming_state)
            return existing_state
        except Exception as e:
            _LOGGER.error("AUTOARM Failed to arm: %s", e)
            self.app_health_tracker.record_runtime_error()
        finally:
            self.arming_in_progress.clear()
        return None

    def schedule_state(
        self,
        trigger_time: dt.datetime,
        state: AlarmControlPanelState | None,
        intervention: Intervention | None,
        source: ChangeSource | None = None,
        context: Context | None = None,
    ) -> None:
        source = source or (intervention.source if intervention else None)
        # so the change, when it comes, is known to be deferred from whatever asked for it
        change_context: dict[str, Any] = {"deferred_from": str(source)}

        job: Callable[[dt.datetime], Coroutine[Any, Any, None] | None]
        if state is None:
            _LOGGER.debug("AUTOARM Delayed reset, triggered at: %s, source%s", trigger_time, source)
            job = partial(
                self.delayed_reset_armed_state,
                intervention=intervention,
                source=source,
                requested_at=dt_util.now(),
                context=context,
                change_context=change_context,
            )
        else:
            _LOGGER.debug("AUTOARM Delayed arm %s, triggered at: %s, source%s", state, trigger_time, source)
            self.pending_arm = (dt_util.now(), state)

            job = partial(
                self.delayed_arm,
                arming_state=state,
                source=source,
                requested_at=self.pending_arm[0],
                context=context,
                change_context=change_context,
            )

        self.unsubscribes.append(
            async_track_point_in_time(
                self.hass,
                job,
                trigger_time,
            )
        )

    def cause(
        self,
        source: ChangeSource | None,
        summary: str | None = None,
        context: Context | None = None,
        deferred: bool = False,
        source_entity_id: str | None = None,
    ) -> Context:
        """Context for a change AutoArm makes, starting with an event so the logbook shows the cause

        A context passed in, such as one linked back to a button press, only gets the event if nothing has
        been fired with it yet, as the logbook takes the first event as the cause, which would otherwise be
        the panel action AutoArm calls
        """
        context = context or Context()
        if context.origin_event is not None:
            return context
        self.hass_api.fire_event(
            event_name="triggered",
            event_data={
                ATTR_ENTITY_ID: self.alarm_panel,
                "source": str(source or ChangeSource.UNKNOWN),
                "summary": summary,
                "deferred": deferred,
                "source_entity_id": source_entity_id,
            },
            context=context,
        )
        return context

    def record_intervention(
        self, source: ChangeSource, state: AlarmControlPanelState | None, context: Context | None = None
    ) -> Intervention:
        intervention = Intervention(dt_util.now(), source, state)
        self.interventions.append(intervention)
        self.publish_status("last_intervention", source, intervention.as_dict(), context=context)

        return intervention

    def publish_status(self, key: str, value: Any, attributes: dict[str, Any], context: Context | None = None) -> None:
        """Record the latest value for a status entity, and let the entity know, with the context of what caused it"""
        self.status[key] = StatusReport(value, attributes)
        async_dispatcher_send(self.hass, SIGNAL_STATUS_UPDATED, context)

    def has_intervention_since(self, cutoff: dt.datetime) -> bool:
        """Has there been a manual intervention since the cutoff time"""
        if not self.interventions:
            return False
        return any(intervention.created_at > cutoff for intervention in self.interventions)

    def last_state_intervention(self) -> Intervention | None:
        candidates: list[Intervention] = [i for i in self.interventions if i.state is not None]
        if candidates:
            return candidates[-1]
        return None

    async def on_sunrise(self, *args: Any) -> None:
        _LOGGER.debug("AUTOARM Sunrise")
        if not await self.sun_trigger_active(sunrise=True):
            _LOGGER.debug("AUTOARM Sunrise ignored, sunrise trigger is %s", self.sunrise_trigger)
            return
        now = dt_util.now()
        if not self.sunrise_earliest or now.time() >= self.sunrise_earliest:
            await self.reset_armed_state(source=ChangeSource.SUNRISE, night=False)
        else:
            _LOGGER.debug("AUTOARM Rescheduling delayed sunrise action to %s", self.sunrise_earliest)
            self.schedule_state(
                dt.datetime.combine(now.date(), self.sunrise_earliest, tzinfo=dt_util.DEFAULT_TIME_ZONE),
                intervention=None,
                state=None,
                source=ChangeSource.SUNRISE,
            )

    async def on_sunrise_latest(self, *args: Any) -> None:
        _LOGGER.debug("AUTOARM Sunrise latest cutoff reached")
        if not await self.sun_trigger_active(sunrise=True):
            _LOGGER.debug("AUTOARM Sunrise latest ignored, sunrise trigger is %s", self.sunrise_trigger)
            return
        # stands in for a sunrise that hasn't happened yet
        await self.reset_armed_state(source=ChangeSource.SUNRISE, night=False)

    async def on_sunset(self, *args: Any) -> None:
        _LOGGER.debug("AUTOARM Sunset")
        if not await self.sun_trigger_active(sunrise=False):
            _LOGGER.debug("AUTOARM Sunset ignored, sunset trigger is %s", self.sunset_trigger)
            return
        now = dt_util.now()
        if not self.sunset_earliest or now.time() >= self.sunset_earliest:
            await self.reset_armed_state(source=ChangeSource.SUNSET, night=True)
        else:
            _LOGGER.debug("AUTOARM Rescheduling delayed sunset action to %s", self.sunset_earliest)
            self.schedule_state(
                dt.datetime.combine(now.date(), self.sunset_earliest, tzinfo=dt_util.DEFAULT_TIME_ZONE),
                intervention=None,
                state=None,
                source=ChangeSource.SUNSET,
            )

    async def on_sunset_latest(self, *args: Any) -> None:
        _LOGGER.debug("AUTOARM Sunset latest cutoff reached")
        if not await self.sun_trigger_active(sunrise=False):
            _LOGGER.debug("AUTOARM Sunset latest ignored, sunset trigger is %s", self.sunset_trigger)
            return
        # stands in for a sunset that hasn't happened yet
        await self.reset_armed_state(source=ChangeSource.SUNSET, night=True)

    async def on_mobile_action(self, event: Event) -> None:
        _LOGGER.debug("AUTOARM Mobile Action: %s", event)
        source: ChangeSource = ChangeSource.MOBILE
        context: Context = child_context(event.context)
        action: str | None = event.data.get("action")
        if (
            action in MOBILE_ACTIONS
            and self.mobile_action_users
            and event.context.user_id not in self.mobile_action_users
        ):
            _LOGGER.warning(
                "AUTOARM Ignoring mobile action %s from user %s, not an allowed user", action, event.context.user_id
            )
            return

        match action:
            case "ALARM_PANEL_DISARM":
                self.record_intervention(source=source, state=AlarmControlPanelState.DISARMED, context=context)
                await self.arm(
                    AlarmControlPanelState.DISARMED,
                    source=source,
                    change_context={
                        "caller": "on_mobile_action",
                        "event_data": event.data,
                        "event_type": event.event_type,
                    },
                    context=context,
                )
            case "ALARM_PANEL_RESET":
                await self.reset_armed_state(
                    intervention=self.record_intervention(source=ChangeSource.BUTTON, state=None, context=context),
                    context=context,
                )
            case "ALARM_PANEL_AWAY":
                self.record_intervention(source=source, state=AlarmControlPanelState.ARMED_AWAY, context=context)
                await self.arm(
                    AlarmControlPanelState.ARMED_AWAY,
                    source=source,
                    change_context={
                        "caller": "on_mobile_action",
                        "event_data": event.data,
                        "event_type": event.event_type,
                    },
                    context=context,
                )
            case _:
                _LOGGER.debug("AUTOARM Ignoring mobile action: %s", event.data)

    @staticmethod
    def is_button_press(event: Event[EventStateChangedData]) -> bool:
        """A press turns a binary sensor on, or sets a button entity's last pressed time

        Not a binary sensor being released, or a button dropping out or coming back online
        """
        old_state: State | None = event.data["old_state"]
        new_state: State | None = event.data["new_state"]
        if new_state is None or new_state.state in (STATE_OFF, STATE_UNKNOWN, STATE_UNAVAILABLE):
            return False
        return old_state is None or old_state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE)

    async def on_alarm_state_button(
        self, state: AlarmControlPanelState, delay: dt.timedelta | None, event: Event[EventStateChangedData]
    ) -> None:
        _LOGGER.debug("AUTOARM Alarm %s Button: %s", state, event)
        if not self.is_button_press(event):
            return
        # caused now, as a delayed press notifies before the change
        context: Context = self.cause(ChangeSource.BUTTON, context=child_context(event.context))
        intervention = self.record_intervention(source=ChangeSource.BUTTON, state=state, context=context)
        if delay:
            self.schedule_state(dt_util.now() + delay, state, intervention, source=ChangeSource.BUTTON, context=context)
            if self.notifier:
                await self.notifier.notify(
                    ChangeSource.BUTTON,
                    from_state=self.armed_state(),
                    to_state=state,
                    message=await self.notifier.text(
                        "message_button_delay", state=await self.notifier.state_name(state), delay=str(delay)
                    ),
                    title=await self.notifier.text("title_button_delay", state=await self.notifier.state_name(state)),
                    context=context,
                    source_entity_id=event.data.get("entity_id"),
                )
        else:
            await self.arm(
                state,
                source=ChangeSource.BUTTON,
                change_context={
                    "caller": "on_alarm_state_button",
                    "entity_id": event.data.get("entity_id"),
                    "event_data": event.data,
                    "delay": str(delay),
                    "event_type": event.event_type,
                },
                context=context,
            )

    async def on_reset_button(self, delay: dt.timedelta | None, event: Event[EventStateChangedData]) -> None:
        _LOGGER.debug("AUTOARM Reset Button: %s", event)
        if not self.is_button_press(event):
            return
        # caused now, as a delayed press notifies before the change
        context: Context = self.cause(ChangeSource.BUTTON, context=child_context(event.context))
        called_off: AlarmControlPanelState | None = self.pending_arm_state()
        intervention = self.record_intervention(source=ChangeSource.BUTTON, state=None, context=context)
        if delay:
            self.schedule_state(dt_util.now() + delay, None, intervention, ChangeSource.BUTTON, context=context)
            if self.notifier:
                await self.notifier.notify(
                    ChangeSource.BUTTON,
                    message=await self.notifier.text("message_reset_delay", delay=str(delay)),
                    title=await self.notifier.text("title_reset_delay"),
                    context=context,
                    source_entity_id=event.data.get("entity_id"),
                )
        else:
            state_before: AlarmControlPanelState = self.armed_state()
            await self.reset_armed_state(
                intervention=self.record_intervention(source=ChangeSource.BUTTON, state=None, context=context),
                context=context,
                change_context={"entity_id": event.data.get("entity_id")},
            )
            if self.notifier and self.armed_state() == state_before:
                # no change of state to be notified, so the press would otherwise go unanswered
                message: str = (
                    await self.notifier.text(
                        "message_reset_cancelled",
                        state=await self.notifier.state_name(state_before),
                        cancelled_state=await self.notifier.state_name(called_off),
                    )
                    if called_off
                    else await self.notifier.text("message_reset", state=await self.notifier.state_name(state_before))
                )
                await self.notifier.notify(
                    ChangeSource.BUTTON,
                    from_state=state_before,
                    to_state=state_before,
                    message=message,
                    title=await self.notifier.text("title_reset"),
                    context=context,
                    source_entity_id=event.data.get("entity_id"),
                )

    async def on_occupancy_change(self, event: Event[EventStateChangedData]) -> None:
        """Listen for person state events

        Args:
        ----
            event (Event[EventStateChangedData]): state change event

        """
        entity_id, old, new, new_attributes = self._extract_event(event)
        if old == new:
            _LOGGER.debug(
                "AUTOARM Occupancy Non-state Change: %s, state:%s->%s, event: %s, attrs:%s",
                entity_id,
                old,
                new,
                event,
                new_attributes,
            )
            return
        _LOGGER.debug(
            "AUTOARM Occupancy state Change: %s, state:%s->%s, event: %s, attrs:%s",
            entity_id,
            old,
            new,
            event,
            new_attributes,
        )
        # every arrival or departure re-evaluates, as transitions can depend on who in particular is home
        arrived: bool = new == STATE_HOME
        if arrived and old not in (None, STATE_UNKNOWN, STATE_UNAVAILABLE):
            self.last_arrival = dt_util.now()
        if (arrived and not self.occupied_trigger) or (not arrived and not self.unoccupied_trigger):
            _LOGGER.debug(
                "AUTOARM Occupancy change ignored, %s trigger is off", "occupied" if arrived else "unoccupied"
            )
            return
        context: Context = child_context(event.context)
        if new in self.occupied_delay:
            self.schedule_state(
                dt_util.now() + self.occupied_delay[new],
                state=None,
                intervention=None,
                source=ChangeSource.OCCUPANCY,
                context=context,
            )
        else:
            await self.reset_armed_state(source=ChangeSource.OCCUPANCY, context=context)

    async def on_panel_change(self, event: Event[EventStateChangedData]) -> None:
        """Alarm Control Panel has been changed outside of AutoArm"""
        entity_id, old, new, new_attributes = self._extract_event(event)
        self.check_panel_code()
        if self._service_target is not None:
            if new == AlarmControlPanelState.ARMING:
                # exit delay - the panel's own change to the armed state follows later
                _LOGGER.debug("AUTOARM Panel Change arming via service (ignored): %s: %s-->%s", entity_id, old, new)
                return
            target, self._service_target = self._service_target, None
            if new == target:
                _LOGGER.debug("AUTOARM Panel Change via service (ignored): %s: %s-->%s", entity_id, old, new)
                return
        if new_attributes:
            changed_by = new_attributes.get(AlarmControlPanelEntityStateAttribute.CHANGED_BY)
            if changed_by and changed_by.startswith(f"{DOMAIN}."):
                _LOGGER.debug(
                    "AUTOARM Panel Change Ignored: %s,%s: %s-->%s",
                    entity_id,
                    event.event_type,
                    old,
                    new,
                )
                return
        new_state: AlarmControlPanelState | None = alarm_state_as_enum(new)
        old_state: AlarmControlPanelState | None = alarm_state_as_enum(old)

        _LOGGER.info(
            "AUTOARM Panel Change: %s,%s: %s-->%s",
            entity_id,
            event.event_type,
            old,
            new,
        )
        context: Context = child_context(event.context)
        self.record_intervention(ChangeSource.ALARM_PANEL, new_state, context=context)
        if new in ZOMBIE_STATES:
            _LOGGER.warning("AUTOARM Dezombifying %s ...", new)
            await self.reset_armed_state(source=ChangeSource.ZOMBIFICATION, context=context)
        elif new != old:
            if self.notifier:
                await self.notifier.notify(
                    ChangeSource.ALARM_PANEL, old_state, new_state, context=context, source_entity_id=self.alarm_panel
                )
        else:
            _LOGGER.debug("AUTOARM panel change leaves state unchanged at %s", new)

    async def housekeeping(self, triggered_at: dt.datetime) -> None:
        _LOGGER.debug("AUTOARM Housekeeping starting, triggered at %s", triggered_at)
        now = dt_util.now()
        self.interventions = [
            i for i in self.interventions if now < i.created_at + dt.timedelta(minutes=self.intervention_ttl)
        ]
        for cal in self.calendars:
            async with cal.poll_lock:
                await cal.prune_events()
        _LOGGER.debug("AUTOARM Housekeeping finished")
