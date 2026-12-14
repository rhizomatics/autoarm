"""Triggers for automations to follow the changes Auto Arm makes"""

from typing import TYPE_CHECKING, Any, cast, override

from homeassistant.const import CONF_OPTIONS, CONF_SOURCE
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.trigger import Trigger, TriggerActionRunner, TriggerConfig
from homeassistant.helpers.typing import ConfigType

from .compat import vol
from .const import DOMAIN, PUBLIC_ALARM_STATES, ChangeSource

if TYPE_CHECKING:
    # not in Home Assistant before 2026.12, where the runner is only given the action
    from homeassistant.helpers.trigger import TriggerNotTriggeredReporter

TRIGGER_STATE_CHANGED = "state_changed"
CONF_TO_STATE = "to_state"
EVENT_CHANGE = f"{DOMAIN}_change"

_STATE_CHANGED_SCHEMA = vol.Schema({
    vol.Required(CONF_OPTIONS, default=dict): {
        vol.Optional(CONF_TO_STATE, default=list): vol.All(cv.ensure_list, [vol.In(PUBLIC_ALARM_STATES)]),
        vol.Optional(CONF_SOURCE, default=list): vol.All(cv.ensure_list, [vol.In([str(s) for s in ChangeSource])]),
    }
})


class StateChangedTrigger(Trigger):
    """Auto Arm changed the alarm state, optionally only to some states or for some causes"""

    @override
    @classmethod
    async def async_validate_config(cls, hass: HomeAssistant, config: ConfigType) -> ConfigType:
        return cast("ConfigType", _STATE_CHANGED_SCHEMA(config))

    def __init__(self, hass: HomeAssistant, config: TriggerConfig) -> None:
        super().__init__(hass, config)
        options: dict[str, Any] = config.options or {}
        self._to_states: list[str] = options.get(CONF_TO_STATE, [])
        self._sources: list[str] = options.get(CONF_SOURCE, [])

    @override
    async def async_attach_runner(
        self, run_action: TriggerActionRunner, did_not_trigger: TriggerNotTriggeredReporter | None = None
    ) -> CALLBACK_TYPE:
        @callback
        def on_change(event: Event[dict[str, Any]]) -> None:
            to_state: str = str(event.data.get("new_state"))
            source: str = str(event.data.get("change_source"))
            if (self._to_states and to_state not in self._to_states) or (self._sources and source not in self._sources):
                return
            run_action(
                {
                    "alarm_panel": event.data.get("panel"),
                    "from_state": event.data.get("original_state"),
                    "to_state": to_state,
                    "source": source,
                    "occupied": event.data.get("occupied"),
                    "night": event.data.get("night"),
                },
                f"Auto Arm set {event.data.get('panel')} to {to_state} for {source}",
                event.context,
            )

        return self._hass.bus.async_listen(EVENT_CHANGE, on_change)


TRIGGERS: dict[str, type[Trigger]] = {TRIGGER_STATE_CHANGED: StateChangedTrigger}


async def async_get_triggers(hass: HomeAssistant) -> dict[str, type[Trigger]]:
    """Triggers offered by Auto Arm"""
    return TRIGGERS
