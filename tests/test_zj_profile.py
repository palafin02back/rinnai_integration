"""ZJ cooker exposes separate read-only reported burner flags."""

import pytest

from tests.test_device_data_pipeline import model_modules


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("1", "00", ("On", "Off")),
        ("0", "01", ("Off", "On")),
        ("01", "1", ("On", "On")),
        ("02", "FF", (None, None)),
        ("AA", True, (None, None)),
        ("", None, (None, None)),
    ],
)
def test_zj_independent_burners(model_modules, left, right, expected):
    device = model_modules.RinnaiDevice("synthetic_zj")
    device.update_from_api_data({"deviceType": "0F050020"})
    assert device.config.name == "Rinnai Cooker ZJ"
    assert set(device.config.entities) == {"sensor"}
    assert not device.config.supported_requests
    assert not device.config.schedule_channels
    assert all(not cfg["restore_state"] for cfg in device.config.entities["sensor"])

    state = device.state.raw_data
    assert "lBurningState" not in state and "rBurningState" not in state
    device.update_state({"lBurningState": "1", "rBurningState": "0"})
    device.update_state({"rOperationMode": "02", "burningState": "00"})
    assert (state["lBurningState"], state["rBurningState"]) == ("On", "Off")
    device.update_state({"lBurningState": left})
    assert (state["lBurningState"], state["rBurningState"]) == (expected[0], "Off")
    device.update_state({"rBurningState": right})
    assert (state["lBurningState"], state["rBurningState"]) == expected
