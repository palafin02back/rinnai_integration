"""Commercial dispenser read-only fields and normalization to raw measurements."""
from pathlib import Path

import pytest

from tests.test_client_energy import client_env
from tests.test_device_data_pipeline import model_modules

FIELDS = ("filterPP", "filterCF", "filterRO", "filterCB", "hotWaterTempOperate", "heatTemp", "csTds")
GOOD = ("46", "2A", "19", "64", "01A9", "4B", "0096")
GOOD_VALUES = (70, 42, 25, 100, 42, 75, 150)


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        (GOOD, GOOD_VALUES),
        (("00", "64", "0A", "0b", "00FF", "50", "0"), (0, 100, 10, 11, 25, 80, 0)),
        (("65", "FF", "bad!", False, "FFFF", "FF", "80000000"), (None,) * 7),
        (("", "x", " 0", -1, "x", "x", "00g"), (None,) * 7),
        ((None,) * 7, (None,) * 7),
    ],
)
def test_wdispenser_report(model_modules, report, expected):
    device = model_modules.RinnaiDevice("synthetic_wdispenser")
    device.update_from_api_data({"deviceType": "0F070005"})
    assert device.config.name == "Rinnai Water Dispenser"
    assert set(device.config.entities) == {"sensor"}
    assert not device.config.supported_requests
    assert not device.config.schedule_channels
    assert all(not cfg["restore_state"] for cfg in device.config.entities["sensor"])
    assert all(field not in device.state.raw_data for field in FIELDS)

    device.update_state(dict(zip(FIELDS, GOOD)))
    device.update_state({"saltAlarm": "01", "operationMode": "03"})
    assert tuple(device.state.raw_data[field] for field in FIELDS) == GOOD_VALUES
    device.update_state(dict(zip(FIELDS, report)))
    assert tuple(device.state.raw_data[field] for field in FIELDS) == expected


def test_wdispenser_aliases_preserve_explicit_fields(client_env):
    client_module = client_env.client_module
    devices = Path(__file__).resolve().parents[1] / "custom_components" / "rinnai" / "devices"
    client_module.config_manager.load_configs(str(devices))
    profile = client_module.config_manager.get_config("0F070005")
    report = {
        "forthFilterRemainingLife": "46",
        "secondFilterRemainingLife": "2A",
        "thirdFilterRemainingLife": "19",
        "firstFilterRemainingLife": "64",
        "hotWaterTempSetting": "50",
        "heatTemp": "4B",
        "saltAlarm": "00",
    }
    parsed = client_module.RinnaiClient._canonical_state(report, profile)
    assert tuple(parsed[field] for field in ("filterPP", "filterCF", "filterRO", "filterCB", "heatTemp")) == (
        "46", "2A", "19", "64", "4B"
    )
    assert "filterCB" not in client_module.RinnaiClient._canonical_state({"saltAlarm": "01"}, profile)
