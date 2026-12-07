"""E86/E88 regressions from cloud snapshots and the legacy App protocol."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from .test_entity_commands import StubCoordinator, entity_modules

ROOT = Path(__file__).resolve().parents[1] / 'custom_components' / 'rinnai'


@pytest.fixture(params=['02720E86', '0272000E'])
def profile(request):
    return json.loads((ROOT / 'devices' / f'{request.param}.json').read_text())


def coordinator_for(profile, raw):
    spec = importlib.util.spec_from_file_location('e86_snapshot_processor', ROOT / 'core' / 'processor.py')
    processor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(processor)
    coordinator = StubCoordinator(processor.process_data(raw, profile['processors']), profile['state_mapping'])
    coordinator.device.config.schedule_config = profile.get('schedule_config', {})
    coordinator.device.config.features = profile['features']
    return coordinator


def entity_config(profile, platform, key):
    return next(config for config in profile['entities'][platform] if config['key'] == key)


def test_observed_temperature_and_fault_are_not_zero_or_missing(entity_modules, profile):
    coordinator = coordinator_for(profile, {
        'hotWaterTempSetting': '2A', 'operationMode': 'A0',
        'burningState': '0', 'errorCode': '0',
    })
    temperature = entity_modules.sensor.RinnaiGenericSensor(
        coordinator, 'dev1', entity_config(profile, 'sensor', 'hot_water_temp')
    )
    fault = entity_modules.sensor.RinnaiGenericSensor(
        coordinator, 'dev1', entity_config(profile, 'sensor', 'fault_code')
    )
    temperature._update_attributes()
    fault._update_attributes()
    assert temperature._attr_native_value == 42
    assert fault._attr_native_value == '0'


@pytest.mark.parametrize(('raw', 'expected'), [('0', 'Standby'), ('1', 'Burning')])
def test_burning_flag_uses_device_values(entity_modules, profile, raw, expected):
    coordinator = coordinator_for(profile, {'burningState': raw})
    entity = entity_modules.sensor.RinnaiGenericSensor(
        coordinator, 'dev1', entity_config(profile, 'sensor', 'burning_state')
    )
    entity._update_attributes()
    assert entity._attr_native_value == expected


@pytest.mark.parametrize(('mode', 'label', 'massage', 'powered'), [
    ('A0', '正常', False, True),
    ('E0', '正常', False, True),
    ('90', '淋浴', False, True),
    ('C8', '按摩水', True, True),
    ('84', '浴缸', False, True),
    ('82', '低温', False, True),
    ('81', '厨房', False, True),
    ('00', None, False, False),
])
def test_mode_flags_ignore_circulation_bit(entity_modules, profile, mode, label, massage, powered):
    coordinator = coordinator_for(profile, {'operationMode': mode})
    select = entity_modules.select.RinnaiCommandSelect(
        coordinator, 'dev1', entity_config(profile, 'select', 'operation_mode')
    )
    massage_entity = entity_modules.switch.RinnaiCommandSwitch(
        coordinator, 'dev1', entity_config(profile, 'switch', 'massage_mode')
    )
    power_entity = entity_modules.switch.RinnaiCommandSwitch(
        coordinator, 'dev1', entity_config(profile, 'switch', 'power')
    )
    assert select._attr_current_option == label
    assert massage_entity._attr_is_on is massage
    assert power_entity._attr_is_on is powered


@pytest.mark.parametrize('raw', [None, '', 'invalid', '-1'])
def test_invalid_mode_does_not_become_known_off(entity_modules, profile, raw):
    coordinator = coordinator_for(profile, {'operationMode': raw})
    power = entity_modules.switch.RinnaiCommandSwitch(
        coordinator, 'dev1', entity_config(profile, 'switch', 'power')
    )
    select = entity_modules.select.RinnaiCommandSelect(
        coordinator, 'dev1', entity_config(profile, 'select', 'operation_mode')
    )
    assert power._attr_is_on is None
    assert select._attr_current_option is None



@pytest.mark.parametrize(('raw', 'expected'), [
    ('C0 C0 0F', '06:00-08:00, 14:00-20:00'),
    ('000000', 'Off'),
    ('FFFFFF', '00:00-24:00'),
    (None, None),
    ('invalid', None),
])
def test_cycle_reservation_hours_use_device_bitmap(entity_modules, profile, raw, expected):
    coordinator = coordinator_for(profile, {'cycleReservationTimeSetting': raw})
    entity = entity_modules.sensor.RinnaiScheduleBitmapSensor(
        coordinator, 'dev1', entity_config(profile, 'sensor', 'cycle_reservation_time')
    )
    assert entity._attr_native_value == expected


@pytest.mark.asyncio
async def test_power_and_mode_publish_verified_commands(entity_modules, profile):
    coordinator = coordinator_for(profile, {'operationMode': 'A0'})
    power = entity_modules.switch.RinnaiCommandSwitch(
        coordinator, 'dev1', entity_config(profile, 'switch', 'power')
    )
    select = entity_modules.select.RinnaiCommandSelect(
        coordinator, 'dev1', entity_config(profile, 'select', 'operation_mode')
    )
    await select.async_select_option('淋浴')
    await power.async_turn_off()
    assert coordinator.commands == [{'showerMode': '01'}, {'power': '00'}]
    assert select._attr_current_option == '淋浴'
    assert power._attr_is_on is False


@pytest.mark.asyncio
@pytest.mark.parametrize(('mode', 'current', 'requested', 'expected'), [
    ('A0', 48, 49, 50),
    ('E0', 50, 53, 55),
    ('90', 44, 46, 45),
    ('81', 41, 43, 42),
])
async def test_unsupported_temperature_uses_nearest_mode_setpoint(
    entity_modules, profile, mode, current, requested, expected
):
    config = entity_config(profile, 'water_heater', 'main')
    control = config['relative_temperature_control']
    control['step_delay_seconds'] = 0
    allowed = control['allowed_temps_by_mode'][f'{int(mode, 16) & 0x3F:02X}']
    coordinator = StubCoordinator(
        {'hotWaterTempSetting': current, 'operationMode': mode},
        profile['state_mapping'],
        temperature_steps=allowed,
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(
        coordinator, 'dev1', config
    )

    await entity.async_set_temperature(temperature=requested)

    assert coordinator.commands == [{'hotWaterTempOperate': '01'}]
    assert entity._attr_target_temperature == expected
    assert entity._attr_extra_state_attributes['温度提示'] == (
        f'不支持{requested}℃，已切换至最近支持的{expected}℃'
    )


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', [None, 'invalid', '00'])
async def test_temperature_adjustment_does_not_bypass_unknown_mode(
    entity_modules, profile, mode
):
    coordinator = StubCoordinator(
        {'hotWaterTempSetting': 48, 'operationMode': mode},
        profile['state_mapping'],
    )
    entity = entity_modules.water_heater.RinnaiWaterHeaterEntity(
        coordinator, 'dev1', entity_config(profile, 'water_heater', 'main')
    )

    await entity.async_set_temperature(temperature=49)

    assert coordinator.commands == []
    assert entity._attr_target_temperature == 48


# --- Energy counters and diagnostics added with the E86/E88 shadow protocol ---

@pytest.mark.parametrize(('raw', 'expected'), [
    (
        {'childLock': '1', 'faucetNotCloseSign': '0', 'hotWaterUseableSign': '1'},
        {'child_lock': '开启', 'faucet_not_close': '关', 'hot_water_useable': '是'},
    ),
    ({'childLock': '0'}, {'child_lock': '关闭'}),
])
def test_diagnostic_status_sensors_map_device_values(entity_modules, profile, raw, expected):
    coordinator = coordinator_for(profile, raw)
    for key, label in expected.items():
        entity = entity_modules.sensor.RinnaiGenericSensor(
            coordinator, 'dev1', entity_config(profile, 'sensor', key)
        )
        entity._update_attributes()
        assert entity._attr_native_value == label


def test_energy_counters_decode_egy_frame(entity_modules, profile):
    coordinator = coordinator_for(profile, {
        'gasConsumption': '00000000000ACD8B',
        'hotWaterBurningTimes': '00000650',
        'totalPowerSupplyTime': '06F2',
        'totalHotWaterBurningTime': '0049',
    })

    def sensor_value(key):
        entity = entity_modules.sensor.RinnaiGenericSensor(
            coordinator, 'dev1', entity_config(profile, 'sensor', key)
        )
        entity._update_attributes()
        return entity._attr_native_value

    # 0x000ACD8B = 707979; the raw gas consumption counter is scaled by 1/10000.
    assert sensor_value('gas_usage') == pytest.approx(70.7979)
    assert sensor_value('hot_water_burning_times') == 1616
    # 0x06F2 = 1778 h; totalPowerSupplyTime is exposed in days.
    assert sensor_value('total_power_supply_time') == pytest.approx(1778 / 24)
    assert sensor_value('total_hot_water_burning_time') == 73


ENERGY_DATA_KEYS = (
    'gasConsumption',
    'hotWaterBurningTimes',
    'totalPowerSupplyTime',
    'totalHotWaterBurningTime',
)

NEW_ENTITY_MAPPING = {
    'child_lock': 'childLock',
    'faucet_not_close': 'faucetNotCloseSign',
    'hot_water_useable': 'hotWaterUseableSign',
    'hot_water_burning_times': 'hotWaterBurningTimes',
    'total_power_supply_time': 'totalPowerSupplyTime',
    'total_hot_water_burning_time': 'totalHotWaterBurningTime',
}


def test_profile_registers_energy_and_diagnostic_entities(profile):
    sensor_keys = {config['key'] for config in profile['entities']['sensor']}
    assert set(NEW_ENTITY_MAPPING) <= sensor_keys

    for attribute, raw_key in NEW_ENTITY_MAPPING.items():
        assert profile['state_mapping'].get(attribute) == raw_key
        assert raw_key in profile['processors']
        assert entity_config(profile, 'sensor', attribute)['state_attribute'] == attribute

    energy_data_keys = profile['features']['energy_data_keys']
    assert set(ENERGY_DATA_KEYS) <= set(energy_data_keys)
    for raw_key in energy_data_keys:
        assert raw_key in profile['processors']


@pytest.mark.parametrize('key', [
    'child_lock',
    'faucet_not_close',
    'hot_water_useable',
    'hot_water_burning_times',
    'total_power_supply_time',
    'total_hot_water_burning_time',
])
def test_missing_diagnostic_and_energy_fields_stay_unknown(entity_modules, profile, key):
    coordinator = coordinator_for(profile, {})
    entity = entity_modules.sensor.RinnaiGenericSensor(
        coordinator, 'dev1', entity_config(profile, 'sensor', key)
    )
    entity._update_attributes()
    assert entity._attr_native_value is None
