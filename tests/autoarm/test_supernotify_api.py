from unittest.mock import Mock, patch

import pytest
from awesomeversion import AwesomeVersion
from homeassistant.core import HomeAssistant
from homeassistant.loader import IntegrationNotFound

from custom_components.autoarm.supernotify_api import supports_source


@pytest.mark.parametrize(
    ("version", "supported"),
    [("2.21.0", False), ("2.22.0b4", False), ("2.22.0", True), ("2.23.1", True), (None, False)],
)
async def test_source_only_for_supernotify_that_keeps_it(
    hass: HomeAssistant, version: str | None, supported: bool
) -> None:
    integration = Mock(version=AwesomeVersion(version) if version else None)
    with patch("custom_components.autoarm.supernotify_api.async_get_integration", return_value=integration):
        assert await supports_source(hass) is supported


async def test_no_source_without_supernotify(hass: HomeAssistant) -> None:
    with patch(
        "custom_components.autoarm.supernotify_api.async_get_integration",
        side_effect=IntegrationNotFound("supernotify"),
    ):
        assert await supports_source(hass) is False
