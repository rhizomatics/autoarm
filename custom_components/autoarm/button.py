"""Button to reset the alarm state, as a reset button or the reset_state action would"""

from typing import override

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .autoarming import AlarmArmer, AutoArmConfigEntry
from .const import ChangeSource
from .entity import AutoArmEntity

PARALLEL_UPDATES = 0

RESET = ButtonEntityDescription(key="reset", translation_key="reset")


async def async_setup_entry(
    hass: HomeAssistant, entry: AutoArmConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([AutoArmResetButton(entry.runtime_data, entry)])


class AutoArmResetButton(AutoArmEntity, ButtonEntity):
    def __init__(self, armer: AlarmArmer, entry: AutoArmConfigEntry) -> None:
        super().__init__(armer, entry, Platform.BUTTON, RESET)

    @override
    async def async_press(self) -> None:
        await self.armer.reset_armed_state(
            intervention=self.armer.record_intervention(source=ChangeSource.ACTION, state=None, context=self._context),
            context=self._context,
        )
