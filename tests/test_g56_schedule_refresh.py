"""G56 schedule readback, normal polling and MQTT replay using offline transports."""
import importlib
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest

from .test_client_energy import DEVICE_ID, INFO_TOPIC, RINNAI_ROOT, _deliver, _ready_client, client_env
from .test_entity_commands import _install_homeassistant_stubs

ON = "0101DB446CDB006E4818C680017F80017F"
OFF = "00" + ON[2:]


@pytest.fixture
async def setup_schedule(client_env, monkeypatch):
    _install_homeassistant_stubs(monkeypatch)

    class Coordinator:
        def __init__(self, hass, *args, **kwargs):
            self.hass = hass
            self.last_update_success = True
            self.async_update_listeners = Mock()
            self.async_set_updated_data = Mock(side_effect=lambda _: self.async_update_listeners())

    sys.modules["homeassistant.helpers.update_coordinator"].DataUpdateCoordinator = Coordinator
    for name, attr, value in (
        ("homeassistant.helpers.storage", "Store", Mock()),
        ("homeassistant.util", "dt", object),
    ):
        module = ModuleType(name)
        setattr(module, attr, value)
        monkeypatch.setitem(sys.modules, name, module)
    mod = importlib.import_module("custom_components.rinnai.coordinator")
    clock = SimpleNamespace(now=0)
    monkeypatch.setattr(mod, "time", SimpleNamespace(
        time=lambda: 10_000 + clock.now, monotonic=lambda: clock.now,
    ))
    manager = client_env.client_module.config_manager
    manager.load_configs(str(RINNAI_ROOT / "devices"))

    async def setup(model="0F06000C"):
        client, mqtt = await _ready_client(client_env, manager.get_config(model))
        client.login = AsyncMock(return_value=True)
        client.fetch_devices = AsyncMock(return_value=True)
        client.devices[DEVICE_ID].update(deviceType=model, online="1")
        client._authenticated_request = AsyncMock(return_value={
            "success": True, "data": {"byteStr": ON, "power": "31"},
        })
        client.perform_request = AsyncMock(return_value={"byteStr": ON})
        client.send_command = AsyncMock()
        coord = mod.RinnaiCoordinator(SimpleNamespace(create_task=lambda coro: coro.close()), client)
        coord._energy_data_loaded = True
        coord._fetch_consumption_data = AsyncMock()
        coord.data = await coord._async_update_data()
        client.perform_request.reset_mock()
        coord.async_set_updated_data.reset_mock()
        return coord, mqtt, clock

    return setup


def push(mqtt, key, value):
    _deliver(mqtt, INFO_TOPIC, {"code": "03F1", "enl": [{"id": key, "data": value}]})


def assert_table(coord, value):
    device = coord.get_device(DEVICE_ID)
    assert device.state.raw_data["byteStr"] == value
    assert device.state_manager.raw_remote_state["byteStr"] == value
    assert coord.client.device_states[DEVICE_ID]["byteStr"] == value


@pytest.mark.asyncio
@pytest.mark.parametrize("model", ["0F06000C", "0F06001B"])
async def test_switch_readback_survives_next_poll_and_app_edit(setup_schedule, model):
    coord, mqtt, clock = await setup_schedule(model)
    client = coord.client
    device = coord.get_device(DEVICE_ID)

    def entity(platform, cls):
        factory = getattr(importlib.import_module("custom_components.rinnai." + platform), cls)
        config = next(c for c in device.config.entities[platform] if c["key"] == "heating_reservation")
        return factory(coord, DEVICE_ID, config)

    switch = entity("switch", "RinnaiHeatingReservationSwitch")
    sensor = entity("sensor", "RinnaiHeatingReservationSensor")

    def refresh_entities():
        switch._handle_coordinator_update()
        sensor._handle_coordinator_update()

    coord.async_update_listeners.side_effect = refresh_entities
    assert switch._attr_is_on and sensor.native_value == "On"
    client.perform_request.side_effect = [True, {"byteStr": OFF, "power": "00"}]
    await switch.async_turn_off()
    assert client.perform_request.await_args_list == [
        call(DEVICE_ID, "save_schedule", success_only=True, data=OFF),
        call(DEVICE_ID, "get_schedule"),
    ]
    assert_table(coord, OFF)
    assert not switch._attr_is_on and sensor.native_value == "Off"
    assert device.state.raw_data["power"] == "31"

    # The ordinary state endpoint still has the pre-save table. MQTT traffic
    # must notify entities without postponing HA's next scheduled refresh.
    coord.async_set_updated_data.reset_mock()
    push(mqtt, "burningState", "31")
    coord.async_set_updated_data.assert_not_called()
    client.perform_request.reset_mock(side_effect=True)
    client.perform_request.return_value = {"byteStr": ON}
    for clock.now in (300, 600):
        coord.data = await coord._async_update_data()
        refresh_entities()
        assert_table(coord, OFF)
        assert not switch._attr_is_on and sensor.native_value == "Off"
    client.perform_request.assert_not_awaited()

    clock.now = 900
    coord.data = await coord._async_update_data()
    refresh_entities()
    client.perform_request.assert_awaited_once_with(DEVICE_ID, "get_schedule")
    assert_table(coord, ON)
    assert switch._attr_is_on and sensor.native_value == "On"
    client.send_command.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", [False, True, None, {}, {"byteStr": "01"},
                                      {"byteStr": "FF" + ON[2:]}, {"byteStr": "0Z" + ON[2:]}])
async def test_invalid_table_does_not_clear_schedule_or_cause_poll_storm(setup_schedule, invalid):
    coord, mqtt, clock = await setup_schedule()
    coord.client.perform_request.return_value = invalid
    clock.now = 900
    await coord._async_update_data()
    assert_table(coord, ON)
    clock.now = 960
    await coord._async_update_data()
    coord.client.perform_request.assert_awaited_once_with(DEVICE_ID, "get_schedule")
    clock.now = 1800
    coord.client.perform_request.return_value = {"byteStr": OFF}
    await coord._async_update_data()
    assert_table(coord, OFF)


@pytest.mark.asyncio
async def test_new_mqtt_report_wins_over_inflight_get_and_ignores_hot_water(setup_schedule):
    coord, mqtt, clock = await setup_schedule()

    async def delayed_read(*args, **kwargs):
        push(mqtt, "heatingReservationMode", OFF)
        return {"byteStr": ON}

    clock.now = 900
    coord.client.perform_request.side_effect = delayed_read
    await coord._async_update_data()
    coord.client.perform_request.assert_awaited_once()
    assert_table(coord, OFF)
    push(mqtt, "hotWaterReservationMode", ON)
    push(mqtt, "heatingReservationMode", "01")
    assert_table(coord, OFF)


@pytest.mark.asyncio
async def test_poll_skips_active_edit_and_does_not_block_forced_readback(setup_schedule):
    coord, mqtt, clock = await setup_schedule()
    clock.now = 900
    async with coord.get_device(DEVICE_ID).schedule_lock:
        await coord._async_update_data()
        coord.client.perform_request.assert_not_awaited()
        coord.client.perform_request.return_value = {"byteStr": OFF}
        await coord.async_refresh_schedule(DEVICE_ID)
    clock.now = 1200
    await coord._async_update_data()
    coord.client.perform_request.assert_awaited_once()
    assert_table(coord, OFF)


@pytest.mark.asyncio
async def test_dual_channel_model_does_not_acquire_extra_polls(setup_schedule):
    coord, mqtt, clock = await setup_schedule("0F060001")
    clock.now = 1800
    await coord._async_update_data()
    coord.client.perform_request.assert_not_awaited()
