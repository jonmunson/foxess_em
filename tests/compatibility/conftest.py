"""Synthetic fixtures: real HA/controller objects, no production configuration."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntries, ConfigEntry
from homeassistant.core import HomeAssistant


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
    instance.config_entries = ConfigEntries(instance, instance.config)
    # Do not fire HA_STARTED: recorder history/Solcast startup acquisition is
    # outside these focused tests and all network is blocked by pytest-socket.
    yield instance
    await instance.async_stop()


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
