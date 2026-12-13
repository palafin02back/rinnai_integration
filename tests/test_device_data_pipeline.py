"""Regression tests for device JSON data through the model pipeline."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
RINNAI_ROOT = ROOT / "custom_components" / "rinnai"
DEVICES_DIR = RINNAI_ROOT / "devices"

ALL_DEVICE_TYPES = sorted(path.stem for path in DEVICES_DIR.glob("*.json"))

DIRECT_FIELD_VALUES: dict[str, Any] = {
    "bathWaterInjectionSetting": "1",
    "burningState": "30",
    "childLock": "00",
    "cycleModeSetting": "02",
    "cycleReservationSetting1": "1",
    "errorCode": "00",
    "faucetNotCloseSign": "00",
    "faultCode": "00",
    "heatingReservationMode": "1",
    "hotWaterReservationMode": "1",
    "hotWaterUseableSign": "01",
    "hpUnitConnect": "1",
    "hpUnitOperationMode": "1",
    "hpUnitPower": "1",
    "onlineStatus": "1",
    "operMode": "1",
    "operationMode": "3",
    "power": "1",
    "powerStatus": "1",
    "rapidHeating": "1",
    "roomTemperatureDisplay": "16",
    "runningState": "1",
    "summerWinter": "1",
    "thermalStatus": "1",
    "temporaryCycleInsulationSetting": "01",
    "workMode": "1",
    "workStatus": "1",
}

SYNTHETIC_FIELD_VALUES: dict[str, Any] = {
    "monthlyGasConsumption": 12.3,
    "todayGasConsumption": 1.2,
    "yearlyGasConsumption": 45.6,
    "yesterdayGasConsumption": 0.8,
}


def _load_module(name: str, path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def model_modules(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Load the model/data modules without importing Home Assistant platforms."""
    for name in list(sys.modules):
        if name == "custom_components" or name.startswith("custom_components.rinnai"):
            monkeypatch.delitem(sys.modules, name, raising=False)

    custom_components = ModuleType("custom_components")
    custom_components.__path__ = [str(ROOT / "custom_components")]
    rinnai_pkg = ModuleType("custom_components.rinnai")
    rinnai_pkg.__path__ = [str(RINNAI_ROOT)]
    core_pkg = ModuleType("custom_components.rinnai.core")
    core_pkg.__path__ = [str(RINNAI_ROOT / "core")]
    models_pkg = ModuleType("custom_components.rinnai.models")
    models_pkg.__path__ = [str(RINNAI_ROOT / "models")]

    monkeypatch.setitem(sys.modules, "custom_components", custom_components)
    monkeypatch.setitem(sys.modules, "custom_components.rinnai", rinnai_pkg)
    monkeypatch.setitem(sys.modules, "custom_components.rinnai.core", core_pkg)
    monkeypatch.setitem(sys.modules, "custom_components.rinnai.models", models_pkg)

    processor = _load_module(
        "custom_components.rinnai.core.processor",
        RINNAI_ROOT / "core" / "processor.py",
        monkeypatch,
    )
    _load_module(
        "custom_components.rinnai.core.state_manager",
        RINNAI_ROOT / "core" / "state_manager.py",
        monkeypatch,
    )
    _load_module(
        "custom_components.rinnai.models.config",
        RINNAI_ROOT / "models" / "config.py",
        monkeypatch,
    )
    config_manager_mod = _load_module(
        "custom_components.rinnai.core.config_manager",
        RINNAI_ROOT / "core" / "config_manager.py",
        monkeypatch,
    )
    device = _load_module(
        "custom_components.rinnai.models.device",
        RINNAI_ROOT / "models" / "device.py",
        monkeypatch,
    )
    config_manager_mod.config_manager.load_configs(str(DEVICES_DIR))

    return SimpleNamespace(
        config_manager=config_manager_mod.config_manager,
        process_data=processor.process_data,
        RinnaiDevice=device.RinnaiDevice,
    )


def _load_json(device_type: str) -> dict[str, Any]:
    with open(DEVICES_DIR / f"{device_type}.json", encoding="utf-8") as file:
        return json.load(file)


def _processor_names(processors: list[Any]) -> list[str]:
    names: list[str] = []
    for item in processors:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict):
            names.append(str(item.get("func", "")))
    return names


def _sample_for_processor(processors: list[Any]) -> Any:
    names = _processor_names(processors)
    if {"hex4_to_int", "hex4_whole_temperature"}.intersection(names):
        return "2A00"
    if {"hex_to_int", "hex_byte_temperature"}.intersection(names):
        return "2A"
    if any(name in names for name in ("divide", "multiply", "to_type")):
        return "2"
    return "1"


def _sample_schedule_hex(config: dict[str, Any]) -> str:
    schedule = config.get("schedule_config", {})
    total_length = int(schedule.get("total_length", 34))
    data = bytearray(total_length // 2)

    status_index = schedule.get("status_byte_index")
    if status_index is not None and status_index < len(data):
        data[int(status_index)] = 1

    mode_index = schedule.get("mode_byte_index")
    mode_count = int(schedule.get("mode_count", 0))
    if mode_count > 1 and mode_index is not None and mode_index < len(data):
        data[int(mode_index)] = 1

    start = int(schedule.get("data_start_byte_index", 2))
    bytes_per_mode = int(schedule.get("bytes_per_mode", 3))
    for offset in range(start, min(start + bytes_per_mode, len(data))):
        data[offset] = 0xFF

    return data.hex().upper()


def _sample_for_raw_key(raw_key: str, config: dict[str, Any]) -> Any:
    if raw_key == "byteStr":
        return _sample_schedule_hex(config)
    if raw_key in SYNTHETIC_FIELD_VALUES:
        return SYNTHETIC_FIELD_VALUES[raw_key]
    return DIRECT_FIELD_VALUES.get(raw_key, "1")


def _sample_payload(config: dict[str, Any]) -> dict[str, Any]:
    payload = {
        field: _sample_for_processor(processors)
        for field, processors in config.get("processors", {}).items()
    }
    for raw_key in config.get("features", {}).get("energy_data_keys", []):
        processors = config.get("processors", {}).get(raw_key)
        payload.setdefault(
            raw_key,
            _sample_for_processor(processors) if processors else "2A",
        )
    for raw_key in config.get("state_mapping", {}).values():
        payload.setdefault(raw_key, _sample_for_raw_key(raw_key, config))
    return payload


@pytest.mark.parametrize("device_type", ALL_DEVICE_TYPES)
def test_device_json_payload_flows_through_model_pipeline(
    model_modules: SimpleNamespace,
    device_type: str,
) -> None:
    """Every device JSON should process generated raw data through model entrypoints."""
    config_json = _load_json(device_type)
    payload = _sample_payload(config_json)
    expected = model_modules.process_data(payload, config_json.get("processors", {}))

    device = model_modules.RinnaiDevice(device_id=f"{device_type}-test")
    device.update_from_api_data(
        {
            "deviceType": device_type,
            "name": f"{device_type} test",
            "online": "1",
            "authCode": "FFFF",
        }
    )
    assert device.config is model_modules.config_manager.get_config(device_type)

    device.update_state(payload)

    for key, value in expected.items():
        assert device.state.raw_data[key] == value, (
            f"{device_type}: processed field {key!r} changed while flowing "
            "through RinnaiDevice.update_state"
        )

    for state_attr, raw_key in config_json.get("state_mapping", {}).items():
        assert raw_key in device.state.raw_data, (
            f"{device_type}: state_mapping[{state_attr!r}] references "
            f"{raw_key!r}, but the model pipeline did not expose it"
        )


@pytest.mark.parametrize(
    ("wire", "expected"),
    [
        ("00", "Off"), ("80", "Normal"), ("00c0", "Boost"),
        ("A0", "Micro Bubble"), ("90", "Massage"), ("88", "Bath"),
        ("C8", "Boost Bath"), ("D0", "Boost Massage"), ("A8", "Micro Bubble Bath"),
        ("E8", "Micro Bubble Bath"), ("FF", None), ("87", None),
        ("GG", None), ("", None), (128, None), (None, None),
    ],
)
def test_e73_mode_report(model_modules, wire, expected):
    device = model_modules.RinnaiDevice("e73")
    device.update_from_api_data({"deviceType": "02720e73"})
    assert device.config is not None
    assert device.config.supported_requests == []
    assert not device.config.schedule_channels
    assert set(device.config.entities) == {"sensor"}
    device.update_state({"operationMode": wire})
    assert device.state.raw_data["operationMode"] == expected


@pytest.mark.parametrize(
    ("wire_temp", "wire_volume", "temp", "volume"),
    [
        ("28", "0096", 40, 150), ("0028", "03de", 40, 990),
        ("3C", "001e", 60, 30), ("23", "01F4", 35, 500),
        ("2800", "9600", None, None), ("24", "001f", None, None),
        ("31", "03DF", None, None), ("00", "0000", None, None),
        ("FF", "FFFF", None, None), ("+28", " 0096", None, None),
    ],
)
def test_e73_reports_full_hex_settings(model_modules, wire_temp, wire_volume, temp, volume):
    device = model_modules.RinnaiDevice("e73")
    device.update_from_api_data({"deviceType": "02720E73"})
    device.update_state({"hotWaterTempSetting": "28", "bathWaterInjectionSetting": "0096"})
    device.update_state({"operationMode": "88"})
    assert device.state.raw_data["hotWaterTempSetting"] == 40
    assert device.state.raw_data["bathWaterInjectionSetting"] == 150

    device.update_state({"hotWaterTempSetting": wire_temp, "bathWaterInjectionSetting": wire_volume})
    assert device.state.raw_data["hotWaterTempSetting"] == temp
    assert device.state.raw_data["bathWaterInjectionSetting"] == volume
    assert device.state.raw_data["operationMode"] == "Bath"


def test_g58_issue4_temperature_report(model_modules):
    device = model_modules.RinnaiDevice("g58")
    device.update_from_api_data({"deviceType": "0F060016"})
    device.update_state({"hotWaterTempSetting": "3700", "heatTempSetting": "3C00"})
    assert device.state.raw_data["hotWaterTempSetting"] == 55
    assert device.state.raw_data["heatTempSetting"] == 60


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (("3200", "3c", "30"), (50.0, 60, "Off")),
        (("2805", "1E", "31"), (40.5, 30, "On")),
        (("20", "F0", "31"), (32.0, 240, "On")),
        (("3C01", "01", "00"), (None, None, None)),
        (("280A", "003C", None), (None, None, None)),
        (("FF00", "FF", "32"), (None, None, None)),
        (("2X05", "zz", 31), (None, None, None)),
        ((None, None, ""), (None, None, None)),
    ],
)
def test_gc67r_setpoint_cycle_status_and_duration(model_modules, value, expected):
    fields = ("hotWaterTempSetting", "temporaryCycleInsulationTime", "temporaryCycleInsulationSetting")
    device = model_modules.RinnaiDevice("gc67r")
    device.update_from_api_data({"deviceType": "02720025"})
    assert device.config is not None
    assert device.config.supported_requests == []
    assert not device.config.schedule_channels
    assert set(device.config.entities) == {"sensor"}
    assert all(e["restore_state"] is False for e in device.config.entities["sensor"])

    device.update_state(dict(zip(fields, ("2805", "1E", "31"))))
    device.update_state(dict(zip(fields, value)))
    assert tuple(device.state.raw_data[key] for key in fields) == expected

@pytest.mark.parametrize("model", ["02720E66", "02720E76"])
@pytest.mark.parametrize("raw", ["28", "2800", 40])
def test_relative_water_heater_temperature_reports(model_modules, model, raw):
    device = model_modules.RinnaiDevice("heater")
    device.update_from_api_data({"deviceType": model})
    device.update_state({"hotWaterTempSetting": raw})
    assert device.state.raw_data["hotWaterTempSetting"] == 40


@pytest.mark.parametrize("model", ["0272000D", "02720010", "0272001C", "02720022"])
def test_absolute_water_heater_fractional_report(model_modules, model):
    device = model_modules.RinnaiDevice("heater")
    device.update_from_api_data({"deviceType": model})
    device.update_state({"hotWaterTempSetting": "2805"})
    assert device.state.raw_data["hotWaterTempSetting"] == 40.5


@pytest.mark.parametrize("raw, expected", [
    ("00F5", 24.5), ("FFF6", -1.0), ("0000", 0.0), ("broken", None),
])
def test_heat_pump_return_temperature_report(model_modules, raw, expected):
    device = model_modules.RinnaiDevice("pump")
    device.update_from_api_data({"deviceType": "0F090011A"})
    device.update_state({"returnWaterTemp": raw})
    assert device.state.raw_data["returnWaterTemp"] == expected


@pytest.mark.parametrize("alias, parent", [
    ("0F060014", "0F060002"), ("0F06000F", "0F060001"), ("0F06001B", "0F06000C"),
    ("0F090015", "0F090004"), ("0F060023", "0F060016"), ("0F060021", "0F060016"),
    ("0272000a", "02720E66"), ("02720013", "0272000D"), ("02720012", "0272000D"),
    ("02720027", "0272000D"), ("0272001A", "0272000D"), ("0272001D", "02720010"),
    ("02720024", "0272001C"), ("0F060008", "0F060001"),
])
def test_alias_preserves_wire_identity(model_modules, alias, parent):
    device = model_modules.RinnaiDevice(device_id="variant")
    device.update_from_api_data({"deviceType": alias})
    assert device.device_type == alias
    assert device.config is not None
    assert device.config.processors == model_modules.config_manager.get_config(parent).processors
    assert device.config.entities is not model_modules.config_manager.get_config(parent).entities


@pytest.mark.parametrize("model", [
    "0272000D", "02720010", "0272001C", "02720022", "02720013",
    "02720012", "02720027", "0272001A", "0272001D", "02720024",
])
def test_v2_water_heater_uses_app_envelope(model_modules, model):
    config = model_modules.config_manager.get_config(model)
    assert config.features["mqtt_command_format"] == "device_view_model"


def test_alias_options_do_not_leak_between_profiles(model_modules):
    manager = model_modules.config_manager
    def options(model):
        return next(item for item in manager.get_config(model).entities["select"]
                    if item["key"] == "operation_mode")["options_map"]
    assert any("按摩" in label for label in options("02720E66"))
    assert all("按摩" not in label for label in options("0272000a"))
    assert all(item["key"] != "massage_mode" for item in manager.get_config("02720024").entities["switch"])


def test_q55a_loads_q85_controls_with_own_schedule_types(model_modules):
    device = model_modules.RinnaiDevice(device_id="q55a")
    device.update_from_api_data({"deviceType": "0F060008"})
    config = device.config
    parent = model_modules.config_manager.get_config("0F060001")
    assert config.name == "Q55A"
    assert config.entities == parent.entities
    assert config.features["heat_type"] == "Q55_HEAT_OVEN"
    for channel, suffix in (("heating", "HEAT_OVEN"), ("hot_water", "HOT_WATER")):
        for field in ("get_type", "save_type"):
            assert config.schedule_channels[channel][field] == f"Q55_{suffix}"
            assert parent.schedule_channels[channel][field] == f"Q85_{suffix}"

def test_g68_is_an_independent_read_only_profile(model_modules):
    device = model_modules.RinnaiDevice("g68")
    device.update_from_api_data({"deviceType": "0F060017"})
    assert device.config.name == "Rinnai Boiler G68"
    assert set(device.config.entities) == {"sensor"}
    assert {ent["key"] for ent in device.config.entities["sensor"]} == {
        "heating_temp", "hot_water_temp"
    }
    assert device.config.supported_requests == []
    assert device.config.schedule_channels == {}
    assert device.state.raw_data.get("heatTempSetting") is None
    assert device.state.raw_data.get("hotWaterTempSetting") is None


@pytest.mark.parametrize(
    ("raw", "expected"), [
        ("2a05", 42), ("3C00", 60), ("3c", None),
        ("3CXX", None), ("3C0000", None), (None, None), (60, None),
    ]
)
def test_g68_decodes_setpoint_reports(model_modules, raw, expected):
    device = model_modules.RinnaiDevice("g68")
    device.update_from_api_data({"deviceType": "0F060017", "hotWaterTempSetting": "2800"})
    device.update_state({"heatTempSetting": raw})
    assert device.state.raw_data["heatTempSetting"] == expected
    assert device.state.raw_data["hotWaterTempSetting"] == 40

def test_c35_is_an_independent_read_only_profile(model_modules):
    device = model_modules.RinnaiDevice("c35")
    device.update_from_api_data({"deviceType": "0F060028"})
    assert device.config.name == "Rinnai Boiler C35"
    assert set(device.config.entities) == {"sensor"}
    assert {ent["key"] for ent in device.config.entities["sensor"]} == {
        "heating_temp", "hot_water_temp", "burning_state", "water_flow_state"
    }
    assert device.config.supported_requests == []
    assert device.config.schedule_channels == {}
    assert device.state.raw_data.get("waterFlowState") is None


@pytest.mark.parametrize(
    ("raw_temp", "raw_status", "temp", "burning", "flow"),
    [
        ("2d", "aa", 45, "燃烧", "有水流"),
        ("28", "55", 40, "未燃烧", "无水流"),
        ("2D00", "00", None, None, None),
        ("zz", "???", None, None, None),
        (None, None, None, None, None),
    ],
)
def test_c35_decodes_its_own_report_format(
    model_modules, raw_temp, raw_status, temp, burning, flow
):
    device = model_modules.RinnaiDevice("c35")
    device.update_from_api_data({"deviceType": "0F060028"})
    device.update_state({
        "heatTempSetting": raw_temp, "hotWaterTempSetting": raw_temp,
        "burningState": raw_status, "waterFlowState": raw_status,
    })
    raw = device.state.raw_data
    assert raw["heatTempSetting"] == raw["hotWaterTempSetting"] == temp
    assert raw["burningState"] == burning
    assert raw["waterFlowState"] == flow

@pytest.mark.parametrize(
    ("raw", "expected"), [
        ("2D", 45), ("3c", 60), ("FF", None), ("ff", None),
        ("2D00", None), (None, None), ("z9", None),
    ],
)
def test_ot629_only_exposes_known_water_setpoint(model_modules, raw, expected):
    device = model_modules.RinnaiDevice("ot629")
    device.update_from_api_data({"deviceType": "0F090009"})
    assert device.config.name == "Rinnai OT-629 Remote Controller"
    assert set(device.config.entities) == {"sensor"}
    assert [ent["key"] for ent in device.config.entities["sensor"]] == ["hot_water_temp"]
    assert device.config.supported_requests == []
    assert device.state.raw_data.get("hotWaterTempSetting") is None

    device.update_state({"hotWaterTempSetting": "2A"})
    assert device.state.raw_data["hotWaterTempSetting"] == 42
    device.update_state({"hotWaterTempSetting": raw})
    assert device.state.raw_data["hotWaterTempSetting"] == expected


@pytest.mark.parametrize(("wire", "expected"), [
    ("0", "Setup"), ("1", "Waiting for Tap"), ("2", "Filling"),
    ("3", "Awaiting Confirmation"), ("4", "Preparing Intermittent Fill"),
    ("5", "Intermittent Filling"), ("6", None), ("02", None), (" 2", None),
    ("FF", None), ("", None), (2, None), (False, None), (None, None),
])
def test_e73_bath_stage_is_a_direct_live_report(model_modules, wire, expected):
    device = model_modules.RinnaiDevice("e73")
    device.update_from_api_data({"deviceType": "02720E73"})
    assert "waterInjectionStatus" in device.config.features["live_state_fields"]
    device.update_state({"waterInjectionStatus": "1"})
    device.update_state({"operationMode": "88", "bathWaterInjectionSetting": "0096"})
    assert device.state.raw_data["waterInjectionStatus"] == "Waiting for Tap"
    device.update_state({"waterInjectionStatus": wire})
    assert device.state.raw_data["waterInjectionStatus"] == expected
