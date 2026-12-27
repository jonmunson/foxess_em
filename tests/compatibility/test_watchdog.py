"""Issue #12: focused real HA setup, restoration, and lifecycle regressions.

Platform forwarding is a harness boundary, explicitly not end-to-end HA boot.
No invented controller attributes or live home configuration are used.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from custom_components.foxess_em import async_setup_entry, async_unload_entry
from custom_components.foxess_em.const import FORECAST, PLATFORMS
from custom_components.foxess_em.forecast.forecast_controller import ForecastController
from .conftest import make_entry


async def test_complete_entry_setup_and_reload(hass, entry, external_io):
    """Real controllers and service registry; platform scheduling is mocked."""
    with patch.object(hass.config_entries, "async_forward_entry_setups", new=AsyncMock()) as forward, patch.object(
        hass.config_entries, "async_forward_entry_unload", new=AsyncMock(return_value=True)
    ):
        for _ in range(2):
            assert await async_setup_entry(hass, entry)
            assert forward.await_args.args == (entry, PLATFORMS)
            for service in ("start_force_charge_now", "start_force_charge_off_peak", "stop_force_charge", "clear_schedule"):
                assert hass.services.has_service("foxess_em", service)
            controllers = hass.data["foxess_em"][entry.entry_id]["controllers"]
            assert set(controllers) == {"average", "battery", "forecast", "charge"}
            assert await async_unload_entry(hass, entry)
            assert entry.entry_id not in hass.data["foxess_em"]
        assert forward.await_count == 2


async def test_unload_removes_control_services(hass, entry, external_io):
    """A stale registered control service must not outlive its controller."""
    with patch.object(hass.config_entries, "async_forward_entry_setups", new=AsyncMock()), patch.object(
        hass.config_entries, "async_forward_entry_unload", new=AsyncMock(return_value=True)
    ):
        assert await async_setup_entry(hass, entry)
        assert await async_unload_entry(hass, entry)
    assert not hass.services.has_service("foxess_em", "start_force_charge_now")


async def test_fresh_forecast_cache_reloads_with_original_timestamp(hass):
    """Exercise actual load/resample, not a fabricated controller cache field."""
    stamp = datetime.now(timezone.utc) - timedelta(hours=2)
    raw = [{"period_start": stamp.isoformat(), "period_end": (stamp + timedelta(minutes=30)).isoformat(), "pv_estimate": 1.25}]
    hass.states.async_set(FORECAST, "0", {"last_update": stamp.isoformat(), "forecast": raw})
    api = MagicMock()
    api.async_get_sites = AsyncMock(return_value={"sites": []})
    api.async_get_data = AsyncMock()
    for _ in range(2):
        controller = ForecastController(hass, api)
        await controller.load()
        assert controller.ready()
        assert controller._api.raw_data() == raw
        assert controller._last_update == stamp
        api.async_get_data.assert_not_awaited()
        controller.unload()


async def test_sparse_options_preserve_required_settings(hass, synthetic_data, external_io):
    """Intentionally red on main: sparse options erase data during setup."""
    entry = make_entry(synthetic_data, {"eco_start_time": "01:00:00"})
    with patch.object(hass.config_entries, "async_update_entry") as update, patch.object(
        hass.config_entries, "async_forward_entry_setups", new=AsyncMock()
    ), patch.object(hass.config_entries, "async_forward_entry_unload", new=AsyncMock(return_value=True)):
        # This must successfully set up; exceptions are real regression failures,
        # not expected failures. The API spy also checks any persisted update.
        assert await async_setup_entry(hass, entry)
        assert hass.data["foxess_em"][entry.entry_id]["controllers"]["charge"]._eco_start_time.isoformat() == "01:00:00"
        if update.called:
            persisted = update.call_args.kwargs.get("data", entry.data)
            for key in ("connection_type", "fox_modbus_host", "aux_power", "key", "battery_soc"):
                assert persisted[key] == synthetic_data[key]
        assert await async_unload_entry(hass, entry)


def test_external_network_is_disabled():
    import socket
    from pytest_socket import SocketBlockedError
    with pytest.raises(SocketBlockedError):
        socket.socket(socket.AF_INET, socket.SOCK_STREAM)
