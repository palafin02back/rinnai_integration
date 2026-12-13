"""Regression tests for MQTT energy-frame routing in RinnaiClient.

E86/E88 water heaters push ptn=J05 energy frames on the inf/ topic without an
enl block, while boiler families push them on stg/. The client must accept both
routes so the energy counters reach device_states (raw values; conversion
happens later in the coordinator/device layers).

These tests import the real core/client.py against lightweight stubs for Home
Assistant, aiohttp and paho, so no real Home Assistant environment is required.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from .test_entity_commands import StubCoordinator, entity_modules

ROOT = Path(__file__).resolve().parents[1]
RINNAI_ROOT = ROOT / "custom_components" / "rinnai"
CORE_DIR = RINNAI_ROOT / "core"
MODELS_DIR = RINNAI_ROOT / "models"

DEVICE_ID = "test-device-001"
DEVICE_MAC = "001122334455"
INFO_TOPIC = f"rinnai/SR/01/SR/{DEVICE_MAC}/inf/"
ENERGY_TOPIC = f"rinnai/SR/01/SR/{DEVICE_MAC}/stg/"


class FakeMsg:
    """Minimal MQTT message exposing only the paho payload bytes attribute."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = json.dumps(payload).encode("utf-8")


class FakeMQTTClient:
    """Record subscriptions instead of talking to a real MQTT broker."""

    def __init__(self) -> None:
        self.connected = True
        self.subscriptions: dict[str, Any] = {}
        self.connect_calls = 0

    async def async_connect(self) -> bool:
        self.connect_calls += 1
        return True

    async def async_subscribe(self, topic, message_callback, qos=0):
        self.subscriptions[topic] = message_callback
        return lambda: None


def _load_module(name: str, path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Execute a real integration module and register it under its package name."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def client_env(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Import client.py with lightweight Home Assistant/aiohttp/MQTT stubs."""
    for name in list(sys.modules):
        if name == "custom_components" or name.startswith("custom_components.rinnai"):
            monkeypatch.delitem(sys.modules, name, raising=False)

    # Fake the integration's package skeleton so relative imports resolve to the
    # real files on disk without importing HA-dependent platform modules.
    package_dirs = {
        "custom_components": ROOT / "custom_components",
        "custom_components.rinnai": RINNAI_ROOT,
        "custom_components.rinnai.core": CORE_DIR,
        "custom_components.rinnai.models": MODELS_DIR,
    }
    for name, directory in package_dirs.items():
        package = ModuleType(name)
        package.__path__ = [str(directory)]
        monkeypatch.setitem(sys.modules, name, package)

    aiohttp = ModuleType("aiohttp")

    class ClientError(Exception):
        """Stub of aiohttp.ClientError."""

    class ContentTypeError(ClientError):
        """Stub of aiohttp.ContentTypeError."""

    aiohttp.ClientError = ClientError
    aiohttp.ContentTypeError = ContentTypeError
    monkeypatch.setitem(sys.modules, "aiohttp", aiohttp)

    homeassistant = ModuleType("homeassistant")
    homeassistant.__path__ = []
    homeassistant_core = ModuleType("homeassistant.core")
    homeassistant_core.HomeAssistant = object
    homeassistant_core.callback = lambda func: func
    homeassistant_helpers = ModuleType("homeassistant.helpers")
    homeassistant_helpers.__path__ = []
    homeassistant_aiohttp_client = ModuleType("homeassistant.helpers.aiohttp_client")
    homeassistant_aiohttp_client.async_get_clientsession = lambda hass: None
    for name, module in {
        "homeassistant": homeassistant,
        "homeassistant.core": homeassistant_core,
        "homeassistant.helpers": homeassistant_helpers,
        "homeassistant.helpers.aiohttp_client": homeassistant_aiohttp_client,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)

    # Load the real dependency modules client.py imports. Order matters:
    # models.config must exist before core.config_manager imports it.
    _load_module("custom_components.rinnai.const", RINNAI_ROOT / "const.py", monkeypatch)
    _load_module(
        "custom_components.rinnai.core.command", CORE_DIR / "command.py", monkeypatch
    )
    _load_module(
        "custom_components.rinnai.core.entity_utils",
        CORE_DIR / "entity_utils.py",
        monkeypatch,
    )
    config_model = _load_module(
        "custom_components.rinnai.models.config", MODELS_DIR / "config.py", monkeypatch
    )
    _load_module(
        "custom_components.rinnai.core.config_manager",
        CORE_DIR / "config_manager.py",
        monkeypatch,
    )

    # The real MQTT client pulls in paho; these tests never instantiate it.
    mqtt_stub = ModuleType("custom_components.rinnai.core.mqtt_client")

    class RinnaiMQTTClient:
        """Placeholder for the paho-backed MQTT client."""

    mqtt_stub.RinnaiMQTTClient = RinnaiMQTTClient
    monkeypatch.setitem(
        sys.modules, "custom_components.rinnai.core.mqtt_client", mqtt_stub
    )

    monkeypatch.delitem(
        sys.modules, "custom_components.rinnai.core.client", raising=False
    )
    client_module = importlib.import_module("custom_components.rinnai.core.client")

    return SimpleNamespace(
        client_module=client_module,
        RinnaiDeviceConfig=config_model.RinnaiDeviceConfig,
    )


def _device_config(env: SimpleNamespace):
    """Build a minimal water-heater config for the energy routing tests."""
    return env.RinnaiDeviceConfig.from_dict(
        {
            "name": "test-water-heater",
            "features": {
                "energy_data_keys": [
                    "gasConsumption",
                    "hotWaterBurningTimes",
                    "totalPowerSupplyTime",
                    "totalHotWaterBurningTime",
                ]
            },
        }
    )


async def _ready_client(env: SimpleNamespace, config=None):
    """Create a RinnaiClient via object.__new__ and subscribe its topics."""
    client = object.__new__(env.client_module.RinnaiClient)
    fake_mqtt = FakeMQTTClient()
    client._mqtt_client = fake_mqtt
    client.devices = {DEVICE_ID: {"mac": DEVICE_MAC}}
    client._device_configs = {
        DEVICE_ID: _device_config(env) if config is None else config
    }
    client.device_states = {DEVICE_ID: {}}
    client._live_revisions = {}
    client._state_callbacks = {}
    client._mqtt_subscriptions = {}
    await client._setup_mqtt_for_device(DEVICE_ID)
    return client, fake_mqtt


def _deliver(fake_mqtt: FakeMQTTClient, topic: str, payload: dict[str, Any]) -> None:
    """Invoke the registered MQTT callback for topic like paho would."""
    message_callback = fake_mqtt.subscriptions.get(topic)
    assert message_callback is not None, (
        f"no MQTT subscription for {topic!r}; got {sorted(fake_mqtt.subscriptions)}"
    )
    message_callback(FakeMsg(payload))


@pytest.mark.asyncio
async def test_energy_frame_on_info_topic_updates_counters(client_env):
    """E86 pushes ptn=J05 energy frames on inf/; they must reach device_states."""
    client, fake_mqtt = await _ready_client(client_env)

    _deliver(
        fake_mqtt,
        INFO_TOPIC,
        {
            "ptn": "J05",
            "id": DEVICE_ID,
            "sum": "02",
            "egy": [
                {"hotWaterBurningTimes": "00000650"},
                {"gasConsumption": "00000000000ACD8B"},
            ],
        },
    )

    assert client.device_states[DEVICE_ID] == {
        "hotWaterBurningTimes": "00000650",
        "gasConsumption": "00000000000ACD8B",
    }


@pytest.mark.asyncio
async def test_energy_frame_on_energy_topic_still_updates_counters(client_env):
    """Boilers keep pushing ptn=J05 on stg/; that route must not regress."""
    client, fake_mqtt = await _ready_client(client_env)

    _deliver(
        fake_mqtt,
        ENERGY_TOPIC,
        {
            "ptn": "J05",
            "id": DEVICE_ID,
            "sum": "2",
            "egy": [
                {"totalPowerSupplyTime": "06F2"},
                {"totalHotWaterBurningTime": "0049"},
            ],
        },
    )

    assert client.device_states[DEVICE_ID] == {
        "totalPowerSupplyTime": "06F2",
        "totalHotWaterBurningTime": "0049",
    }


@pytest.mark.asyncio
async def test_info_topic_status_frame_still_updates_state(client_env):
    """Regular inf/ device status frames (code=FFFF + enl) must keep working."""
    client, fake_mqtt = await _ready_client(client_env)

    _deliver(
        fake_mqtt,
        INFO_TOPIC,
        {
            "ptn": "J00",
            "code": "FFFF",
            "id": DEVICE_ID,
            "sum": "1",
            "enl": [{"id": "burningState", "data": "1"}],
        },
    )

    assert client.device_states[DEVICE_ID] == {"burningState": "1"}


@pytest.mark.asyncio
async def test_non_energy_info_frame_is_ignored(client_env):
    """An inf/ frame with neither enl nor egy must not touch device_states."""
    client, fake_mqtt = await _ready_client(client_env)

    _deliver(
        fake_mqtt,
        INFO_TOPIC,
        {
            "ptn": "J02",
            "id": DEVICE_ID,
            "sum": "1",
            "mnt": [{"id": "m01", "data": "02"}],
        },
    )

    assert client.device_states[DEVICE_ID] == {}


@pytest.mark.asyncio
async def test_energy_frame_keys_filtered_by_device_features(client_env):
    """Only keys listed in features.energy_data_keys are stored."""
    config = _device_config(client_env)
    assert "hotWaterBurningTimes" in config.features["energy_data_keys"]

    config.features["energy_data_keys"] = [
        key
        for key in config.features["energy_data_keys"]
        if key != "gasConsumption"
    ]
    assert "gasConsumption" not in config.features["energy_data_keys"]

    client, fake_mqtt = await _ready_client(client_env, config=config)

    _deliver(
        fake_mqtt,
        INFO_TOPIC,
        {
            "ptn": "J05",
            "id": DEVICE_ID,
            "sum": "02",
            "egy": [
                {"hotWaterBurningTimes": "00000650"},
                {"gasConsumption": "00000000000ACD8B"},
            ],
        },
    )

    state = client.device_states[DEVICE_ID]
    assert "gasConsumption" not in state
    assert state == {"hotWaterBurningTimes": "00000650"}


@pytest.mark.asyncio
async def test_info_frame_with_state_and_energy_payloads_merges_both(client_env):
    """A frame carrying both enl and egy must keep the energy counters."""
    client, fake_mqtt = await _ready_client(client_env)

    _deliver(
        fake_mqtt,
        INFO_TOPIC,
        {
            "ptn": "J05",
            "code": "FFFF",
            "id": DEVICE_ID,
            "sum": "3",
            "enl": [{"id": "burningState", "data": "1"}],
            "egy": [{"gasConsumption": "00000000000ACD8B"}],
        },
    )

    assert client.device_states[DEVICE_ID] == {
        "burningState": "1",
        "gasConsumption": "00000000000ACD8B",
    }


@pytest.mark.asyncio
async def test_online_and_partial_frames_reach_coordinator(client_env, monkeypatch):
    """Replay two E88 counters after an offline event, then restore older data."""
    from unittest.mock import AsyncMock, Mock

    for name, attr, value in [
        ("homeassistant.exceptions", "HomeAssistantError", Exception),
        ("homeassistant.helpers.storage", "Store", object),
        ("homeassistant.helpers.update_coordinator", "DataUpdateCoordinator", object),
        ("homeassistant.util", "dt", object),
    ]:
        module = ModuleType(name)
        setattr(module, attr, value)
        monkeypatch.setitem(sys.modules, name, module)
    coordinator_module = importlib.import_module("custom_components.rinnai.coordinator")
    client_env.client_module.config_manager.load_configs(str(RINNAI_ROOT / "devices"))
    device = coordinator_module.RinnaiDevice(device_id=DEVICE_ID)
    device.update_from_api_data({"deviceType": "0272000E", "online": "1"})
    client, mqtt = await _ready_client(client_env, device.config)
    coordinator = object.__new__(coordinator_module.RinnaiCoordinator)
    coordinator._devices = {DEVICE_ID: device}
    coordinator.data = {}
    coordinator.async_set_updated_data = Mock()
    coordinator._energy_data_loaded = True
    coordinator._store = SimpleNamespace(async_save=AsyncMock(), async_load=AsyncMock(
        return_value={DEVICE_ID: {"hotWaterBurningTimes": 9, "gasConsumption": 12.5}}
    ))
    tasks = []
    coordinator.hass = SimpleNamespace(create_task=tasks.append)
    client.register_callback(DEVICE_ID, lambda data: coordinator._handle_device_update(DEVICE_ID, data))

    _deliver(mqtt, INFO_TOPIC.replace("/inf/", "/sys/"), {"ptn": "JA3", "online": "0"})
    assert not device.online
    _deliver(mqtt, INFO_TOPIC.replace("/inf/", "/sys/"), {"ptn": "JA3", "online": "01"})
    assert device.online
    _deliver(mqtt, INFO_TOPIC, {"ptn": "J05", "egy": [{"hotWaterBurningTimes": "00000650"}]})
    assert device.online
    assert device.state.raw_data["hotWaterBurningTimes"] == 1616
    _deliver(mqtt, ENERGY_TOPIC, {"ptn": "J05", "egy": [
        {"totalPowerSupplyTime": "06F2"}, {"totalHotWaterBurningTime": "0049"},
    ]})
    assert device.state.raw_data["totalPowerSupplyTime"] == pytest.approx(1778 / 24)
    assert device.state.raw_data["totalHotWaterBurningTime"] == 73
    await coordinator._load_energy_data()
    assert device.state.raw_data["hotWaterBurningTimes"] == 1616
    assert device.state.raw_data["gasConsumption"] == 12.5
    _deliver(mqtt, INFO_TOPIC, {"ptn": "J00", "code": "FFFF", "enl": [
        {"id": "burningState", "data": "1"},
    ]})
    assert len(tasks) == 2
    for task in tasks:
        await task
    assert coordinator._store.async_save.await_args.args[0][DEVICE_ID]["hotWaterBurningTimes"] == 1616


@pytest.mark.asyncio
async def test_invalid_and_missing_counters_preserve_last_report(client_env):
    from unittest.mock import AsyncMock

    client, mqtt = await _ready_client(client_env)
    key = "hotWaterBurningTimes"
    for value in ["0065", None, False, "", "-1", "bad!", -2]:
        _deliver(mqtt, INFO_TOPIC, {"ptn": "J05", "egy": [{key: value}]})
    _deliver(mqtt, INFO_TOPIC, {"code": "FFFF", "enl": [{"id": key, "data": None}]})
    client._authenticated_request = AsyncMock(return_value={"success": True, "data": {"power": "01"}})
    assert await client.fetch_device_state(DEVICE_ID)
    assert client.device_states[DEVICE_ID] == {key: "0065", "power": "01"}
    _deliver(mqtt, ENERGY_TOPIC, {"ptn": "J05", "egy": [{key: "0000"}]})
    assert client.device_states[DEVICE_ID][key] == "0000"


@pytest.mark.parametrize("model", ["0F060016", "0F060G55", "0F060001", "0F06000C", "0272000E", "02720E86"])
def test_experimental_meter_defaults_and_zero_reset(entity_modules, model):
    profile = json.loads((RINNAI_ROOT / "devices" / f"{model}.json").read_text())
    mapping = profile["state_mapping"]
    coordinator = StubCoordinator({}, mapping)
    expected = {"gas_usage", "hot_water_burning_times", "total_hot_water_burning_time"}
    if model.startswith("0F"):
        expected.update({"heating_burning_times", "total_heating_burning_time"})
    if model != "0F060001":
        expected.add("total_power_supply_time")
    if model in {"0F060016", "0F060G55", "0F06000C"}:
        expected.add("supply_time")
    for key in expected:
        config = next(s for s in profile["entities"]["sensor"] if s["key"] == key)
        entity = entity_modules.sensor.RinnaiGenericSensor(coordinator, "dev1", config)
        assert entity._attr_entity_registry_enabled_default is False
        enabled = entity_modules.sensor.RinnaiGenericSensor(coordinator, "dev1", config, True)
        assert getattr(enabled, "_attr_entity_registry_enabled_default", True)
        enabled._restored_native_value = 99
        enabled._update_attributes()
        assert enabled._attr_native_value == 99
        coordinator.state.raw_data[mapping[key]] = 0
        enabled._update_attributes()
        assert enabled._attr_native_value == 0

@pytest.mark.asyncio
async def test_reconnect_requires_fresh_live_fields(client_env):
    from unittest.mock import AsyncMock

    profile = _device_config(client_env)
    profile.features["live_state_fields"] = ["left", "right"]
    client, mqtt = await _ready_client(client_env, profile)
    sys_topic = INFO_TOPIC.replace("/inf/", "/sys/")

    def push(**fields):
        _deliver(mqtt, INFO_TOPIC, {"code": "FFFF", "enl": [
            {"id": key, "data": value} for key, value in fields.items()
        ]})

    push(left="01", right="01", setting="28")

    async def delayed_snapshot(*args, **kwargs):
        _deliver(mqtt, sys_topic, {"ptn": "JA3", "online": "0"})
        _deliver(mqtt, sys_topic, {"ptn": "JA3", "online": "01"})
        assert client.device_states[DEVICE_ID]["left"] is None
        assert client.device_states[DEVICE_ID]["right"] is None
        assert client.device_states[DEVICE_ID]["setting"] == "28"
        push(right="00")
        return {"success": True, "data": {"left": "01", "right": "01"}}

    client._authenticated_request = delayed_snapshot
    assert await client.fetch_device_state(DEVICE_ID)
    assert client.device_states[DEVICE_ID]["left"] is None
    assert client.device_states[DEVICE_ID]["right"] == "00"

    client._authenticated_request = AsyncMock(return_value={"success": True, "data": {"left": "00"}})
    assert await client.fetch_device_state(DEVICE_ID)
    assert client.device_states[DEVICE_ID]["left"] == "00"
