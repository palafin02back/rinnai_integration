"""Temperature validity and recovery through the configured device pipeline."""
import pytest

from tests.test_device_data_pipeline import model_modules


@pytest.mark.parametrize(("model", "field", "reports"), [
    ("0272001F", "hotWaterTempSetting", [('003750', None), ('013750', 1), ('643750', 100), ('653750', None), ('C83750', None), ('FF3750', None), ('2A3750', 42)]),
    ("0272001F", "hotWaterOutletWaterTemp", [('00', 0), ('01', 1), ('64', 100), ('65', None), ('C8', None), ('FF', None), ('2A', 42)]),
])
def test_temperature_bounds_and_recovery(model_modules, model, field, reports):
    device = model_modules.RinnaiDevice("temperature-test")
    device.update_from_api_data({"deviceType": model})
    for wire, expected in reports:
        device.update_state({field: wire})
        assert device.state.raw_data[field] == expected
