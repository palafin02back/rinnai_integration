"""GD77r read-only profile acceptance through the device state pipeline."""

import pytest

from tests.test_device_data_pipeline import model_modules


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        (("2805", "1E", "31"), (40.5, 30, "On")),
        (("3200", "3C", "30"), (50.0, 60, "Off")),
        (("20", "F0", "30"), (32.0, 240, "Off")),
        (("FF00", "FF", "32"), (None, None, None)),
        (("2x00", "003C", False), (None, None, None)),
        ((None, None, None), (None, None, None)),
    ],
)
def test_gd77r_read_only_reports(model_modules, report, expected):
    device = model_modules.RinnaiDevice("synthetic_gd77r")
    device.update_from_api_data({"deviceType": "02720029"})
    assert device.config.name.endswith("GD77r")
    assert not device.config.supported_requests
    assert not device.config.schedule_channels
    assert set(device.config.entities) == {"sensor"}
    assert all(not cfg["restore_state"] for cfg in device.config.entities["sensor"])

    fields = ("hotWaterTempSetting", "temporaryCycleInsulationTime", "temporaryCycleInsulationSetting")
    device.update_state(dict(zip(fields, ("2805", "1E", "31"))))
    device.update_state({"pressurizationMode": "31"})
    assert tuple(device.state.raw_data[field] for field in fields) == (40.5, 30, "On")
    device.update_state(dict(zip(fields, report)))
    assert tuple(device.state.raw_data[field] for field in fields) == expected
