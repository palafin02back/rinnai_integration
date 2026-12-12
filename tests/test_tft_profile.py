"""TFT parent measurements are independent from embedded child reports."""
import pytest

from tests.test_device_data_pipeline import model_modules

FIELDS = (
    "hotWaterOutletWaterTemp", "returnWaterTemp", "fanState",
    "circulationPumpStateGroup1_1", "circulationPumpStateGroup1_2",
    "circulationPumpStateGroup2_1", "circulationPumpStateGroup2_2",
)


@pytest.mark.parametrize("category", ["00", "01", ""])
def test_tft_common_parent_state(model_modules, category):
    device = model_modules.RinnaiDevice("synthetic_tft")
    device.update_from_api_data({"deviceType": "0F0B0007"})
    assert device.config.name.endswith("TFT Controller")
    assert set(device.config.entities) == {"sensor"}
    assert not device.config.supported_requests
    assert not device.config.schedule_channels
    assert all(not field["restore_state"] for field in device.config.entities["sensor"])
    assert "hotWaterOutletWaterFlow" not in device.config.state_mapping.values()
    assert all(key not in device.state.raw_data for key in FIELDS)

    device.update_state({"systemCategory": category, **dict(zip(FIELDS, ("019a", "-000A", "01", "00", "01", "00", "01")))})
    expected = (41.0, -1.0, "On", "Off", "On", "Off", "On")
    assert tuple(device.state.raw_data[k] for k in FIELDS) == expected
    device.update_state({
        "subSystemInfo": '[{"heaterList":[{"hotWaterOutletWaterTemp":"02BC","fanState":"00"}]}]',
        "hotWaterOutletWaterFlow": "01",
    })
    assert tuple(device.state.raw_data[k] for k in FIELDS) == expected

    device.update_state(dict(zip(FIELDS, ("FFFF", "", "FF", True, "01 ", None, "02"))))
    assert tuple(device.state.raw_data[k] for k in FIELDS) == (None,) * len(FIELDS)
    device.update_state({"hotWaterOutletWaterTemp": "0000", "returnWaterTemp": "044C"})
    assert device.state.raw_data["hotWaterOutletWaterTemp"] == 0.0
    assert device.state.raw_data["returnWaterTemp"] == 110.0
