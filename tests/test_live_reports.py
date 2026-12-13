"""Replay offline, online, and partial MQTT reports through the coordinator."""
import importlib
import json
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest

from .test_client_energy import DEVICE_ID, INFO_TOPIC, RINNAI_ROOT, _deliver, _ready_client, client_env


def live_profiles():
    for path in sorted((RINNAI_ROOT / "devices").glob("*.json")):
        if json.loads(path.read_text()).get("features", {}).get("live_state_fields"):
            yield path.stem


@pytest.mark.asyncio
@pytest.mark.parametrize("device_type", live_profiles())
async def test_live_state_after_reconnect(client_env, monkeypatch, device_type):
    for name, attr, value in (
        ("homeassistant.exceptions", "HomeAssistantError", Exception),
        ("homeassistant.helpers.storage", "Store", object),
        ("homeassistant.helpers.update_coordinator", "DataUpdateCoordinator", object),
        ("homeassistant.util", "dt", object),
    ):
        module = ModuleType(name)
        setattr(module, attr, value)
        monkeypatch.setitem(sys.modules, name, module)
    mod = importlib.import_module("custom_components.rinnai.coordinator")
    client_env.client_module.config_manager.load_configs(str(RINNAI_ROOT / "devices"))
    device = mod.RinnaiDevice(DEVICE_ID)
    device.update_from_api_data({"deviceType": device_type, "online": "1"})
    client, mqtt = await _ready_client(client_env, device.config)
    coordinator = object.__new__(mod.RinnaiCoordinator)
    coordinator._devices = {DEVICE_ID: device}
    coordinator.data = {}
    coordinator.client = client
    coordinator.hass = SimpleNamespace(create_task=lambda coro: coro.close())
    coordinator.async_set_updated_data = Mock()
    client.register_callback(DEVICE_ID, lambda changes: coordinator._handle_device_update(DEVICE_ID, changes))

    fields = device.config.features["live_state_fields"]
    sys_topic = INFO_TOPIC.replace("/inf/", "/sys/")
    def push(values):
        _deliver(mqtt, INFO_TOPIC, {"code": "FFFF", "enl": [
            {"id": key, "data": value} for key, value in values.items()
        ]})

    # Pick valid reports through the actual processors configured for each field.
    from custom_components.rinnai.core.processor import process_value

    samples = ("01", "31", "43ABCD", "AA", "0190", "00", "80", "2")
    payload = {
        key: next(sample for sample in samples if process_value(sample, device.config.processors[key]) is not None)
        for key in fields
    }
    push(payload)
    assert all(device.state.raw_data[key] is not None for key in fields)
    _deliver(mqtt, sys_topic, {"ptn": "JA3", "online": "0"})
    assert not device.online
    _deliver(mqtt, sys_topic, {"ptn": "JA3", "online": "01"})
    assert device.online
    assert all(device.state.raw_data[key] is None for key in fields)
    coordinator._process_device_states()
    assert all(device.state.raw_data[key] is None for key in fields)
    push({fields[-1]: "invalid"})
    assert all(device.state.raw_data[key] is None for key in fields)
    push({fields[-1]: payload[fields[-1]]})
    assert device.state.raw_data[fields[-1]] is not None
    assert all(device.state.raw_data[key] is None for key in fields[:-1])
    _deliver(mqtt, sys_topic, {"ptn": "JA3", "online": "01"})
    coordinator._process_device_states()
    assert device.state.raw_data[fields[-1]] is not None
    assert all(device.state.raw_data[key] is None for key in fields[:-1])
