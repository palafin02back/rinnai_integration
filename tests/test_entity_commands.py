"""Tests for config-driven entity command behavior."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
RINNAI_ROOT = ROOT / "custom_components" / "rinnai"


def _install_homeassistant_stubs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Install enough Home Assistant modules to import entity classes."""
    modules: dict[str, ModuleType] = {}
    for name in (
        "homeassistant",
        "homeassistant.components",
        "homeassistant.components.water_heater",
        "homeassistant.components.number",
        "homeassistant.components.select",
        "homeassistant.components.switch",
        "homeassistant.components.text",
        "homeassistant.components.sensor",
        "homeassistant.config_entries",
        "homeassistant.const",
        "homeassistant.core",
        "homeassistant.exceptions",
        "homeassistant.helpers",
        "homeassistant.helpers.entity",
        "homeassistant.helpers.entity_platform",
        "homeassistant.helpers.entity_registry",
        "homeassistant.helpers.restore_state",
        "homeassistant.helpers.update_coordinator",
    ):
        modules[name] = ModuleType(name)
        monkeypatch.setitem(sys.modules, name, modules[name])

    class CoordinatorEntity:
        def __init__(self, coordinator: Any) -> None:
            self.coordinator = coordinator

        @property
        def available(self) -> bool:
            return True

        def async_write_ha_state(self) -> None:
            self._write_count = getattr(self, "_write_count", 0) + 1
            self._written_operations = getattr(self, "_written_operations", [])
            self._written_operations.append(
                getattr(self, "_attr_current_operation", None)
            )

    class Entity:
        pass

    class WaterHeaterEntity:
        @property
        def min_temp(self) -> int:
            return self._attr_min_temp

        @property
        def max_temp(self) -> int:
            return self._attr_max_temp

        def async_write_ha_state(self) -> None:
            self._write_count = getattr(self, "_write_count", 0) + 1
            self._written_operations = getattr(self, "_written_operations", [])
            self._written_operations.append(
                getattr(self, "_attr_current_operation", None)
            )

    class SelectEntity:
        @property
        def options(self) -> list[str]:
            return self._attr_options

        def async_write_ha_state(self) -> None:
            self._write_count = getattr(self, "_write_count", 0) + 1

    class NumberEntity:
        def async_write_ha_state(self) -> None:
            self._write_count = getattr(self, "_write_count", 0) + 1

    class NumberDeviceClass:
        TEMPERATURE = "temperature"

    class NumberMode:
        BOX = "box"

    class SensorEntity:
        @property
        def device_class(self):
            return self.entity_description.device_class

        @property
        def native_value(self):
            return self._attr_native_value

        def async_write_ha_state(self) -> None:
            self._write_count = getattr(self, "_write_count", 0) + 1

    class SwitchEntity:
        def async_write_ha_state(self) -> None:
            self._write_count = getattr(self, "_write_count", 0) + 1

    class TextEntity:
        def async_write_ha_state(self) -> None:
            self._write_count = getattr(self, "_write_count", 0) + 1

    class SensorEntityDescription:
        def __init__(self, **kwargs: Any) -> None:
            self.__dict__.update(kwargs)

    class SensorDeviceClass:
        DURATION = "duration"
        GAS = "gas"
        TEMPERATURE = "temperature"

    class SensorStateClass:
        TOTAL_INCREASING = "total_increasing"

    class RestoreEntity:
        async def async_added_to_hass(self) -> None:
            return None

    class WaterHeaterEntityFeature:
        TARGET_TEMPERATURE = 1

    modules["homeassistant.helpers.update_coordinator"].CoordinatorEntity = CoordinatorEntity
    modules["homeassistant.helpers.entity"].Entity = Entity
    modules["homeassistant.components.water_heater"].WaterHeaterEntity = WaterHeaterEntity
    modules["homeassistant.components.water_heater"].WaterHeaterEntityFeature = WaterHeaterEntityFeature
    modules["homeassistant.components.number"].NumberEntity = NumberEntity
    modules["homeassistant.components.number"].NumberDeviceClass = NumberDeviceClass
    modules["homeassistant.components.number"].NumberMode = NumberMode
    modules["homeassistant.components.select"].SelectEntity = SelectEntity
    modules["homeassistant.components.switch"].SwitchEntity = SwitchEntity
    modules["homeassistant.components.text"].TextEntity = TextEntity
    modules["homeassistant.components.sensor"].SensorEntity = SensorEntity
    modules["homeassistant.components.sensor"].SensorEntityDescription = SensorEntityDescription
    modules["homeassistant.components.sensor"].SensorDeviceClass = SensorDeviceClass
    modules["homeassistant.components.sensor"].SensorStateClass = SensorStateClass
    modules["homeassistant.config_entries"].ConfigEntry = object
    modules["homeassistant.const"].ATTR_TEMPERATURE = "temperature"
    modules["homeassistant.const"].EntityCategory = str
    modules["homeassistant.const"].UnitOfTemperature = SimpleNamespace(CELSIUS="C")
    modules["homeassistant.const"].UnitOfTime = SimpleNamespace(HOURS="h")
    modules["homeassistant.exceptions"].HomeAssistantError = RuntimeError

    class ServiceValidationError(RuntimeError):
        def __init__(self, *, translation_domain, translation_key, translation_placeholders):
            super().__init__(translation_key)
            self.translation_domain = translation_domain
            self.translation_key = translation_key
            self.translation_placeholders = translation_placeholders

    modules["homeassistant.exceptions"].ServiceValidationError = ServiceValidationError
    modules["homeassistant.core"].HomeAssistant = object
    modules["homeassistant.core"].callback = lambda func: func
    modules["homeassistant.helpers.entity_platform"].AddEntitiesCallback = object
    modules["homeassistant.helpers.restore_state"].RestoreEntity = RestoreEntity
    modules["homeassistant.helpers.entity_registry"].async_get = lambda hass: None
    modules["homeassistant.helpers"].entity_registry = modules[
        "homeassistant.helpers.entity_registry"
    ]


def _load_module(name: str, path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def entity_modules(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    _install_homeassistant_stubs(monkeypatch)

    for name in list(sys.modules):
        if name == "custom_components" or name.startswith("custom_components.rinnai"):
            monkeypatch.delitem(sys.modules, name, raising=False)

    custom_components = ModuleType("custom_components")
    custom_components.__path__ = [str(ROOT / "custom_components")]
    rinnai_pkg = ModuleType("custom_components.rinnai")
    rinnai_pkg.__path__ = [str(RINNAI_ROOT)]
    core_pkg = ModuleType("custom_components.rinnai.core")
    core_pkg.__path__ = [str(RINNAI_ROOT / "core")]

    monkeypatch.setitem(sys.modules, "custom_components", custom_components)
    monkeypatch.setitem(sys.modules, "custom_components.rinnai", rinnai_pkg)
    monkeypatch.setitem(sys.modules, "custom_components.rinnai.core", core_pkg)

    coordinator_mod = ModuleType("custom_components.rinnai.coordinator")
    coordinator_mod.RinnaiCoordinator = object
    monkeypatch.setitem(sys.modules, "custom_components.rinnai.coordinator", coordinator_mod)

    _load_module("custom_components.rinnai.const", RINNAI_ROOT / "const.py", monkeypatch)
    _load_module(
        "custom_components.rinnai.core.entity_utils",
        RINNAI_ROOT / "core" / "entity_utils.py",
        monkeypatch,
    )
    _load_module("custom_components.rinnai.core.util", RINNAI_ROOT / "core" / "util.py", monkeypatch)
    _load_module(
        "custom_components.rinnai.core.schedule_manager",
        RINNAI_ROOT / "core" / "schedule_manager.py",
        monkeypatch,
    )
    _load_module("custom_components.rinnai.entity", RINNAI_ROOT / "entity.py", monkeypatch)
    water_heater = _load_module(
        "custom_components.rinnai.water_heater",
        RINNAI_ROOT / "water_heater.py",
        monkeypatch,
    )
    number = _load_module(
        "custom_components.rinnai.number",
        RINNAI_ROOT / "number.py",
        monkeypatch,
    )
    select = _load_module(
        "custom_components.rinnai.select",
        RINNAI_ROOT / "select.py",
        monkeypatch,
    )
    switch = _load_module(
        "custom_components.rinnai.switch",
        RINNAI_ROOT / "switch.py",
        monkeypatch,
    )
    text = _load_module(
        "custom_components.rinnai.text",
        RINNAI_ROOT / "text.py",
        monkeypatch,
    )
    sensor = _load_module(
        "custom_components.rinnai.sensor",
        RINNAI_ROOT / "sensor.py",
        monkeypatch,
    )

    return SimpleNamespace(
        water_heater=water_heater,
        number=number,
        select=select,
        switch=switch,
        text=text,
        sensor=sensor,
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            {"operationMode": "422C34", "burningStateCH": "30", "burningStateDHW": "30"},
            ("Standby", "Standby", "Standby"),
        ),
        (
            {"operationMode": "432c34", "burningStateCH": "31", "burningStateDHW": "30"},
            ("Heating", "Burning", "Standby"),
        ),
        (
            {"operationMode": "432C34", "burningStateCH": "30", "burningStateDHW": "31"},
            ("Heating", "Standby", "Burning"),
        ),
        (
            {"operationMode": "44ABCD", "burningStateCH": "32", "burningStateDHW": "33"},
            (None, None, None),
        ),
        (
            {"operationMode": "42zzzz", "burningStateCH": "", "burningStateDHW": "0031"},
            (None, None, None),
        ),
        (
            {"operationMode": " 422C34", "burningStateCH": 31, "burningStateDHW": None},
            (None, None, None),
        ),
        ({"operationMode": "42"}, (None, None, None)),
        ({"burningStateDHW": "31"}, (None, None, "Burning")),
        ({}, (None, None, None)),
    ],
)
async def test_reb_read_only_states_ignore_saved_snapshot(entity_modules, raw, expected):
    from custom_components.rinnai.core.config_manager import ConfigManager
    from custom_components.rinnai.core.processor import process_data

    manager = ConfigManager()
    manager.load_configs(str(RINNAI_ROOT / "devices"))
    profile = manager.get_config("0f060b0b")
    assert profile is not None
    assert profile.supported_requests == []
    assert not profile.schedule_channels
    assert set(profile.entities) == {"sensor"}

    coordinator = StubCoordinator(process_data(raw, profile.processors), profile.state_mapping)
    sensors = [
        entity_modules.sensor.RinnaiGenericSensor(coordinator, "dev1", cfg)
        for cfg in profile.entities["sensor"]
    ]
    for sensor in sensors:
        sensor.async_get_last_state = AsyncMock(return_value=SimpleNamespace(state="Burning"))
        await sensor.async_added_to_hass()
        sensor.async_get_last_state.assert_not_awaited()
    assert tuple(sensor._attr_native_value for sensor in sensors) == expected

    # A new malformed report must become unknown, not resurrect the saved state.
    malformed = {"operationMode": "4", "burningStateCH": "3", "burningStateDHW": "3"}
    coordinator.state.raw_data.update(process_data(malformed, profile.processors))
    for sensor in sensors:
        sensor._handle_coordinator_update()
        assert sensor._attr_native_value is None
    assert coordinator.commands == []


class StubCoordinator:
    def __init__(
        self,
        raw_data: dict[str, Any],
        state_mapping: dict[str, str],
        temperature_steps: list[int] | None = None,
        stale_refreshes: int = 0,
        schedule_config: dict[str, Any] | None = None,
        schedule_channels: dict[str, Any] | None = None,
    ) -> None:
        self.commands: list[dict[str, Any]] = []
        self.optimistic_states: list[dict[str, Any] | None] = []
        self.refresh_count = 0
        self.temperature_steps = temperature_steps
        self.stale_refreshes = stale_refreshes
        self.client = SimpleNamespace(save_schedule_hour=AsyncMock(return_value=True))
        self.async_refresh_schedule = AsyncMock()
        self.state = SimpleNamespace(raw_data=raw_data)
        self.device = SimpleNamespace(
            online=True,
            schedule_lock=asyncio.Lock(),
            device_name="Test Device",
            device_type="02720E32",
            config=SimpleNamespace(
                state_mapping=state_mapping,
                schedule_config=schedule_config or {},
                schedule_channels=schedule_channels or {},
                features={},
                entities={},
            ),
        )

    def get_device(self, device_id: str) -> Any:
        return self.device

    def get_device_state(self, device_id: str) -> Any:
        return self.state

    async def async_send_command(self, device_id: str, command: Any) -> bool:
        self.commands.append(getattr(command, "payload", command))
        self.optimistic_states.append(getattr(command, "optimistic_state", None))
        return True

    async def async_request_refresh(self) -> None:
        self.refresh_count += 1
        if self.stale_refreshes > 0:
            self.stale_refreshes -= 1
            return
        command = self.commands[-1] if self.commands else {}
        if command.get("hotWaterTempOperate") == "01":
            self._step_temperature(1)
        elif command.get("hotWaterTempOperate") == "00":
            self._step_temperature(-1)

    async def async_refresh_device_state(self, device_id: str) -> bool:
        await self.async_request_refresh()
        return True

    def _step_temperature(self, direction: int) -> None:
        current = self.state.raw_data["hotWaterTempSetting"]
        if self.temperature_steps and current in self.temperature_steps:
            idx = self.temperature_steps.index(current) + direction
            if 0 <= idx < len(self.temperature_steps):
                self.state.raw_data["hotWaterTempSetting"] = self.temperature_steps[idx]
                return
        self.state.raw_data["hotWaterTempSetting"] += direction


def _e32_config() -> dict[str, Any]:
    with open(RINNAI_ROOT / "devices" / "02720E32.json", encoding="utf-8") as file:
        return json.load(file)


def _e51_config() -> dict[str, Any]:
    with open(RINNAI_ROOT / "devices" / "0272000D.json", encoding="utf-8") as file:
        return json.load(file)


def _e32_water_heater_config() -> dict[str, Any]:
    config = json.loads(json.dumps(_e32_config()["entities"]["water_heater"][0]))
    config["relative_temperature_control"]["step_delay_seconds"] = 0
    return config


def _e51_water_heater_config() -> dict[str, Any]:
    return json.loads(json.dumps(_e51_config()["entities"]["water_heater"][0]))


async def test_e73_sensor_does_not_restore_previous_values(entity_modules):
    from custom_components.rinnai.core.config_manager import ConfigManager
    from custom_components.rinnai.core.processor import process_data

    manager = ConfigManager()
    manager.load_configs(str(RINNAI_ROOT / "devices"))
    profile = manager.get_config("02720E73")
    wire = {
        "operationMode": "88",
        "hotWaterTempSetting": "28",
        "bathWaterInjectionSetting": "0096",
        "waterInjectionStatus": "2",
    }
    coordinator = StubCoordinator({}, profile.state_mapping)
    sensors = [
        entity_modules.sensor.RinnaiGenericSensor(coordinator, "e73", cfg)
        for cfg in profile.entities["sensor"]
    ]
    for sensor in sensors:
        sensor.async_get_last_state = AsyncMock(return_value=SimpleNamespace(state="123"))
        await sensor.async_added_to_hass()
        sensor.async_get_last_state.assert_not_awaited()
        assert sensor._attr_native_value is None

    coordinator.state.raw_data.update(process_data(wire, profile.processors))
    for sensor in sensors:
        sensor._handle_coordinator_update()
    assert [sensor._attr_native_value for sensor in sensors] == ["Bath", 40, 150, "Filling"]

    coordinator.state.raw_data.update(process_data(dict.fromkeys(wire, "FFFF"), profile.processors))
    for sensor in sensors:
        sensor._handle_coordinator_update()
        assert sensor._attr_native_value is None
    assert not coordinator.commands

@pytest.mark.asyncio
async def test_relative_temperature_increases_one_step(entity_modules: SimpleNamespace) -> None:
    config = _e32_water_heater_config()
    coordinator = StubCoordinator(
        {"hotWaterTempSetting": 40, "operationMode": "E0"},
        {"hot_water_temp": "hotWaterTempSetting", "operation_mode": "operationMode"},
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(coordinator, "dev1", config)

    await entity.async_set_temperature(temperature=41)

    assert coordinator.commands == [{"hotWaterTempOperate": "01"}]
    assert coordinator.refresh_count == 1
    assert coordinator.state.raw_data["hotWaterTempSetting"] == 41


@pytest.mark.asyncio
async def test_relative_temperature_decreases_one_step(entity_modules: SimpleNamespace) -> None:
    config = _e32_water_heater_config()
    coordinator = StubCoordinator(
        {"hotWaterTempSetting": 41, "operationMode": "E0"},
        {"hot_water_temp": "hotWaterTempSetting", "operation_mode": "operationMode"},
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(coordinator, "dev1", config)

    await entity.async_set_temperature(temperature=40)

    assert coordinator.commands == [{"hotWaterTempOperate": "00"}]
    assert coordinator.refresh_count == 1
    assert coordinator.state.raw_data["hotWaterTempSetting"] == 40


@pytest.mark.asyncio
async def test_relative_temperature_reaches_requested_target(
    entity_modules: SimpleNamespace,
) -> None:
    config = _e32_water_heater_config()
    coordinator = StubCoordinator(
        {"hotWaterTempSetting": 40, "operationMode": "E0"},
        {"hot_water_temp": "hotWaterTempSetting", "operation_mode": "operationMode"},
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(coordinator, "dev1", config)

    await entity.async_set_temperature(temperature=43)

    assert coordinator.commands == [
        {"hotWaterTempOperate": "01"},
        {"hotWaterTempOperate": "01"},
        {"hotWaterTempOperate": "01"},
    ]
    assert coordinator.refresh_count == 3
    assert coordinator.state.raw_data["hotWaterTempSetting"] == 43


@pytest.mark.asyncio
async def test_relative_temperature_displays_changing_operation(
    entity_modules: SimpleNamespace,
) -> None:
    config = _e32_water_heater_config()
    coordinator = StubCoordinator(
        {"hotWaterTempSetting": 40, "operationMode": "E0"},
        {"hot_water_temp": "hotWaterTempSetting", "operation_mode": "operationMode"},
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(coordinator, "dev1", config)

    await entity.async_set_temperature(temperature=41)

    assert "正在更改至41℃" in entity._written_operations
    assert entity._attr_current_operation == "热水"
    assert entity._written_operations[-1] == "热水"


@pytest.mark.asyncio
async def test_relative_temperature_uses_allowed_temperature_steps(
    entity_modules: SimpleNamespace,
) -> None:
    config = _e32_water_heater_config()
    allowed = config["relative_temperature_control"]["allowed_temps_by_mode"]["E0"]
    coordinator = StubCoordinator(
        {"hotWaterTempSetting": 48, "operationMode": "E0"},
        {"hot_water_temp": "hotWaterTempSetting", "operation_mode": "operationMode"},
        temperature_steps=allowed,
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(coordinator, "dev1", config)

    await entity.async_set_temperature(temperature=55)

    assert coordinator.commands == [
        {"hotWaterTempOperate": "01"},
        {"hotWaterTempOperate": "01"},
    ]
    assert coordinator.refresh_count == 2
    assert coordinator.state.raw_data["hotWaterTempSetting"] == 55


@pytest.mark.asyncio
async def test_relative_temperature_retries_stale_refresh(
    entity_modules: SimpleNamespace,
) -> None:
    config = _e32_water_heater_config()
    config["relative_temperature_control"]["refresh_retries"] = 2
    coordinator = StubCoordinator(
        {"hotWaterTempSetting": 40, "operationMode": "E0"},
        {"hot_water_temp": "hotWaterTempSetting", "operation_mode": "operationMode"},
        stale_refreshes=1,
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(coordinator, "dev1", config)

    await entity.async_set_temperature(temperature=41)

    assert coordinator.commands == [{"hotWaterTempOperate": "01"}]
    assert coordinator.refresh_count == 2
    assert coordinator.state.raw_data["hotWaterTempSetting"] == 41


@pytest.mark.asyncio
async def test_relative_temperature_equal_sends_no_command(entity_modules: SimpleNamespace) -> None:
    config = _e32_water_heater_config()
    coordinator = StubCoordinator(
        {"hotWaterTempSetting": 40, "operationMode": "E0"},
        {"hot_water_temp": "hotWaterTempSetting", "operation_mode": "operationMode"},
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(coordinator, "dev1", config)

    await entity.async_set_temperature(temperature=40)

    assert coordinator.commands == []
    assert coordinator.refresh_count == 0


@pytest.mark.asyncio
async def test_relative_temperature_rejects_disallowed_mode_value(
    entity_modules: SimpleNamespace,
) -> None:
    config = _e32_water_heater_config()
    config["relative_temperature_control"]["adjust_unsupported_temperature"] = False
    coordinator = StubCoordinator(
        {"hotWaterTempSetting": 40, "operationMode": "C1"},
        {"hot_water_temp": "hotWaterTempSetting", "operation_mode": "operationMode"},
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(coordinator, "dev1", config)

    await entity.async_set_temperature(temperature=45)

    assert coordinator.commands == []
    assert coordinator.refresh_count == 0


@pytest.mark.asyncio
async def test_relative_temperature_adjusts_disallowed_value_to_nearest(
    entity_modules: SimpleNamespace,
) -> None:
    config = _e32_water_heater_config()
    coordinator = StubCoordinator(
        {"hotWaterTempSetting": 40, "operationMode": "C1"},
        {"hot_water_temp": "hotWaterTempSetting", "operation_mode": "operationMode"},
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(coordinator, "dev1", config)

    await entity.async_set_temperature(temperature=45)

    assert coordinator.commands == [
        {"hotWaterTempOperate": "01"},
        {"hotWaterTempOperate": "01"},
    ]
    assert coordinator.refresh_count == 2
    assert coordinator.state.raw_data["hotWaterTempSetting"] == 42
    assert entity._attr_extra_state_attributes == {
        "温度提示": "不支持45℃，已切换至最近支持的42℃",
    }
    assert "正在更改至42℃" in entity._written_operations
    assert entity._written_operations[-1] == "热水"


@pytest.mark.asyncio
async def test_direct_temperature_path_unchanged_for_hex4(
    entity_modules: SimpleNamespace,
) -> None:
    config = {
        "name": "Water Heater",
        "key": "main",
        "min_temp": 35,
        "max_temp": 65,
        "step": 1,
        "command_topic": "hotWaterTempSetting",
        "temp_format": "hex4",
        "state_attribute": "hot_water_temp",
        "operation_mode": "Hot Water",
    }
    coordinator = StubCoordinator(
        {"hotWaterTempSetting": 40},
        {"hot_water_temp": "hotWaterTempSetting"},
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(coordinator, "dev1", config)

    await entity.async_set_temperature(temperature=41)

    assert coordinator.commands == [{"hotWaterTempSetting": "2900"}]
    assert coordinator.refresh_count == 0


@pytest.mark.asyncio
async def test_e51_water_heater_uses_dynamic_temperature_bounds(
    entity_modules: SimpleNamespace,
) -> None:
    config = _e51_water_heater_config()
    coordinator = StubCoordinator(
        {
            "hotWaterTempSetting": 40,
            "tempSettinglower": 37,
            "tempSettingUpper": 55,
        },
        {
            "hot_water_temp": "hotWaterTempSetting",
            "temp_setting_lower": "tempSettinglower",
            "temp_setting_upper": "tempSettingUpper",
        },
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(
        coordinator,
        "dev1",
        config,
    )

    assert entity.min_temp == 37
    assert entity.max_temp == 55

    coordinator.state.raw_data["tempSettinglower"] = 38
    coordinator.state.raw_data["tempSettingUpper"] = 45
    entity._update_attributes()

    assert entity.min_temp == 38
    assert entity.max_temp == 45

    for value in (46, 37):
        with pytest.raises(entity_modules.water_heater.ServiceValidationError) as error:
            await entity.async_set_temperature(temperature=value)
        assert error.value.translation_key == "unsupported_temperature"
        assert error.value.translation_placeholders["minimum"] == "38"
        assert error.value.translation_placeholders["maximum"] == "45"
    assert coordinator.commands == []

    await entity.async_set_temperature(temperature=45)
    assert coordinator.commands == [{"hotWaterTempSetting": "2D00"}]


@pytest.mark.asyncio
async def test_g58_water_heater_preserves_heating_temperature_in_combined_command(
    entity_modules: SimpleNamespace,
) -> None:
    config = {
        "name": "Hot Water",
        "key": "main",
        "min_temp": 35,
        "max_temp": 60,
        "step": 1,
        "command_topic": "tempSetting",
        "temp_format": "hex4",
        "combined_temperature_position": "hot_water",
        "companion_state_attribute": "heating_temp",
        "state_attribute": "hot_water_temp",
    }
    coordinator = StubCoordinator(
        {"hotWaterTempSetting": 42, "heatTempSetting": 55},
        {
            "hot_water_temp": "hotWaterTempSetting",
            "heating_temp": "heatTempSetting",
        },
    )
    coordinator.device.temperature_lock = asyncio.Lock()
    coordinator.device.raw_data = {}
    coordinator.device.state_manager = SimpleNamespace(get_display_state=lambda: {
        "hotWaterTempSetting": "2A07", "heatTempSetting": "3705"
    })
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(
        coordinator, "dev1", config
    )

    await entity.async_set_temperature(temperature=45)

    assert coordinator.commands == [{"tempSetting": "2D003705"}]


@pytest.mark.asyncio
async def test_g58_heating_number_preserves_hot_water_temperature_in_combined_command(
    entity_modules: SimpleNamespace,
) -> None:
    config = {
        "name": "Heating Temperature",
        "key": "heating_temp_setpoint",
        "command_key": "tempSetting",
        "state_attribute": "heating_temp",
        "companion_state_attribute": "hot_water_temp",
        "combined_temperature_position": "heating",
        "min": 40,
        "max": 80,
        "step": 1,
        "temp_format": "hex4",
    }
    coordinator = StubCoordinator(
        {"hotWaterTempSetting": 42, "heatTempSetting": 55},
        {
            "hot_water_temp": "hotWaterTempSetting",
            "heating_temp": "heatTempSetting",
        },
    )
    coordinator.device.temperature_lock = asyncio.Lock()
    coordinator.device.raw_data = {}
    coordinator.device.state_manager = SimpleNamespace(get_display_state=lambda: {
        "hotWaterTempSetting": "2A07", "heatTempSetting": "3705"
    })
    entity = entity_modules.number.RinnaiNumberEntity(coordinator, "dev1", config)

    await entity.async_set_native_value(60)

    assert coordinator.commands == [{"tempSetting": "2A073C00"}]


@pytest.mark.asyncio
async def test_option_commands_can_send_different_command_keys(
    entity_modules: SimpleNamespace,
) -> None:
    config = {
        "name": "Operation Mode",
        "key": "operation_mode",
        "command_key": "operationMode",
        "options_map": {
            "Regular": "E0",
            "Kitchen": "C1",
            "Shower": "90",
        },
        "option_commands": {
            "Regular": {"regularMode": "01"},
            "Kitchen": {"kitchenMode": "01"},
            "Shower": {"showerMode": "01"},
        },
        "state_attribute": "operation_mode",
    }
    coordinator = StubCoordinator(
        {"operationMode": "E0"},
        {"operation_mode": "operationMode"},
    )
    entity = entity_modules.select.RinnaiCommandSelect(coordinator, "dev1", config)

    await entity.async_select_option("Kitchen")

    assert coordinator.commands == [{"kitchenMode": "01"}]


@pytest.mark.asyncio
async def test_options_map_default_behavior_unchanged(entity_modules: SimpleNamespace) -> None:
    config = {
        "name": "Operation Mode",
        "key": "operation_mode",
        "command_key": "operationMode",
        "options_map": {
            "Normal": "00",
            "Eco": "01",
        },
        "state_attribute": "operation_mode",
    }
    coordinator = StubCoordinator(
        {"operationMode": "01"},
        {"operation_mode": "operationMode"},
    )
    entity = entity_modules.select.RinnaiCommandSelect(coordinator, "dev1", config)

    assert entity._attr_current_option == "Eco"

    await entity.async_select_option("Normal")

    assert coordinator.commands == [{"operationMode": "00"}]


@pytest.mark.asyncio
async def test_e32_cycle_mode_uses_raw_string_values(
    entity_modules: SimpleNamespace,
) -> None:
    config = next(
        item
        for item in _e32_config()["entities"]["select"]
        if item["key"] == "cycle_mode"
    )
    coordinator = StubCoordinator(
        {"cycleModeSetting": "1"},
        {"cycle_mode": "cycleModeSetting"},
    )
    entity = entity_modules.select.RinnaiCommandSelect(coordinator, "dev1", config)

    assert entity._attr_current_option == "节能"

    await entity.async_select_option("舒适")

    assert coordinator.commands == [{"cycleModeSetting": "02"}]


@pytest.mark.parametrize(
    ("raw_value", "expected_option"),
    [
        ("0", "普通模式"),
        ("00", "普通模式"),
        ("1", "厨房模式"),
        ("01", "厨房模式"),
        ("2", "淋浴模式"),
        ("02", "淋浴模式"),
    ],
)
def test_e51_operation_mode_maps_observed_values(
    entity_modules: SimpleNamespace,
    raw_value: str,
    expected_option: str,
) -> None:
    config = next(
        item
        for item in _e51_config()["entities"]["select"]
        if item["key"] == "operation_mode"
    )
    coordinator = StubCoordinator(
        {"operationMode": raw_value},
        {"operation_mode": "operationMode"},
    )
    entity = entity_modules.select.RinnaiCommandSelect(coordinator, "dev1", config)

    assert entity._attr_current_option == expected_option


@pytest.mark.asyncio
async def test_e51_operation_mode_sends_mobile_app_wire_values(
    entity_modules: SimpleNamespace,
) -> None:
    config = next(
        item
        for item in _e51_config()["entities"]["select"]
        if item["key"] == "operation_mode"
    )
    coordinator = StubCoordinator(
        {"operationMode": "0"},
        {"operation_mode": "operationMode"},
    )
    entity = entity_modules.select.RinnaiCommandSelect(coordinator, "dev1", config)

    await entity.async_select_option("厨房模式")

    assert coordinator.commands == [{"operationMode": "01"}]


@pytest.mark.parametrize(
    ("raw_value", "expected_option"),
    [
        ("5a", "一般节能"),
        ("5A", "一般节能"),
        ("50", "标准节能"),
        ("46", "强力节能"),
    ],
)
def test_e51_eco_heat_load_maps_observed_values(
    entity_modules: SimpleNamespace,
    raw_value: str,
    expected_option: str,
) -> None:
    config = next(
        item
        for item in _e51_config()["entities"]["select"]
        if item["key"] == "eco_heat_load"
    )
    coordinator = StubCoordinator(
        {"ecoHeatLoad": raw_value},
        {"eco_heat_load": "ecoHeatLoad"},
    )
    entity = entity_modules.select.RinnaiCommandSelect(coordinator, "dev1", config)

    assert entity._attr_current_option == expected_option


@pytest.mark.asyncio
async def test_e51_eco_heat_load_sends_selected_value(
    entity_modules: SimpleNamespace,
) -> None:
    config = next(
        item
        for item in _e51_config()["entities"]["select"]
        if item["key"] == "eco_heat_load"
    )
    coordinator = StubCoordinator(
        {"ecoHeatLoad": "50"},
        {"eco_heat_load": "ecoHeatLoad"},
    )
    entity = entity_modules.select.RinnaiCommandSelect(coordinator, "dev1", config)

    await entity.async_select_option("强力节能")

    assert coordinator.commands == [{"ecoHeatLoad": "46"}]


@pytest.mark.parametrize(
    ("raw_value", "expected_option"),
    [
        ("E0", "普通"),
        ("A0", "普通"),
        ("80", "普通"),
        ("C1", "厨房"),
        ("81", "厨房"),
        ("C0", "厨房"),
        ("90", "淋浴"),
        ("D0", "淋浴"),
    ],
)
def test_e32_operation_mode_maps_observed_values(
    entity_modules: SimpleNamespace,
    raw_value: str,
    expected_option: str,
) -> None:
    config = next(
        item
        for item in _e32_config()["entities"]["select"]
        if item["key"] == "operation_mode"
    )
    coordinator = StubCoordinator(
        {"operationMode": raw_value},
        {"operation_mode": "operationMode"},
    )
    entity = entity_modules.select.RinnaiCommandSelect(coordinator, "dev1", config)

    assert entity._attr_current_option == expected_option


def test_e32_operation_mode_does_not_display_off_option(
    entity_modules: SimpleNamespace,
) -> None:
    config = next(
        item
        for item in _e32_config()["entities"]["select"]
        if item["key"] == "operation_mode"
    )
    coordinator = StubCoordinator(
        {"operationMode": "20"},
        {"operation_mode": "operationMode"},
    )
    entity = entity_modules.select.RinnaiCommandSelect(coordinator, "dev1", config)

    assert entity._attr_options == ["普通", "厨房", "淋浴"]
    assert entity._attr_current_option is None


def test_schedule_text_exposes_notes(entity_modules: SimpleNamespace) -> None:
    config = _e32_config()["entities"]["text"][0]
    coordinator = StubCoordinator(
        {"byteStr": "0100C0FF7F000000000000000000000000"},
        {"byte_str": "byteStr"},
    )
    entity = entity_modules.text.RinnaiGenericText(coordinator, "dev1", config)

    assert entity._attr_extra_state_attributes["说明"].startswith("按 24 小时位图")
    assert entity._attr_extra_state_attributes["格式"] == "HH:MM-HH:MM，例如 06:00-23:00。"


@pytest.mark.asyncio
async def test_softener_regeneration_time_text_encodes_command(
    entity_modules: SimpleNamespace,
) -> None:
    config = {
        "key": "regen_start_time",
        "name": "Regeneration Start Time",
        "command_type": "time_hex_pair",
        "command_key": "regenStartTime",
        "state_attribute": "regen_start_time",
    }
    coordinator = StubCoordinator(
        {"regenStartTime": "02,1E"},
        {"regen_start_time": "regenStartTime"},
    )
    entity = entity_modules.text.RinnaiGenericText(coordinator, "dev1", config)

    assert entity._attr_native_value == "02:30"

    await entity.async_set_value("23:59")

    assert coordinator.commands == [{"regenStartTime": "17,3B"}]
    assert entity._attr_native_value == "23:59"


@pytest.mark.asyncio
async def test_schedule_entity_uses_its_configured_channel(
    entity_modules: SimpleNamespace,
) -> None:
    config = {
        "key": "hot_water_schedule",
        "name": "热水预约",
        "command_type": "schedule_data",
        "schedule_channel": "hot_water",
        "state_attribute": "hot_water_schedule",
        "mode_index": 1,
    }
    schedule_config = {
        "total_length": 10,
        "status_byte_index": 0,
        "mode_byte_index": 1,
        "data_start_byte_index": 2,
        "bytes_per_mode": 3,
        "mode_count": 1,
    }
    coordinator = StubCoordinator(
        {"hotWaterReservationMode": "0101FFFFFF"},
        {"hot_water_schedule": "hotWaterReservationMode"},
        schedule_channels={
            "hot_water": {"schedule_config": schedule_config}
        },
    )
    entity = entity_modules.text.RinnaiGenericText(coordinator, "dev1", config)

    assert entity.schedule_manager is not None
    assert entity.schedule_manager.mode_count == 1
    await entity.async_set_value("00:00-01:00")

    coordinator.client.save_schedule_hour.assert_awaited_once()
    assert coordinator.client.save_schedule_hour.await_args.kwargs == {
        "schedule_channel": "hot_water"
    }
    coordinator.async_refresh_schedule.assert_awaited_once_with(
        "dev1", schedule_channel="hot_water"
    )


def test_reservation_sensor_uses_localized_labels_and_notes(
    entity_modules: SimpleNamespace,
) -> None:
    config = next(
        item for item in _e32_config()["entities"]["sensor"] if item["key"] == "hot_water_reservation"
    )
    coordinator = StubCoordinator(
        {"byteStr": "0100C0FF7F000000000000000000000000"},
        {"byte_str": "byteStr"},
    )
    entity = entity_modules.sensor.RinnaiHeatingReservationSensor(
        coordinator,
        "dev1",
        config,
    )

    assert entity._attr_native_value == "开启"
    assert entity._attr_extra_state_attributes["说明"].startswith("E32 循环预约")


@pytest.mark.parametrize(
    (
        "switch_key",
        "on_value",
        "off_value",
        "command_on",
        "command_off",
        "optimistic_on",
        "optimistic_off",
    ),
    [
        ("power", "31", "30", "01", "01", "31", "30"),
        ("eco_mode", "31", "30", "01", "01", "31", "30"),
        ("cycle_insulation", "31", "30", "31", "30", None, None),
        ("cycle_mode", "1", "0", "01", "00", None, None),
        ("pressurization_mode", "31", "30", "31", "30", None, None),
    ],
)
@pytest.mark.asyncio
async def test_e51_command_switches_match_observed_values(
    entity_modules: SimpleNamespace,
    switch_key: str,
    on_value: str,
    off_value: str,
    command_on: str,
    command_off: str,
    optimistic_on: str | None,
    optimistic_off: str | None,
) -> None:
    config = next(
        item for item in _e51_config()["entities"]["switch"] if item["key"] == switch_key
    )
    raw_key = config["command_key"]
    state_attribute = config["state_attribute"]
    coordinator = StubCoordinator(
        {raw_key: on_value},
        {state_attribute: raw_key},
    )
    entity = entity_modules.switch.RinnaiCommandSwitch(coordinator, "dev1", config)

    assert entity._attr_is_on is True

    coordinator.state.raw_data[raw_key] = off_value
    entity._update_attributes()
    assert entity._attr_is_on is False

    await entity.async_turn_on()
    await entity.async_turn_off()

    assert coordinator.commands == [
        {raw_key: command_on},
        {raw_key: command_off},
    ]
    assert coordinator.optimistic_states == [
        {raw_key: optimistic_on} if optimistic_on is not None else None,
        {raw_key: optimistic_off} if optimistic_off is not None else None,
    ]


@pytest.mark.asyncio
async def test_command_switch_supports_atomic_multi_field_payloads(
    entity_modules: SimpleNamespace,
) -> None:
    config = {
        "key": "heating_reservation",
        "name": "Heating Reservation",
        "command_key": "heatingReservationSetting",
        "command_on": "31",
        "command_off": "30",
        "command_on_rules": [
            {
                "state_attribute": "operation_mode",
                "not_in_values": ["0", "00", "2", "02"],
                "command": {"operationMode": "00"},
            },
            {
                "state_attribute": "rapid_heating",
                "in_values": ["1", "01"],
                "command": {"rapidHeatingSetting": "00"},
            },
        ],
        "state_attribute": "heating_reservation_setting",
        "on_value": "31",
    }
    coordinator = StubCoordinator(
        {
            "cycleReservationSetting": "30",
            "operationMode": "03",
            "rapidHeatingSetting": "01",
        },
        {
            "heating_reservation_setting": "cycleReservationSetting",
            "operation_mode": "operationMode",
            "rapid_heating": "rapidHeatingSetting",
        },
    )
    entity = entity_modules.switch.RinnaiCommandSwitch(coordinator, "dev1", config)

    assert entity._attr_is_on is False
    coordinator.state.raw_data["cycleReservationSetting"] = "31"
    entity._update_attributes()
    assert entity._attr_is_on is True

    await entity.async_turn_on()
    await entity.async_turn_off()

    assert coordinator.commands == [
        {
            "operationMode": "00",
            "rapidHeatingSetting": "00",
            "heatingReservationSetting": "31",
        },
        {"heatingReservationSetting": "30"},
    ]


@pytest.mark.asyncio
async def test_command_select_supports_conditional_option_payloads(
    entity_modules: SimpleNamespace,
) -> None:
    config = {
        "key": "rapid_heating",
        "name": "Rapid Heating",
        "command_key": "rapidHeatingSetting",
        "options_map": {"Off": "00", "Rapid": "01", "Eco rapid": "02"},
        "option_command_rules": {
            "Rapid": [
                {
                    "state_attribute": "operation_mode",
                    "not_in_values": ["0", "00", "2", "02"],
                    "command": {"operationMode": "00"},
                },
                {
                    "state_attribute": "heating_reservation",
                    "in_values": ["1", "01", "31"],
                    "command": {"heatingReservationSetting": "30"},
                },
            ]
        },
        "state_attribute": "rapid_heating",
    }
    coordinator = StubCoordinator(
        {
            "rapidHeatingSetting": "00",
            "operationMode": "03",
            "cycleReservationSetting": "31",
        },
        {
            "rapid_heating": "rapidHeatingSetting",
            "operation_mode": "operationMode",
            "heating_reservation": "cycleReservationSetting",
        },
    )
    entity = entity_modules.select.RinnaiCommandSelect(coordinator, "dev1", config)

    await entity.async_select_option("Rapid")

    assert coordinator.commands == [
        {
            "operationMode": "00",
            "heatingReservationSetting": "30",
            "rapidHeatingSetting": "01",
        }
    ]


@pytest.mark.parametrize(
    "raw_value",
    ["E0", "A0", "80", "C1", "81", "C0", "90", "D0"],
)
def test_e32_power_matches_all_observed_on_values(
    entity_modules: SimpleNamespace,
    raw_value: str,
) -> None:
    config = next(item for item in _e32_config()["entities"]["switch"] if item["key"] == "power")
    coordinator = StubCoordinator(
        {"operationMode": raw_value},
        {"operation_mode": "operationMode"},
    )
    entity = entity_modules.switch.RinnaiCommandSwitch(coordinator, "dev1", config)

    assert entity._attr_is_on is True



def test_e32_power_matches_off_value(entity_modules: SimpleNamespace) -> None:
    config = next(item for item in _e32_config()["entities"]["switch"] if item["key"] == "power")
    coordinator = StubCoordinator(
        {"operationMode": "20"},
        {"operation_mode": "operationMode"},
    )
    entity = entity_modules.switch.RinnaiCommandSwitch(coordinator, "dev1", config)

    assert entity._attr_is_on is False


def test_command_switch_default_on_value_behavior_unchanged(
    entity_modules: SimpleNamespace,
) -> None:
    config = {
        "name": "Cycle Insulation",
        "key": "cycle_insulation",
        "command_key": "temporaryCycleInsulationSetting",
        "command_on": "01",
        "command_off": "00",
        "state_attribute": "cycle_insulation",
        "on_value": 1,
    }
    coordinator = StubCoordinator(
        {"temporaryCycleInsulationSetting": 1},
        {"cycle_insulation": "temporaryCycleInsulationSetting"},
    )
    entity = entity_modules.switch.RinnaiCommandSwitch(coordinator, "dev1", config)

    assert entity._attr_is_on is True

    coordinator.state.raw_data["temporaryCycleInsulationSetting"] = 0
    entity._update_attributes()

    assert entity._attr_is_on is False


@pytest.mark.parametrize(
    ("raw_value", "expected_is_on"),
    [("1", True), ("01", True), ("0", False), ("00", False)],
)
def test_e32_cycle_insulation_matches_observed_string_values(
    entity_modules: SimpleNamespace,
    raw_value: str,
    expected_is_on: bool,
) -> None:
    config = next(
        item
        for item in _e32_config()["entities"]["switch"]
        if item["key"] == "cycle_insulation"
    )
    coordinator = StubCoordinator(
        {"temporaryCycleInsulationSetting": raw_value},
        {"cycle_insulation": "temporaryCycleInsulationSetting"},
    )
    entity = entity_modules.switch.RinnaiCommandSwitch(coordinator, "dev1", config)

    assert entity._attr_is_on is expected_is_on


@pytest.mark.parametrize("raw_mode", ["80", "C0", "D0"])
@pytest.mark.asyncio
async def test_e32_relative_temperature_accepts_observed_mode_aliases(
    entity_modules: SimpleNamespace,
    raw_mode: str,
) -> None:
    config = _e32_water_heater_config()
    coordinator = StubCoordinator(
        {"hotWaterTempSetting": 40, "operationMode": raw_mode},
        {"hot_water_temp": "hotWaterTempSetting", "operation_mode": "operationMode"},
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(coordinator, "dev1", config)

    await entity.async_set_temperature(temperature=41)

    assert coordinator.commands == [{"hotWaterTempOperate": "01"}]
    assert coordinator.state.raw_data["hotWaterTempSetting"] == 41


def test_command_switch_can_use_off_values_without_on_values(
    entity_modules: SimpleNamespace,
) -> None:
    config = {
        "name": "Power",
        "key": "power",
        "command_key": "power",
        "command_on": "01",
        "command_off": "00",
        "state_attribute": "operation_mode",
        "off_values": ["20"],
    }
    coordinator = StubCoordinator(
        {"operationMode": "E0"},
        {"operation_mode": "operationMode"},
    )
    entity = entity_modules.switch.RinnaiCommandSwitch(coordinator, "dev1", config)

    assert entity._attr_is_on is True

    coordinator.state.raw_data["operationMode"] = "20"
    entity._update_attributes()

    assert entity._attr_is_on is False


def test_sensor_fallback_uses_error_code_when_fault_code_is_empty(
    entity_modules: SimpleNamespace,
) -> None:
    config = next(
        item for item in _e32_config()["entities"]["sensor"] if item["key"] == "fault_code"
    )
    coordinator = StubCoordinator(
        {"faultCode": "00", "errorCode": "12"},
        {"fault_code": "faultCode", "error_code": "errorCode"},
    )
    entity = entity_modules.sensor.RinnaiGenericSensor(
        coordinator,
        "dev1",
        config,
    )

    entity._update_attributes()

    assert entity._attr_native_value == "12"


@pytest.fixture()
def c66l(entity_modules):
    config = json.loads((RINNAI_ROOT / "devices/0F060002.json").read_text())
    coordinator = StubCoordinator(
        dict(power="01", summerWinter="AA", ecoMode="55", outdoorMode="55", rapidHeating="55"),
        config["state_mapping"],
    )
    coordinator.device.config.entities = config["entities"]
    coordinator.device.config.schedule_channels = config["schedule_channels"]
    coordinator.data = {"devices": {"dev1": {}}}
    coordinator.client = SimpleNamespace(
        perform_request=AsyncMock(return_value=True), save_schedule_hour=AsyncMock(return_value=True)
    )
    return coordinator


async def c66l_switches(coordinator, entity_modules):
    switches = []
    hass = SimpleNamespace(data={"rinnai": {"entry": coordinator}})
    await entity_modules.switch.async_setup_entry(hass, SimpleNamespace(entry_id="entry"), switches.extend)
    return {switch._command_key: switch for switch in switches if hasattr(switch, "_command_key")}


@pytest.mark.parametrize(("target", "cleared", "prefs"), [
    ("outdoorMode", ["ecoMode", "rapidHeating"], {"outDoorModeC66L": "AA", "ecoModeC66L": "55"}),
    ("rapidHeating", ["outdoorMode"], {"outDoorModeC66L": "55"}),
    ("ecoMode", ["outdoorMode"], {"ecoModeC66L": "AA", "outDoorModeC66L": "55"}),
])
@pytest.mark.asyncio
async def test_c66l_mode_transitions(c66l, entity_modules, target, cleared, prefs):
    switches = await c66l_switches(c66l, entity_modules)
    modes = ("outdoorMode", "ecoMode", "rapidHeating")
    assert all(switches[key].available and switches[key]._attr_is_on is False for key in modes)
    for key in modes:
        if key != target:
            c66l.state.raw_data[key] = "AA"
            switches[key]._handle_coordinator_update()
            assert switches[key]._attr_is_on
    await switches[target].async_turn_on()
    assert list(c66l.commands[-1].items()) == [(key, "55") for key in cleared] + [(target, "AA")]
    c66l.client.perform_request.assert_awaited_once_with(
        "dev1", "update_flow_parameter", json_fields=prefs, success_only=True
    )
    await switches[target].async_turn_off()
    assert c66l.commands[-1] == {target: "55"}


@pytest.mark.parametrize(("power", "season"), [("00", "AA"), ("01", "55"), (None, "AA")])
@pytest.mark.asyncio
async def test_c66l_unavailable_modes_block_writes(c66l, entity_modules, power, season):
    c66l.state.raw_data.update(power=power, summerWinter=season)
    switches = await c66l_switches(c66l, entity_modules)
    for key in ("outdoorMode", "ecoMode", "rapidHeating"):
        assert not switches[key].available
        for action in (switches[key].async_turn_on, switches[key].async_turn_off):
            with pytest.raises(RuntimeError, match="winter mode"):
                await action()
    assert not c66l.commands
    c66l.client.perform_request.assert_not_awaited()


@pytest.mark.parametrize("target", ["outdoorMode", "ecoMode"])
@pytest.mark.asyncio
async def test_c66l_active_schedule(c66l, entity_modules, target):
    switches = await c66l_switches(c66l, entity_modules)
    c66l.state.raw_data["heatingReservationMode"] = "0102ABCD"
    c66l.client.save_schedule_hour.return_value = False
    with pytest.raises(RuntimeError, match="reservation"):
        await switches[target].async_turn_on()
    assert c66l.commands == []
    c66l.client.perform_request.assert_not_awaited()
    c66l.client.save_schedule_hour.return_value = True
    await switches[target].async_turn_on()
    c66l.client.save_schedule_hour.assert_awaited_with("dev1", "0002ABCD", schedule_channel="heating")
    assert c66l.commands == [{target: "AA"}]
    c66l.client.save_schedule_hour.reset_mock()
    await switches["rapidHeating"].async_turn_on()
    await switches[target].async_turn_off()
    c66l.client.save_schedule_hour.assert_not_awaited()


@pytest.mark.asyncio
async def test_c66l_concurrent_transitions_use_latest_state(c66l, entity_modules):
    switches = await c66l_switches(c66l, entity_modules)

    async def publish(device_id, command):
        await asyncio.sleep(0)
        c66l.state.raw_data.update(command)
        c66l.commands.append(command)
        return True

    c66l.async_send_command = publish
    await asyncio.gather(switches["ecoMode"].async_turn_on(), switches["outdoorMode"].async_turn_on())
    assert c66l.commands == [{"ecoMode": "AA"}, {"ecoMode": "55", "outdoorMode": "AA"}]


@pytest.mark.asyncio
@pytest.mark.parametrize(("circuit", "eco", "maximum"), [
    ("AA", "55", 60), ("AA", "AA", 50), ("55", "55", 85), ("55", "AA", 70),
    (None, "55", None), ("AA", None, None),
])
async def test_c66l_heating_setpoints(c66l, entity_modules, circuit, eco, maximum):
    c66l.state.raw_data.update(heatingOutWaterTempControl=circuit, ecoMode=eco)
    entity = entity_modules.number.RinnaiNumberEntity(
        c66l, "dev1", c66l.device.config.entities["number"][0]
    )
    assert entity.available == (maximum is not None)
    if maximum is not None:
        assert entity._attr_native_max_value == maximum
        await entity.async_set_native_value(maximum)
        assert c66l.commands.pop() == {"heatingTempSetting": f"{maximum:02X}"}
    with pytest.raises(ValueError):
        await entity.async_set_native_value(61 if maximum is not None else 40)
    assert c66l.commands == []


@pytest.mark.asyncio
async def test_c66l_hot_water_timer_edits_preserve_status_and_slots(c66l, entity_modules):
    preset = "DB446CDB006E4818C6"
    c66l.state.raw_data.update(hotWaterReservationMode="0004" + "00" * 9 + "123456ABCDEF")
    configs = c66l.device.config.entities
    select = entity_modules.select.RinnaiGenericSelect(c66l, "dev1", configs["select"][1])
    assert select.options == ["Mode 4", "Mode 5"]
    assert select._attr_current_option == "Mode 4"
    await select.async_select_option("Mode 5")
    c66l.client.save_schedule_hour.assert_awaited_once_with(
        "dev1", "0005" + preset + "123456ABCDEF", schedule_channel="hot_water"
    )
    text = entity_modules.text.RinnaiGenericText(c66l, "dev1", configs["text"][-1])
    await text.async_set_value("0-1")
    c66l.client.save_schedule_hour.assert_awaited_with(
        "dev1", "0004" + preset + "123456010000", schedule_channel="hot_water"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("channel", ["heating", "hot_water"])
async def test_c66l_reservation_switch_interlock(c66l, entity_modules, channel):
    raw = "0005" + "123456" * 5
    c66l.state.raw_data.update(
        heatingReservationMode=raw, hotWaterReservationMode=raw,
        ecoMode="AA", outdoorMode="AA", rapidHeating="AA",
    )
    switches = []
    hass = SimpleNamespace(data={"rinnai": {"entry": c66l}})
    await entity_modules.switch.async_setup_entry(hass, SimpleNamespace(entry_id="entry"), switches.extend)
    switch = next(s for s in switches if s.schedule_channel == channel)
    await switch.async_turn_on()
    c66l.client.save_schedule_hour.assert_awaited_once_with(
        "dev1", "01" + raw[2:], schedule_channel=channel
    )
    if channel == "heating":
        assert c66l.commands == [{"ecoMode": "55", "outdoorMode": "55"}]
        c66l.client.perform_request.assert_awaited_once()
    else:
        assert c66l.commands == []
        c66l.client.perform_request.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(("flame", "current", "target", "allowed"), [
    ("55", 40, 52, False), ("55", 40, 55, True), ("AA", 46, 47, True),
    ("AA", 46, 55, False), ("AA", 60, 55, True),
])
async def test_c66l_hot_water_setpoints(c66l, entity_modules, flame, current, target, allowed):
    c66l.state.raw_data.update(hotWaterTempSetting=current, burningState=flame)
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(
        c66l, "dev1", c66l.device.config.entities["water_heater"][0]
    )
    if allowed:
        await entity.async_set_temperature(temperature=target)
        assert c66l.commands == [{"hotWaterTempSetting": f"{target:02X}"}]
    else:
        with pytest.raises(ValueError):
            await entity.async_set_temperature(temperature=target)
        assert c66l.commands == []


@pytest.mark.asyncio
async def test_g58_combined_writes_preserve_latest_setpoint_and_device_bounds(entity_modules):
    from custom_components.rinnai.core.state_manager import RinnaiStateManager

    device_config = json.loads((RINNAI_ROOT / "devices/0F060016.json").read_text())
    report = {
        "heatTempSetting": "3705", "hotWaterTempSetting": "2A03",
        "heatingTempBound": "46002300", "hotWaterTempBound": "37002500",
    }
    coordinator = StubCoordinator(dict(report, heatTempSetting=55, hotWaterTempSetting=42),
                                  device_config["state_mapping"])
    device = coordinator.device
    device.raw_data = {}
    device.temperature_lock = asyncio.Lock()
    device.state_manager = RinnaiStateManager()
    device.state_manager.update_remote(report)
    async def publish(device_id, command):
        await asyncio.sleep(0)
        coordinator.commands.append(command.payload)
        device.state_manager.set_desired(command.optimistic_state)
        return True
    coordinator.async_send_command = publish
    entities = device_config["entities"]
    water = entity_modules.water_heater.RinnaiWaterHeaterEntity(coordinator, "dev1", entities["water_heater"][0])
    heat = entity_modules.number.RinnaiNumberEntity(coordinator, "dev1", entities["number"][0])
    assert (water.min_temp, water.max_temp) == (37, 55)
    assert (heat._attr_native_min_value, heat._attr_native_max_value) == (35, 70)
    await asyncio.gather(water.async_set_temperature(temperature=45), heat.async_set_native_value(60))
    assert coordinator.commands == [{"tempSetting": "2D003705"}, {"tempSetting": "2D003C00"}]
    with pytest.raises(entity_modules.water_heater.ServiceValidationError):
        await water.async_set_temperature(temperature=56)
    with pytest.raises(ValueError):
        await heat.async_set_native_value(71)
    coordinator.state.raw_data.update(heatingTempBound="00000000", hotWaterTempBound="bad")
    heat._update_attributes()
    water._update_attributes()
    assert (water.min_temp, water.max_temp) == (35, 60)
    assert (heat._attr_native_min_value, heat._attr_native_max_value) == (35, 85)
    device.state_manager = RinnaiStateManager()
    await water.async_set_temperature(temperature=45)
    assert len(coordinator.commands) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("model, raw, label, command", [
    ("02720E66", "C2", "低温", {"lowTempMode": "01"}),
    ("02720E76", "82", "低温", {"lowTempMode": "01"}),
    ("02720E76", "C4", "浴缸", {"bathtubMode": "01"}),
    ("02720E76", "88", "按摩水", {"massageMode": "01"}),
    ("0F090011", "0", "制冷", {"operationMode": "00"}),
    ("0F090011", "01", "制热", {"operationMode": "01"}),
    ("0F090011", "02", "地暖", {"operationMode": "02"}),
    ("0F090011", "03", "地暖制热", {"operationMode": "03"}),
    ("0F090011", "04", "送风", {"operationMode": "04"}),
])
async def test_app_mode_readback_and_command(entity_modules, model, raw, label, command):
    profile = json.loads((RINNAI_ROOT / "devices" / f"{model}.json").read_text())
    config = next(item for item in profile["entities"]["select"] if item["key"] == "operation_mode")
    coordinator = StubCoordinator({"operationMode": raw}, profile["state_mapping"])
    entity = entity_modules.select.RinnaiCommandSelect(coordinator, "dev1", config)
    assert entity._attr_current_option == label
    await entity.async_select_option(label)
    assert coordinator.commands == [command]


@pytest.mark.parametrize("raw, expected", [("01", True), ("00", False), ("81", True), ("80", False)])
def test_heat_pump_main_unit_power_report(entity_modules, raw, expected):
    profile = json.loads((RINNAI_ROOT / "devices/0F090011A.json").read_text())
    config = next(item for item in profile["entities"]["switch"] if item["key"] == "hp_unit_power")
    coordinator = StubCoordinator({"hpUnitPower": raw}, profile["state_mapping"])
    entity = entity_modules.switch.RinnaiCommandSwitch(coordinator, "dev1", config)
    assert entity._attr_is_on is expected


@pytest.mark.parametrize("state, expected", [
    ({"returnWaterTemp": 0.0, "hpUnitReturnWaterTemperature": 26}, 0.0),
    ({"returnWaterTemp": -1.0}, -1.0),
    ({"hpUnitReturnWaterTemperature": 26}, 26),
    ({"returnWaterTemp": None, "hpUnitReturnWaterTemperature": 26}, 26),
    ({}, None),
])
def test_heat_pump_return_sensor_fallback(entity_modules, state, expected):
    profile = json.loads((RINNAI_ROOT / "devices/0F090011A.json").read_text())
    config = next(item for item in profile["entities"]["sensor"] if item["key"] == "hp_unit_return_water_temperature")
    coordinator = StubCoordinator(state, profile["state_mapping"])
    entity = entity_modules.sensor.RinnaiGenericSensor(coordinator, "dev1", config)
    entity._update_attributes()
    assert entity._attr_native_value == expected


@pytest.mark.parametrize("model", ["0272001C", "02720022"])
async def test_edit_water_schedule_updates_active_bitmap(entity_modules, model):
    profile = json.loads((RINNAI_ROOT / "devices" / f"{model}.json").read_text())
    coordinator = StubCoordinator(
        {"byteStr": "0001" + "00" * 15},
        profile["state_mapping"],
        schedule_config=profile["schedule_config"],
        schedule_channels=profile["schedule_channels"],
    )
    coordinator.device.pending_schedules = {}
    coordinator.async_read_bitmap_schedule = AsyncMock(
        side_effect=[coordinator.state.raw_data["byteStr"], "0004" + "00" * 9 + "804001" + "00" * 3]
    )
    config = next(s for s in profile["entities"]["text"] if s["mode_index"] == 4)
    editor = entity_modules.text.RinnaiGenericText(coordinator, "dev1", config)
    await editor.async_set_value("0,9,23")
    saved = coordinator.client.save_schedule_hour.await_args.args[1]
    assert saved == "0004" + "000000" * 3 + "804001" + "000000"
    assert coordinator.commands == [{"hotWaterReservationTime": "804001"}]
    assert coordinator.optimistic_states == [{}]


@pytest.mark.parametrize("model", ["02720E86", "0272000E"])
async def test_bitmap_editor_requires_unlocked_device(entity_modules, model):
    profile = json.loads((RINNAI_ROOT / "devices" / f"{model}.json").read_text())
    coordinator = StubCoordinator({"childLock": 1}, profile["state_mapping"])
    editor = entity_modules.text.RinnaiGenericText(coordinator, "dev1", profile["entities"]["text"][0])
    with pytest.raises(ValueError):
        await editor.async_set_value("0,9,23")
    assert coordinator.commands == []
    coordinator.state.raw_data["childLock"] = 0
    await editor.async_set_value("0,9,23")
    assert coordinator.commands == [{"cycleReservationTimeSetting": "01 02 80 "}]

@pytest.mark.parametrize(
    ("model", "key", "saved", "invalid", "valid", "expected"),
    [
        ("0F060017", "heating_temp", "42", "2A", "3C00", 60),
        ("0F060017", "hot_water_temp", "42", "2AXX", "2D00", 45),
        ("0F060028", "heating_temp", "42", "2A00", "3C", 60),
        ("0F060028", "hot_water_temp", "42", "z9", "2D", 45),
        ("0F060028", "burning_state", "燃烧", "00", "55", "未燃烧"),
        ("0F060028", "water_flow_state", "有水流", "00", "55", "无水流"),
        ("0F090009", "hot_water_temp", "42", "FF", "2D", 45),
    ],
)
async def test_read_only_sensor_rejects_saved_value_after_invalid_report(
    entity_modules, monkeypatch, model, key, saved, invalid, valid, expected
):
    profile = json.loads((RINNAI_ROOT / "devices" / f"{model}.json").read_text())
    config = next(item for item in profile["entities"]["sensor"] if item["key"] == key)
    processor = _load_module(
        "custom_components.rinnai.core.processor", RINNAI_ROOT / "core/processor.py", monkeypatch
    )
    coordinator = StubCoordinator({}, profile["state_mapping"])
    entity = entity_modules.sensor.RinnaiGenericSensor(coordinator, "dev1", config)
    entity.async_get_last_state = AsyncMock(return_value=SimpleNamespace(state=saved))
    await entity.async_added_to_hass()

    raw_field = profile["state_mapping"][key]
    for report, public_value in ((invalid, None), (valid, expected), (invalid, None)):
        coordinator.state.raw_data.update(
            processor.process_data({raw_field: report}, profile["processors"])
        )
        entity._handle_coordinator_update()
        assert entity.available
        assert entity.native_value == public_value


async def test_legacy_cumulative_sensor_still_restores_on_initial_zero(entity_modules):
    config = dict(
        key="gas_usage", name="Gas", device_class="gas", state_class="total_increasing",
        state_attribute="gas_usage"
    )
    coordinator = StubCoordinator({"gasUsed": 0}, {"gas_usage": "gasUsed"})
    entity = entity_modules.sensor.RinnaiGenericSensor(coordinator, "dev1", config)
    entity.async_get_last_state = AsyncMock(return_value=SimpleNamespace(state="68"))
    await entity.async_added_to_hass()
    assert entity.native_value == 68


@pytest.mark.parametrize("model", ["02720E32", "0272000D", "02720022", "0F060002", "0F060016"])
async def test_unrepresentable_water_targets_never_send_or_update(entity_modules, model):
    profile = json.loads((RINNAI_ROOT / "devices" / f"{model}.json").read_text())
    config = profile["entities"]["water_heater"][0]
    coordinator = StubCoordinator(
        {"hotWaterTempSetting": 40, "operationMode": "E0"}, profile["state_mapping"]
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(coordinator, "dev1", config)
    previous_target = entity._attr_target_temperature
    for value in (41.5, 47.9, 60.1, float("nan"), float("inf"), True, "bad"):
        with pytest.raises(entity_modules.water_heater.ServiceValidationError):
            await entity.async_set_temperature(temperature=value)
    assert coordinator.commands == []
    assert coordinator.refresh_count == 0
    assert entity._attr_target_temperature == previous_target
    assert not getattr(entity, "_write_count", 0)


async def test_e89_does_not_send_or_round_across_low_temperature_gap(entity_modules):
    profile = json.loads((RINNAI_ROOT / "devices/02720022.json").read_text())
    coordinator = StubCoordinator({"hotWaterTempSetting": 40}, profile["state_mapping"])
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(
        coordinator, "dev1", profile["entities"]["water_heater"][0]
    )
    for value in (31, 32.5, 33, 34, 34.5, 48.5, 66):
        with pytest.raises(entity_modules.water_heater.ServiceValidationError) as error:
            await entity.async_set_temperature(temperature=value)
        exception = error.value
        assert exception.translation_domain == "rinnai"
        assert exception.translation_key == "unsupported_temperature_choices"
        assert exception.translation_placeholders == {
            "temperature": str(value), "choices": "32, 35–65", "step": "1"
        }
        if value == 33:
            for locale in ("en", "zh-Hans"):
                translations = json.loads((RINNAI_ROOT / f"translations/{locale}.json").read_text())
                message = translations["exceptions"][exception.translation_key]["message"]
                assert "32, 35–65" in message.format(**exception.translation_placeholders)
    assert coordinator.commands == []
    assert entity._attr_target_temperature == 40

    for value in (32, 35, 40.0, 48, 49, 65):
        await entity.async_set_temperature(temperature=value)
        assert coordinator.commands.pop() == {"hotWaterTempSetting": f"{int(value):02X}00"}
        assert entity._attr_target_temperature == value


@pytest.mark.parametrize("model", ["0272001C", "02720024", "02720022"])
async def test_cycle_duration_reports_only_supported_settings(entity_modules, model):
    from custom_components.rinnai.core.config_manager import ConfigManager
    from custom_components.rinnai.core.processor import process_data

    manager = ConfigManager()
    manager.load_configs(str(RINNAI_ROOT / "devices"))
    profile = manager.get_config(model)
    key = "temporary_cycle_insulation_time"
    config = next(sensor for sensor in profile.entities["sensor"] if sensor["key"] == key)
    coordinator = StubCoordinator({}, profile.state_mapping)
    entity = entity_modules.sensor.RinnaiGenericSensor(coordinator, "dev1", config)
    entity.async_get_last_state = AsyncMock(return_value=SimpleNamespace(state="60"))
    await entity.async_added_to_hass()
    entity.async_get_last_state.assert_not_awaited()
    assert entity._attr_native_value is None
    assert entity.entity_description.native_unit_of_measurement == "min"

    def report(wire):
        raw = {"temporaryCycleInsulationTime": wire}
        coordinator.state.raw_data.update(process_data(raw, profile.processors))
        entity._handle_coordinator_update()
        return entity._attr_native_value

    for minutes in range(30, 241, 30):
        assert report(f"{minutes:02x}") == minutes
    for invalid in ("00", "1F", "FF", "001E", " 1E", "GG", 30, None):
        assert report(invalid) is None
    assert report("1E") == 30
    assert coordinator.commands == []
