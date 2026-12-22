"""Legacy charging regressions using HA's real event bus, without an inverter."""

from datetime import time
import socket
from types import SimpleNamespace
from unittest.mock import AsyncMock

from homeassistant.core import HomeAssistant
import pytest

from custom_components.foxess_em.charge.charge_service import ChargeService

SOC_ENTITY = "sensor.synthetic_battery_soc"


@pytest.fixture(autouse=True)
def prohibit_network(monkeypatch):
    """Tests must never reach a real inverter, Home Assistant or other host."""

    def blocked(*_args, **_kwargs):
        raise AssertionError("network access is forbidden in charging tests")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)


def make_service(hass, *, target=80, active=True, custom_profile=False):
    """Build the actual controller with a write-recording transport boundary."""
    fox = SimpleNamespace(
        start_force_charge_off_peak=AsyncMock(),
        stop_force_charge=AsyncMock(),
        set_charge_current=AsyncMock(),
        set_min_soc=AsyncMock(),
    )
    service = ChargeService(
        hass,
        battery_controller=SimpleNamespace(),
        forecast_controller=SimpleNamespace(),
        fox=fox,
        peak_utils=SimpleNamespace(),
        eco_start_time=time(0, 30),
        eco_end_time=time(5, 30),
        battery_soc=SOC_ENTITY,
        original_soc=0.1,
        charge_amps=20,
        battery_volts=160,
    )
    service._perc_target = target
    service._charge_active = active
    service.set_custom_charge_profile(custom_profile)
    return service, fox


async def emit_soc(hass, value, *, entity_id=SOC_ENTITY):
    """Exercise the registered HA listener rather than calling its method."""
    if value is None:
        hass.states.async_remove(entity_id)
    else:
        hass.states.async_set(entity_id, value)
    await hass.async_block_till_done()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("target", "active", "soc", "command"),
    [
        (80, True, "79", None),
        (80, True, "80", "stop"),
        (80, True, "81", "stop"),
        (80, False, "78", None),
        (80, False, "77.9", "start"),
        (80, False, "80", None),
        (100, True, "100", None),
        (100, False, "97", "start"),
        (0, True, "0", "stop"),
    ],
)
async def test_soc_event_preserves_charge_decisions(
    tmp_path, target, active, soc, command
):
    """Preserve the target, strict hysteresis and 100% balancing semantics."""
    hass = HomeAssistant(str(tmp_path))
    service, fox = make_service(hass, target=target, active=active)
    service._start_listening()
    try:
        await emit_soc(hass, soc)
        assert fox.stop_force_charge.await_count == (1 if command == "stop" else 0)
        assert fox.start_force_charge_off_peak.await_count == (
            1 if command == "start" else 0
        )
        fox.set_charge_current.assert_not_awaited()
        fox.set_min_soc.assert_not_awaited()
        assert service._charge_active == (
            command == "start" if command is not None else active
        )
    finally:
        service.unload()
        await hass.async_stop()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "soc",
    [None, "unknown", "unavailable", "invalid", "", "NaN", "inf", "-inf", "-1", "101"],
)
async def test_invalid_soc_does_not_issue_commands(tmp_path, caplog, soc):
    """Entity removal and bad measurements must not dispatch unsafe commands."""
    hass = HomeAssistant(str(tmp_path))
    await emit_soc(hass, "50")
    service, fox = make_service(hass, target=80, active=False, custom_profile=True)
    service._start_listening()
    try:
        await emit_soc(hass, soc)
        for mock in vars(fox).values():
            mock.assert_not_awaited()
        assert not service._charge_active
        assert not [record for record in caplog.records if record.levelname == "ERROR"]
        # A later valid measurement must still reach the same listener.
        await emit_soc(hass, "51")
        fox.start_force_charge_off_peak.assert_awaited_once()
    finally:
        service.unload()
        await hass.async_stop()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("soc", "amps"), [("90.5", 19), ("95", 10), ("99.5", 2), ("100", 2)]
)
async def test_custom_profile_still_tapers_charge_current(tmp_path, soc, amps):
    """The event adapter must preserve tapering, its ceiling and minimum."""
    hass = HomeAssistant(str(tmp_path))
    service, fox = make_service(hass, target=100, custom_profile=True)
    service._start_listening()
    try:
        await emit_soc(hass, soc)
        fox.set_charge_current.assert_awaited_once_with(amps)
        fox.stop_force_charge.assert_not_awaited()
        fox.start_force_charge_off_peak.assert_not_awaited()
    finally:
        service.unload()
        await hass.async_stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("cleanup", ["stop", "unload"])
async def test_listener_filters_entity_and_cleans_up(tmp_path, cleanup):
    """Only the configured entity is observed; cancellation detaches it."""
    hass = HomeAssistant(str(tmp_path))
    service, fox = make_service(hass)
    service._start_listening()
    assert len(service._unload_listeners) == 1
    try:
        await emit_soc(hass, "90", entity_id="sensor.synthetic_other_soc")
        fox.stop_force_charge.assert_not_awaited()
        if cleanup == "stop":
            service._stop_listening()
        else:
            service.unload()
        assert service._unload_listeners == []
        await emit_soc(hass, "90")
        for mock in vars(fox).values():
            mock.assert_not_awaited()
    finally:
        service.unload()
        await hass.async_stop()
