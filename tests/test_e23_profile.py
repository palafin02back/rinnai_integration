"""E23 electric water heater read-only reports through the state pipeline."""

import pytest

from tests.test_device_data_pipeline import model_modules

FIELDS = ("hotWaterTempSetting", "hotWaterOutletWaterTemp", "power", "hotWaterWarmStatus")
FIRST_REPORT = dict(zip(FIELDS, ("283750", "23", "01", "01")))


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        (("283750", "23", "01", "01"), (40, 35, "On", "On")),
        (("3c3750", "1f", "01", "00"), (60, 31, "On", "Off")),
        (("373750", "2A", "00", "00"), (55, 42, "Off", "Off")),
        (("FF3750", "FF", "FF", "02"), (None, None, None, None)),
        (("2800", "2300", "1", 0), (None, None, None, None)),
        (("28xx50", "2x", False, "bad"), (None, None, None, None)),
        ((None, None, None, None), (None, None, None, None)),
    ],
)
def test_e23_electric_reports(model_modules, report, expected):
    device = model_modules.RinnaiDevice("synthetic_e23")
    device.update_from_api_data({"deviceType": "0272001F"})
    assert device.config.name.endswith("E23")
    assert set(device.config.entities) == {"sensor"}
    assert not device.config.supported_requests
    assert not device.config.schedule_channels
    assert all(not cfg["restore_state"] for cfg in device.config.entities["sensor"])
    assert all(field not in device.state.raw_data for field in FIELDS)

    device.update_state(FIRST_REPORT)
    device.update_state({"operationMode": "05", "singleDualTank": "01"})
    assert tuple(device.state.raw_data[field] for field in FIELDS) == (40, 35, "On", "On")
    device.update_state(dict(zip(FIELDS, report)))
    assert tuple(device.state.raw_data[field] for field in FIELDS) == expected
