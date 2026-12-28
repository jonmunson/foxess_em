"""Issue #12: focused real HA setup, restoration, and lifecycle regressions.

Focused tests retain their small harness boundary; managed tests exercise real
platform forwarding, startup and disk-backed restart. HTTP serving and data
acquisition are isolated, with no live home configuration.
"""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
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


async def test_real_platform_forwarding_creates_entities_and_unloads(platform_hass, entry, external_io, startup_io, caplog):
    """Managed setup/start/reload/unload with actual registries and platforms."""
    import logging
    from homeassistant.core import CoreState
    from homeassistant.helpers import entity_registry as er

    hass = platform_hass
    hass.states.async_set("sensor.synthetic_soc", "50")
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    registry = er.async_get(hass)
    entity_ids = {row.entity_id for row in er.async_entries_for_config_entry(registry, entry.entry_id)}
    # The calendar intentionally has no unique_id and is not registry-backed.
    assert {entity_id.split(".")[0] for entity_id in entity_ids} == set(PLATFORMS) - {"calendar"}
    forecast_id = registry.async_get_entity_id("sensor", "foxess_em", "foxess_em_FoxESS EM: Forecast")
    assert forecast_id in entity_ids
    active_ids = {row.entity_id for row in er.async_entries_for_config_entry(registry, entry.entry_id) if row.disabled_by is None}
    live_ids = active_ids | {"calendar.foxess_energy_management"}
    assert not {entity_id for entity_id in live_ids if hass.states.get(entity_id) is None}
    await hass.async_start()
    await hass.async_block_till_done()
    assert hass.state is CoreState.running
    controllers = hass.data["foxess_em"][entry.entry_id]["controllers"]
    assert controllers["forecast"].ready()
    assert controllers["average"].ready()
    assert startup_io.await_count == 1
    await hass.services.async_call("foxess_em", "start_force_charge_now", {}, blocking=True)
    external_io.start_force_charge_now.assert_awaited_once()

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert {row.entity_id for row in er.async_entries_for_config_entry(registry, entry.entry_id)} == entity_ids
    assert all(hass.states.get(entity_id) is not None for entity_id in live_ids)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert entry.entry_id not in hass.data["foxess_em"]
    # HA retains registry-backed unavailable placeholders after unloading.
    for entity_id in live_ids:
        state = hass.states.get(entity_id)
        assert state is None or (state.state == "unavailable" and state.attributes.get("restored") is True), (entity_id, state)
    assert not [record for record in caplog.records if record.levelno >= logging.ERROR
                and record.name.startswith(("custom_components.foxess_em", "homeassistant", "asyncio"))]


async def test_unload_removes_control_services(hass, entry, external_io):
    """A stale registered control service must not outlive its controller."""
    with patch.object(hass.config_entries, "async_forward_entry_setups", new=AsyncMock()), patch.object(
        hass.config_entries, "async_forward_entry_unload", new=AsyncMock(return_value=True)
    ):
        assert await async_setup_entry(hass, entry)
        assert await async_unload_entry(hass, entry)
    assert not hass.services.has_service("foxess_em", "start_force_charge_now")


async def test_disk_restart_preserves_registry_switch_and_legacy_forecast_cache(platform_hass, entry, external_io, startup_io):
    """New HA instance, same temporary storage; no handcrafted restore cache."""
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers import entity_registry as er
    from .conftest import initialize_platform_hass

    hass = platform_hass
    hass.states.async_set("sensor.synthetic_soc", "50")
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    forecast_id = registry.async_get_entity_id("sensor", "foxess_em", "foxess_em_FoxESS EM: Forecast")
    # Model an existing installation's legacy ID, which the controller reads.
    registry.async_update_entity(forecast_id, new_entity_id=FORECAST)
    await hass.async_block_till_done()
    await hass.async_start()
    await hass.async_block_till_done()
    assert startup_io.await_count == 1
    switch_id = next(row.entity_id for row in er.async_entries_for_config_entry(registry, entry.entry_id)
                     if row.entity_id.endswith("disable_auto_charge"))
    await hass.services.async_call("switch", "turn_on", {"entity_id": switch_id}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(switch_id).state == "on"
    entity_ids = {row.entity_id for row in er.async_entries_for_config_entry(registry, entry.entry_id)}
    stamp = hass.data["foxess_em"][entry.entry_id]["controllers"]["forecast"]._last_update
    await hass.async_stop()
    import json
    from pathlib import Path
    persisted = json.loads(Path(hass.config.path(".storage", "core.restore_state")).read_text())
    saved_states = {row["state"]["entity_id"]: row["state"] for row in persisted["data"]}
    assert saved_states[switch_id]["state"] == "on"
    assert saved_states[FORECAST]["attributes"]["forecast"]
    assert datetime.fromisoformat(saved_states[FORECAST]["attributes"]["last_update"]) == stamp

    restarted = HomeAssistant(hass.config.config_dir)
    try:
        await initialize_platform_hass(restarted)
        restored_entry = restarted.config_entries.async_get_entry(entry.entry_id)
        assert restored_entry is not None
        assert dict(restored_entry.data) == dict(entry.data)
        assert await restarted.config_entries.async_setup(restored_entry.entry_id)
        await restarted.async_block_till_done()
        restored_registry = er.async_get(restarted)
        assert {row.entity_id for row in er.async_entries_for_config_entry(restored_registry, entry.entry_id)} == entity_ids
        assert restarted.states.get(switch_id).state == "on"
        restarted.states.async_set("sensor.synthetic_soc", "50")
        await restarted.async_start()
        await restarted.async_block_till_done()
        controller = restarted.data["foxess_em"][entry.entry_id]["controllers"]["forecast"]
        assert controller.ready()
        assert controller._last_update == stamp
        visible = restarted.states.get(FORECAST)
        assert visible.attributes["forecast"] == saved_states[FORECAST]["attributes"]["forecast"]
        assert visible.attributes["last_update"] == stamp
        assert startup_io.await_count == 1
    finally:
        await restarted.async_stop()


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
