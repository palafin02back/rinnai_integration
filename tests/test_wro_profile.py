"""WRO purifier read-only field order and invalid states."""

import pytest

from tests.test_device_data_pipeline import model_modules

FIELDS = ("thirdFilterRemainingLife", "firstFilterRemainingLife", "secondFilterRemainingLife", "jsTemp", "operationMode")


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        (("46", "2a", "19", "1a", "00"), (70, 42, 25, 26, "Standby")),
        (("64", "00", "000A", "00", "02"), (100, 0, 10, 0, "Filter warning")),
        (("55", "55", "55", "19", "03"), (85, 85, 85, 25, "Flushing")),
        (("20", "0", "20", "20", "04"), (32, 0, 32, 32, "Filter expired")),
        (("01", "01", "01", "1f", "05"), (1, 1, 1, 31, "Flushing")),
        (("65", "FF", "bad!", "FF", "FF"), (None, None, None, None, None)),
        (("", True, " 25", "??", "01"), (None, None, None, None, None)),
        ((None, None, None, None, None), (None, None, None, None, None)),
    ],
)
def test_wro_report(model_modules, report, expected):
    device = model_modules.RinnaiDevice("synthetic_wro")
    device.update_from_api_data({"deviceType": "0F07RWTS"})
    assert device.config.name.endswith("WRO")
    assert set(device.config.entities) == {"sensor"}
    assert not device.config.supported_requests
    assert not device.config.schedule_channels
    assert all(not cfg["restore_state"] for cfg in device.config.entities["sensor"])
    assert all(field not in device.state.raw_data for field in FIELDS)
    assert device.config.state_mapping["cb_filter_life"] == FIELDS[0]
    assert device.config.state_mapping["cf_filter_life"] == FIELDS[1]
    assert device.config.state_mapping["ro_filter_life"] == FIELDS[2]

    device.update_state(dict(zip(FIELDS, ("46", "2A", "19", "1A", "00"))))
    device.update_state({"saltAlarm": "01", "filterCB": "00", "csTds": "99"})
    assert tuple(device.state.raw_data[field] for field in FIELDS) == (70, 42, 25, 26, "Standby")
    device.update_state(dict(zip(FIELDS, report)))
    assert tuple(device.state.raw_data[field] for field in FIELDS) == expected
