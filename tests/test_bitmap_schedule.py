"""Split HTTP schedule and MQTT bitmap updates, with no real transport."""
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from .test_client_energy import DEVICE_ID, INFO_TOPIC, RINNAI_ROOT, _deliver, _ready_client, client_env
from .test_entity_commands import _install_homeassistant_stubs


INITIAL = "0001" + "00" * 15
EDITED = "0004" + "00" * 9 + "804001" + "00" * 3


@pytest.fixture(params=["0272001C", "02720022", "02720024"])
async def schedule(client_env, monkeypatch, request):
    _install_homeassistant_stubs(monkeypatch)
    sys.modules["homeassistant.helpers.update_coordinator"].DataUpdateCoordinator = object
    for name, attr in (("homeassistant.helpers.storage", "Store"), ("homeassistant.util", "dt")):
        stub = ModuleType(name)
        setattr(stub, attr, object)
        monkeypatch.setitem(sys.modules, name, stub)
    from custom_components.rinnai.coordinator import RinnaiCoordinator, RinnaiDevice
    from custom_components.rinnai.select import RinnaiGenericSelect
    from custom_components.rinnai.sensor import RinnaiHeatingReservationSensor
    from custom_components.rinnai.switch import RinnaiHeatingReservationSwitch
    from custom_components.rinnai.text import RinnaiGenericText

    client_env.client_module.config_manager.load_configs(str(RINNAI_ROOT / "devices"))
    device = RinnaiDevice(DEVICE_ID)
    device.update_from_api_data({"deviceType": request.param, "online": "1"})
    client, mqtt = await _ready_client(client_env, device.config)
    state = {"byteStr": INITIAL, "heatingReservationMode": "unrelated"}
    client.device_states[DEVICE_ID].update(state)
    device.update_state(state)
    coordinator = object.__new__(RinnaiCoordinator)
    coordinator._devices = {DEVICE_ID: device}
    coordinator._next_schedule_poll = {}
    coordinator.data = {"device_states": {DEVICE_ID: device.state}}
    coordinator.client = client
    coordinator.hass = SimpleNamespace(create_task=lambda coro: coro.close())
    client.register_callback(DEVICE_ID, lambda changes: coordinator._handle_device_update(DEVICE_ID, changes))
    server = SimpleNamespace(table=INITIAL, accept=True, readback=True, saved=[])

    async def request_schedule(device_id, name, *, heat_type, **kwargs):
        assert device_id == DEVICE_ID
        if name == "get_schedule":
            assert heat_type == "0"
            if not server.readback and server.saved:
                return None
            return {"hotWaterReservationMode": server.table, "heatingReservationMode": "ignored"}
        assert name == "save_schedule" and heat_type == "1"
        if server.accept:
            server.table = kwargs["data"]
            server.saved.append(server.table)
        return server.accept

    client.perform_request = AsyncMock(side_effect=request_schedule)
    client.send_command = AsyncMock(return_value=True)

    def entity(cls, platform, key):
        config = next(e for e in device.config.entities[platform] if e["key"] == key)
        return cls(coordinator, DEVICE_ID, config)

    entities = dict(
        slot4=entity(RinnaiGenericText, "text", "schedule_mode_4"),
        slot5=entity(RinnaiGenericText, "text", "schedule_mode_5"),
        mode=entity(RinnaiGenericSelect, "select", "reservation_mode"),
        switch=entity(RinnaiHeatingReservationSwitch, "switch", "hot_water_reservation_switch"),
        sensor=entity(RinnaiHeatingReservationSensor, "sensor", "hot_water_reservation"),
    )

    def notify(data):
        for item in entities.values():
            item._handle_coordinator_update()

    coordinator.async_set_updated_data = notify
    return SimpleNamespace(**entities, server=server, client=client, mqtt=mqtt, coordinator=coordinator)


async def test_partial_save_preserves_other_slots_and_channel(schedule):
    s = schedule
    s.client.send_command.return_value = False
    with pytest.raises(RuntimeError, match="Schedule saved, but"):
        await s.slot4.async_set_value("0,9,23")
    assert s.server.saved == [EDITED]
    assert s.switch._attr_is_on is False
    assert s.mode._attr_current_option == "Mode 4"
    s.coordinator._process_device_states()
    assert s.coordinator.get_device_state(DEVICE_ID).raw_data["byteStr"] == EDITED
    s.client.send_command.assert_awaited_once_with(DEVICE_ID, {"hotWaterReservationTime": "804001"})

    # Even a valid-looking older server result must not clobber the edit.
    s.server.table = INITIAL
    with pytest.raises(RuntimeError, match="could not be confirmed"):
        await s.slot5.async_set_value("1")
    assert s.server.saved == [EDITED]
    assert s.switch._attr_is_on is None
    assert s.slot4._attr_native_value is None
    assert s.mode._attr_current_option is None

    s.server.table = EDITED
    s.client.send_command.return_value = True
    await s.slot5.async_set_value("1")
    assert s.server.saved[-1] == "0005" + "00" * 9 + "804001400000"
    assert s.client.send_command.await_count == 2
    assert s.coordinator.get_device_state(DEVICE_ID).raw_data["heatingReservationMode"] == "unrelated"
    await s.switch.async_turn_on()
    assert s.server.saved[-1] == "01" + s.server.saved[-2][2:]
    assert s.client.send_command.await_count == 2


async def test_unconfirmed_or_failed_save_sends_no_bitmap(schedule):
    s = schedule
    s.server.accept = False
    with pytest.raises(RuntimeError, match="save failed"):
        await s.mode.async_select_option("Mode 4")
    assert s.mode._attr_current_option == "Mode 1"
    s.server.accept = True
    s.server.readback = False
    with pytest.raises(RuntimeError, match="could not be confirmed"):
        await s.slot4.async_set_value("0,9,23")
    s.coordinator._process_device_states()
    assert s.coordinator.get_device_state(DEVICE_ID).raw_data["byteStr"] is None
    with pytest.raises(RuntimeError, match="could not be confirmed"):
        await s.switch.async_turn_on()
    assert s.server.saved == [EDITED]
    s.client.send_command.assert_not_awaited()
    s.server.readback = True
    await s.switch.async_turn_off()
    assert s.server.saved[-1] == EDITED
    s.client.send_command.assert_not_awaited()


async def test_reported_bitmap_requires_a_device_report(schedule):
    s = schedule

    def report(value):
        _deliver(s.mqtt, INFO_TOPIC, {"code": "FFFF", "enl": [
            {"id": "hotWaterReservationTime", "data": value}
        ]})

    def attrs():
        return s.sensor._attr_extra_state_attributes

    await s.slot4.async_set_value("0,9,23")
    assert attrs()["current_schedule"] == "00:00-01:00, 09:00-10:00, 23:00-24:00"
    assert attrs()["reported_active_schedule"] is None
    assert attrs()["active_schedule_matches"] is None
    report("000000")
    assert attrs()["active_schedule_matches"] is False
    report("804001")
    assert attrs()["active_schedule_matches"] is True
    assert s.switch._attr_is_on is False
    for online in ("0", "01"):
        _deliver(s.mqtt, INFO_TOPIC.replace("/inf/", "/sys/"), {"ptn": "JA3", "online": online})
    s.coordinator.process_device_states()
    assert attrs()["reported_active_schedule"] is None
    report("bad-data")
    assert attrs()["active_schedule_matches"] is None
    report("804001")
    assert attrs()["active_schedule_matches"] is True
    await s.mode.async_select_option("Mode 4")
    assert s.client.send_command.await_count == 1


async def test_missing_channel_and_invalid_preflight_never_overwrite(schedule):
    s = schedule
    for table in ("0000" + "00" * 15, "FF" + INITIAL[2:], INITIAL + "00", "invalid", None):
        s.server.table = table
        with pytest.raises(RuntimeError, match="valid schedule"):
            await s.switch.async_turn_off()
    s.client.perform_request.return_value = {"byteStr": INITIAL, "heatingReservationMode": INITIAL}
    s.client.perform_request.side_effect = None
    with pytest.raises(RuntimeError, match="valid schedule"):
        await s.slot4.async_set_value("0,9,23")
    assert all(call.args[1] == "get_schedule" for call in s.client.perform_request.await_args_list)
    s.client.send_command.assert_not_awaited()
