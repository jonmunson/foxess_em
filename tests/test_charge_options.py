"""Charging-period options must persist without losing Enhanced settings."""

import asyncio
from types import SimpleNamespace

import homeassistant  # noqa: F401 -- bootstrap HA's validation backend first
import pytest
import voluptuous as vol

from custom_components.foxess_em.config_flow import EnhancedOptionsFlowHandler
from custom_components.foxess_em.const import (
    ECO_END_TIME,
    ECO_START_TIME,
    ENHANCED_ENABLED,
    ENHANCED_HISTORY_DAYS,
    ENHANCED_MODE,
)


def make_flow():
    entry = SimpleNamespace(
        data={ECO_START_TIME: "00:30:00", ECO_END_TIME: "04:30:00"},
        options={
            ECO_END_TIME: "05:30:00",
            ENHANCED_ENABLED: True,
            ENHANCED_MODE: "blend",
            ENHANCED_HISTORY_DAYS: 14,
            "synthetic_existing_option": "preserve",
        },
    )
    flow = EnhancedOptionsFlowHandler(entry)
    flow.async_show_form = lambda **kwargs: kwargs
    flow.async_create_entry = lambda **kwargs: kwargs
    return flow, entry


def test_charge_window_defaults_prefer_options_over_entry_data():
    flow, entry = make_flow()
    form = asyncio.run(flow.async_step_init())
    values = form["data_schema"]({})
    assert values[ECO_START_TIME] == "00:30:00"
    assert values[ECO_END_TIME] == "05:30:00"
    assert values[ENHANCED_ENABLED] is True
    assert values[ENHANCED_MODE] == "blend"
    assert entry.data[ECO_END_TIME] == "04:30:00"


def test_saving_charge_window_preserves_unrelated_existing_options():
    flow, entry = make_flow()
    form = asyncio.run(flow.async_step_init())
    values = form["data_schema"]({ECO_END_TIME: "06:30:00"})
    result = asyncio.run(flow.async_step_init(values))
    assert result["data"][ECO_END_TIME] == "06:30:00"
    assert result["data"][ECO_START_TIME] == "00:30:00"
    assert result["data"][ENHANCED_ENABLED] is True
    assert result["data"]["synthetic_existing_option"] == "preserve"
    assert entry.options[ECO_END_TIME] == "05:30:00"


@pytest.mark.parametrize("invalid", ["25:30:00", "05:99:00", "not-a-time"])
def test_charge_window_rejects_invalid_local_times(invalid):
    flow, _ = make_flow()
    form = asyncio.run(flow.async_step_init())
    with pytest.raises(vol.Invalid):
        form["data_schema"]({ECO_END_TIME: invalid})
