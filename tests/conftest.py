"""A real Home Assistant for the tests, without pytest-homeassistant-custom-component.

That helper lags Home Assistant releases by weeks; this setup runs on any
release, so the weekly check tests the newest one the day it is out.
"""

from pathlib import Path

import pytest

import homeassistant  # noqa: F401  # must be imported before anything imports httpx
from homeassistant import auth, bootstrap, config_entries, loader
from homeassistant.core import HomeAssistant, ServiceCall

PROJECT = Path(__file__).parent.parent


@pytest.fixture
async def hass(tmp_path: Path):
    """A started-up Home Assistant with registries."""
    (tmp_path / "custom_components").symlink_to(PROJECT / "custom_components")
    hass = HomeAssistant(str(tmp_path))
    hass.config.skip_pip = True
    hass.config.language = "en"
    hass.config.location_name = "Home"
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    assert await bootstrap.async_load_base_functionality(hass)
    hass.auth = await auth.auth_manager_from_config(hass, [], [])
    yield hass
    await hass.async_stop(force=True)


@pytest.fixture
def light_calls(hass: HomeAssistant) -> list[ServiceCall]:
    """Record light.turn_on instead of turning anything on."""
    calls: list[ServiceCall] = []

    async def record(call: ServiceCall) -> None:
        calls.append(call)

    hass.services.async_register("light", "turn_on", record)
    return calls
