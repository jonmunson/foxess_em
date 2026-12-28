"""Synthetic fixtures: real HA/controller objects, no production configuration."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntries, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant import loader


@pytest.fixture
def synthetic_data():
    return {
        "connection_type": "Modbus TCP", "fox_modbus_host": "inverter.invalid",
        "fox_modbus_port": 502, "fox_modbus_slave": 247,
        "key": "synthetic-not-a-credential", "eco_start_time": "00:30:00",
        "eco_end_time": "04:30:00", "dawn_buffer": 1, "day_buffer": 2,
        "capacity": 10.4, "min_soc": 0.11,
        "battery_soc": "sensor.synthetic_soc", "house_power": "sensor.synthetic_load",
        "aux_power": ["sensor.synthetic_aux"], "charge_amps": 18, "battery_volts": 208,
    }


def make_entry(data, options=None):
    return ConfigEntry(
        version=2, minor_version=1, domain="foxess_em", title="Synthetic watchdog",
        data=data, options=options or {}, source="user", entry_id="synthetic-watchdog",
        unique_id=None, discovery_keys={}, subentries_data=(),
    )


@pytest.fixture
def entry(synthetic_data):
    return make_entry(synthetic_data)


@pytest.fixture
async def hass(tmp_path):
    instance = HomeAssistant(str(tmp_path))
    instance.config_entries = ConfigEntries(instance, {})
    loader.async_setup(instance)
    # Do not fire HA_STARTED: recorder history/Solcast startup acquisition is
    # outside these focused tests and all network is blocked by pytest-socket.
    yield instance
    await instance.async_stop()


async def initialize_platform_hass(hass):
    """Initialize HA registries/storage and recorder for managed entry setup."""
    from homeassistant.bootstrap import async_load_base_functionality
    from homeassistant.config_entries import ConfigEntries
    from homeassistant.helpers.recorder import async_initialize_recorder

    hass.config_entries = ConfigEntries(hass, {})
    if "custom_components" not in hass.data:
        loader.async_setup(hass)
    assert await async_load_base_functionality(hass)
    async_initialize_recorder(hass)
    # Calendar registers an HTTP view. Keep that network-serving boundary fake;
    # calendar itself, its entities and every platform forward remain real.
    hass.http = MagicMock()
    hass.config.components.add("http")
    return hass


@pytest.fixture
async def platform_hass(hass):
    return await initialize_platform_hass(hass)


@pytest.fixture
def startup_io():
    """Synthetic acquisition only; controllers, recorder and entity I/O are real."""
    from datetime import datetime, timedelta, timezone
    from homeassistant.core import State

    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    forecast = [
        {"period_start": (start + timedelta(minutes=30 * i)).isoformat(),
         "period_end": (start + timedelta(minutes=30 * (i + 1))).isoformat(),
         "pv_estimate": 0.25}
        for i in range(96)
    ]

    def synthetic_history(instance, begin, end, entity_id):
        return {entity_id: [State(entity_id, "0.5", last_changed=begin),
                            State(entity_id, "0.5", last_changed=end - timedelta(hours=1))]}

    with patch("custom_components.foxess_em.forecast.solcast_api.SolcastApiClient.async_get_sites",
               new=AsyncMock(return_value={"sites": [{"resource_id": "synthetic-site"}]})), patch(
        "custom_components.foxess_em.forecast.solcast_api.SolcastApiClient.async_get_data",
        new=AsyncMock(return_value=forecast)
    ) as fetch, patch(
        "custom_components.foxess_em.average.average_model.history.state_changes_during_period",
        side_effect=synthetic_history
    ):
        yield fetch


@pytest.fixture
def external_io():
    service = MagicMock()
    service.start_force_charge_now = AsyncMock()
    service.start_force_charge_off_peak = AsyncMock()
    service.stop_force_charge = AsyncMock()
    with patch("custom_components.foxess_em.async_get_clientsession", return_value=MagicMock()), patch(
        "custom_components.foxess_em.FoxModbus"
    ), patch("custom_components.foxess_em.FoxModbuservice", return_value=service):
        yield service
