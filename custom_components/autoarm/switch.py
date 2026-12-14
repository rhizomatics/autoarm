"""Switches for the Auto Arm options that make sense to turn on and off from day to day"""

from dataclasses import dataclass
from typing import Any, override

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .autoarming import AlarmArmer, AutoArmConfigEntry
from .config_flow import CONF_CALENDAR_CONFIRM_CHANGES, CONF_NOTIFY_ENABLED, CONF_SENTENCE_ARM
from .entity import AutoArmEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class AutoArmSwitchEntityDescription(SwitchEntityDescription):
    """An option, by its key, and its value when it's never been set"""

    default: bool


# not disarming by voice, which would let anyone who can use the switch, admin or not, open it to anyone near Assist
SWITCHES: tuple[AutoArmSwitchEntityDescription, ...] = (
    AutoArmSwitchEntityDescription(
        key=CONF_NOTIFY_ENABLED,
        translation_key=CONF_NOTIFY_ENABLED,
        entity_category=EntityCategory.CONFIG,
        default=True,
    ),
    AutoArmSwitchEntityDescription(
        key=CONF_CALENDAR_CONFIRM_CHANGES,
        translation_key=CONF_CALENDAR_CONFIRM_CHANGES,
        entity_category=EntityCategory.CONFIG,
        default=True,
    ),
    AutoArmSwitchEntityDescription(
        key=CONF_SENTENCE_ARM, translation_key=CONF_SENTENCE_ARM, entity_category=EntityCategory.CONFIG, default=True
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: AutoArmConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(AutoArmOptionSwitch(entry.runtime_data, entry, description) for description in SWITCHES)


class AutoArmOptionSwitch(AutoArmEntity, SwitchEntity):
    """Turns an option on or off, as the options would, so Auto Arm reloads with it

    Only for administrators, as only they can change the options, or for automations, which have no user
    """

    entity_description: AutoArmSwitchEntityDescription  # ty: ignore[incompatible-mutable-override]

    def __init__(
        self, armer: AlarmArmer, entry: AutoArmConfigEntry, description: AutoArmSwitchEntityDescription
    ) -> None:
        super().__init__(armer, entry, Platform.SWITCH, description)
        self._entry = entry

    @property
    @override
    def is_on(self) -> bool:  # ty: ignore[incompatible-property-override]
        return bool(self._entry.options.get(self.entity_description.key, self.entity_description.default))

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

    async def _set(self, value: bool) -> None:
        if self._context is not None and self._context.user_id is not None:
            user = await self.hass.auth.async_get_user(self._context.user_id)
            if user is None or not user.is_admin:
                raise Unauthorized(context=self._context)
        self.hass.config_entries.async_update_entry(
            self._entry, options={**self._entry.options, self.entity_description.key: value}
        )
