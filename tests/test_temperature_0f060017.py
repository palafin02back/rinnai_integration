"""Temperature validity and recovery through the configured device pipeline."""
import pytest

from tests.test_device_data_pipeline import model_modules


@pytest.mark.parametrize(("model", "field", "reports"), [
    ("0F060017", "heatTempSetting", [('0000', None), ('0100', 1), ('6400', 100), ('6500', None), ('C800', None), ('FF00', None), ('2A00', 42)]),
    ("0F060017", "hotWaterTempSetting", [('0000', None), ('0100', 1), ('6400', 100), ('6500', None), ('C800', None), ('FF00', None), ('2A00', 42)]),
    ("0F060028", "heatTempSetting", [('00', None), ('01', 1), ('64', 100), ('65', None), ('C8', None), ('FF', None), ('2A', 42)]),
    ("0F060028", "hotWaterTempSetting", [('00', None), ('01', 1), ('64', 100), ('65', None), ('C8', None), ('FF', None), ('2A', 42)]),
    ("0F090009", "hotWaterTempSetting", [('00', None), ('01', 1), ('64', 100), ('65', None), ('C8', None), ('FF', None), ('2A', 42)]),
])
def test_temperature_bounds_and_recovery(model_modules, model, field, reports):
    device = model_modules.RinnaiDevice("temperature-test")
    device.update_from_api_data({"deviceType": model})
    for wire, expected in reports:
        device.update_state({field: wire})
        assert device.state.raw_data[field] == expected
