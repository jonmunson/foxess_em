"""Check real HA platform imports in clean processes, independent of test order."""

import subprocess
import sys

import pytest


def run_smoke(code):
    """Avoid HA's current-instance context leaking from other unit tests."""
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("platform", ["sensor", "switch", "number", "calendar"])
def test_platform_imports_against_real_ha(platform):
    """Detect removed incidental re-exports that root-only tests cannot see."""
    run_smoke(
        "import importlib; "
        f"module = importlib.import_module('custom_components.foxess_em.{platform}'); "
        "assert callable(module.async_setup_entry)"
    )


def test_restore_data_format_and_base_classes_are_preserved():
    """Restore imports change location, not persisted data or entity identity."""
    run_smoke(
        "from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity; "
        "from custom_components.foxess_em.common.sensor import Sensor, SensorExtraData; "
        "from custom_components.foxess_em.common.switch import Switch; "
        "attributes = {'synthetic': [1, 2, 3]}; "
        "restored = SensorExtraData.from_dict(attributes); "
        "assert isinstance(restored, ExtraStoredData); "
        "assert restored.as_dict() == attributes; "
        "assert issubclass(Sensor, RestoreEntity); "
        "assert issubclass(Switch, RestoreEntity)"
    )
