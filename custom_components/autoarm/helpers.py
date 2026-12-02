import datetime as dt
import logging
import re
from typing import TYPE_CHECKING, Any, override

import homeassistant.util.dt as dt_util
from homeassistant.components.alarm_control_panel.const import AlarmControlPanelState
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.json import ExtendedJSONEncoder

from .const import SIGNAL_STATUS_UPDATED, ChangeSource

if TYPE_CHECKING:
    from collections.abc import Callable

_LOGGER = logging.getLogger(__name__)


def friendly_state(state: str) -> str:
    """Alarm state as shown to people, Armed Away rather than armed_away"""
    return str(state).replace("_", " ").title()


def alarm_state_as_enum(state_str: str | None) -> AlarmControlPanelState | None:
    if state_str is None:
        return None
    try:
        return AlarmControlPanelState(state_str)
    except ValueError as e:
        _LOGGER.warning("AUTOARM Invalid alarm state: %s", e)
        return None


def change_source_as_enum(source_str: str | None) -> ChangeSource | None:
    if source_str is None:
        return None
    try:
        return ChangeSource(source_str)
    except ValueError as e:
        _LOGGER.warning("AUTOARM Invalid change source: %s", e)
        return None


def time_of_day_kind(entity_id: str | None) -> str:
    """What to call the entity behind a time of day change, a Schedule or else a Times of the Day sensor"""
    return "schedule" if entity_id and entity_id.startswith("schedule.") else "times of the day sensor"


def child_context(parent: Context | None) -> Context:
    """Context for AutoArm's reaction to an event or action, linked back to what caused it"""
    if parent is None:
        return Context()
    return Context(user_id=parent.user_id, parent_id=parent.id)


def safe_state(state: State | None) -> str | None:
    try:
        return state.state if state is not None else None
    except Exception as e:
        _LOGGER.debug("AUTOARM Failed to load state %s: %s", state, e)
        return None


class Limiter:
    """Rate limiting tracker"""

    def __init__(self, window: dt.timedelta, max_calls: int = 4) -> None:
        self.calls: list[dt.datetime] = []
        self.window: dt.timedelta = window
        self.max_calls: int = max_calls
        _LOGGER.debug(
            "AUTOARM Rate limiter initialized with window %s and max_calls %s",
            window,
            max_calls,
        )

    def triggered(self) -> bool:
        """Register a call and check if window based rate limit triggered"""
        cut_off: dt.datetime = dt_util.now() - self.window
        self.calls.append(dt_util.now())
        in_scope = 0

        for call in self.calls[:]:
            if call >= cut_off:
                in_scope += 1
            else:
                self.calls.remove(call)

        return in_scope > self.max_calls


def deobjectify(obj: object) -> dict[Any, Any] | str | int | float | bool | None:
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, (dt.datetime, dt.time, dt.date)):
        return obj.isoformat()
    as_dict: Callable[[], dict[Any, Any]] | None = getattr(obj, "as_dict", None)
    if as_dict is None:
        return str(obj)
    return as_dict()


class AppHealthTracker:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.initialized = False
        self.initialization_errors: dict[str, int] = {}
        self.failures = 0

    def app_initialized(self) -> None:
        self.initialized = True
        async_dispatcher_send(self.hass, SIGNAL_STATUS_UPDATED)

    def record_initialization_error(self, stage: str) -> None:
        self.initialization_errors.setdefault(stage, 0)
        self.initialization_errors[stage] += 1
        self.failures += 1
        async_dispatcher_send(self.hass, SIGNAL_STATUS_UPDATED)

    def record_runtime_error(self) -> None:
        self.failures += 1
        async_dispatcher_send(self.hass, SIGNAL_STATUS_UPDATED)


class ExtendedExtendedJSONEncoder(ExtendedJSONEncoder):
    @override
    def default(self, o: Any) -> Any:
        if isinstance(o, dt.time):
            return o.isoformat()
        if isinstance(o, dt.timedelta):
            td: dt.timedelta = o
            return f"{td.seconds} seconds"
        if isinstance(o, re.Pattern):
            return {o.pattern}
        return super().default(o)
