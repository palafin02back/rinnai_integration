"""
Comprehensive tests for all device configurations.

Validates that each device JSON config:
  1. Is internally consistent (state_mapping keys match processors / energy_data_keys)
  2. Has correct processor chains for known raw values
  3. Declares the expected entity platforms for its device family
  4. Uses correct temperature encoding (hex2 vs hex4)
  5. Has complete climate transitions (boilers only)
"""
from __future__ import annotations

import json
import os
import pytest

# ── path setup ────────────────────────────────────────────────────────────────
import sys
_CORE = os.path.join(os.path.dirname(__file__), "..", "custom_components", "rinnai", "core")
sys.path.insert(0, _CORE)

from processor import process_value, process_data  # noqa: E402

DEVICES_DIR = os.path.join(
    os.path.dirname(__file__), "..", "custom_components", "rinnai", "devices"
)

# ── helpers ───────────────────────────────────────────────────────────────────

def load(device_type: str) -> dict:
    path = os.path.join(DEVICES_DIR, f"{device_type}.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


ALL_DEVICE_TYPES = [
    f[:-5] for f in os.listdir(DEVICES_DIR) if f.endswith(".json")
]

BOILER_TYPES   = ["0F06000C", "0F060016", "0F060G55"]
CLIMATE_BOILER_TYPES = ["0F06000C", "0F060G55"]
E_SERIES_TYPES = ["02720E86", "0272000E", "02720022", "02720010", "0272001C",
                   "02720E76", "02720E66", "0272000D"]
E_RELATIVE_TYPES = ["02720E86", "0272000E", "02720E76", "02720E66"]
E_ABSOLUTE_TYPES = ["02720022", "02720010", "0272001C", "0272000D"]
E_SERIES_GAS_ENTITY_TYPES = [
    device_type for device_type in E_SERIES_TYPES if device_type != "0272000D"
]
E32_TYPES      = ["02720E32"]
E_MASSAGE      = ["02720E86", "0272000E", "02720022", "02720010", "0272001C"]
E_CYCLE        = ["02720E86", "0272000E", "02720022"]
E_THICK_THIN   = ["02720010", "0272001C"]
SOFTENER_TYPES = ["0F070006"]
RTC626_TYPES   = ["0F090004"]
HEATPUMP_TYPES = ["0F090011", "0F090011A"]

CLIMATE_MODES  = ["standby", "normal", "energy_saving", "outdoor", "rapid"]


# ═════════════════════════════════════════════════════════════════════════════
# 1. JSON structure – every device
# ═════════════════════════════════════════════════════════════════════════════

class TestJsonStructure:
    """Every device JSON must have the required top-level keys."""

    @pytest.mark.parametrize("device_type", ALL_DEVICE_TYPES)
    def test_required_top_level_keys(self, device_type):
        d = load(device_type)
        for key in ("features", "processors", "state_mapping", "entities"):
            assert key in d, f"{device_type}: missing top-level key '{key}'"

    @pytest.mark.parametrize("device_type", ALL_DEVICE_TYPES)
    def test_heat_type_present(self, device_type):
        d = load(device_type)
        assert "heat_type" in d["features"], \
            f"{device_type}: features.heat_type missing"


    @pytest.mark.parametrize("device_type", ALL_DEVICE_TYPES)
    def test_entity_configs_have_key_and_name(self, device_type):
        d = load(device_type)
        for platform, configs in d["entities"].items():
            for cfg in configs:
                assert "key" in cfg, \
                    f"{device_type}/{platform}: entity config missing 'key'"
                assert "name" in cfg, \
                    f"{device_type}/{platform}: entity config missing 'name'"


# ═════════════════════════════════════════════════════════════════════════════
# 2. state_mapping ↔ processors/energy_data_keys consistency – every device
# ═════════════════════════════════════════════════════════════════════════════

class TestStateMappingConsistency:
    """
    Every raw key referenced by state_mapping must be reachable in raw_data,
    meaning it is either:
      - a key in processors (applied to device-info MQTT fields), OR
      - a key in energy_data_keys (extracted from stg/ MQTT energy push), OR
      - a non-processed field (operationMode, burningState, etc.)

    The critical class of bug: energy_data_keys says "gasUsed" but
    state_mapping points to "gasConsumption" → sensor always unknown.
    """

    # Fields that arrive directly from inf/ MQTT without being in processors
    # (device sends them pre-decoded as plain strings/numbers)
    _DIRECT_FIELDS = {
        # boiler / water heater common
        "operationMode", "burningState", "byteStr",
        "heatingReservationMode", "hotWaterReservationMode",
        "faultCode", "errorCode", "errorType",
        # E-series extras
        "massageMode", "cycleModeSetting", "temporaryCycleInsulationSetting",
        "cycleReservationSetting", "cycleReservationSetting1", "cycleReservationTimeSetting",
        "frozenState", "ecoHeatLoad",
        "pressurizationMode",
        # water softener
        "workMode", "saltLevel", "saltLow", "saltAlarm",
        "waterHardness", "regenCount", "outWaterFlow",
        "workStatus", "waterVelocity",
        # RTC-626 / heat pump
        "power", "powerStatus", "runningState", "onlineStatus",
        "thermalStatus", "hpUnitOperationMode", "hpUnitPower",
        "hpUnitConnect", "heatingReservationTime", "fanState",
        "heatingReservationSetting", "hotWaterReservationSetting",
        "rapidHeatingSetting", "operationStatus",
        "operMode", "roomTemperatureDisplay",
        # E89 bath injection
        "bathWaterInjectionSetting",
        # C66L direct mode fields (separate booleans instead of operationMode)
        "power", "summerWinter", "ecoMode", "outdoorMode",
        "rapidHeating", "heatingReservationMode", "hotWaterReservationMode",
        "heatingTiming", "roomTempControl", "rapidHotWater",
        "usuallyReservationSetting", "regenStartTime",
        # G58 intelligent temperature control fields read by the App.
        "autoAdjustTemperature", "autoAdjustTemperatureTopValue",
        "autoAdjustTemperatureBottomValue", "hpUnitWatching",
        # Synthetic fields injected by coordinator (not from MQTT/processors)
        "monthlyGasConsumption", "yearlyGasConsumption",
        "todayGasConsumption", "yesterdayGasConsumption",
    }

    @pytest.mark.parametrize("device_type", ALL_DEVICE_TYPES)
    def test_state_mapping_targets_are_reachable(self, device_type):
        d = load(device_type)
        processors    = set(d.get("processors", {}).keys())
        energy_keys   = set(d.get("features", {}).get("energy_data_keys", []))
        reachable     = processors | energy_keys | self._DIRECT_FIELDS

        for attr, raw_key in d["state_mapping"].items():
            assert raw_key in reachable, (
                f"{device_type}: state_mapping['{attr}'] → '{raw_key}' "
                f"is not in processors, energy_data_keys, or known direct fields"
            )

    @pytest.mark.parametrize("device_type", BOILER_TYPES)
    def test_boiler_energy_keys_match_processors(self, device_type):
        """For boilers, every energy_data_key must have a processor entry."""
        d = load(device_type)
        energy_keys = d["features"]["energy_data_keys"]
        processors  = d["processors"]
        for key in energy_keys:
            assert key in processors, (
                f"{device_type}: energy_data_key '{key}' has no processor "
                f"(sensor will display raw hex string)"
            )

    def test_q85_energy_keys_match_processors(self):
        """Q85 energy keys must match its own field names, not G56's."""
        d = load("0F060001")
        for key in d["features"]["energy_data_keys"]:
            assert key in d["processors"], (
                f"0F060001: energy_data_key '{key}' has no processor"
            )
        assert "gasConsumption" in d["features"]["energy_data_keys"], \
            "0F060001: gas sensor field must be persisted via energy store"

    @pytest.mark.parametrize("device_type", E_SERIES_TYPES)
    def test_e_series_gas_consumption_processor(self, device_type):
        """E-series gas field must be available to the energy pipeline."""
        d = load(device_type)
        energy_keys = d["features"]["energy_data_keys"]
        assert "gasConsumption" in energy_keys, \
            f"{device_type}: energy_data_keys missing 'gasConsumption'"
        assert "gasConsumption" in d["processors"], \
            f"{device_type}: processors missing 'gasConsumption'"

    @pytest.mark.parametrize("device_type", E_SERIES_GAS_ENTITY_TYPES)
    def test_e_series_gas_entity_mapping(self, device_type):
        """E-series models exposing a gas entity must map its processed field."""
        d = load(device_type)
        assert d["state_mapping"].get("gas_usage") == "gasConsumption", \
            f"{device_type}: state_mapping gas_usage should point to 'gasConsumption'"

    def test_e51_does_not_expose_gas_usage_entity(self):
        """E51 keeps gas data in the pipeline but intentionally has no gas entity."""
        d = load("0272000D")
        assert "gas_usage" not in d["state_mapping"]
        assert not any(
            sensor["key"] == "gas_usage"
            for sensor in d["entities"].get("sensor", [])
        )

    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_energy_keys_match_processors(self, device_type):
        """E32 uses gas consumption plus hot-water ignition count energy keys."""
        d = load(device_type)
        energy_keys = d["features"]["energy_data_keys"]
        assert "gasConsumption" in energy_keys
        assert "hotWaterBurningTimes" in energy_keys
        assert "gasConsumption" in d["processors"]
        assert "hotWaterBurningTimes" in d["processors"]
        assert d["state_mapping"].get("gas_usage") == "gasConsumption"
        assert d["state_mapping"].get("hot_water_burning_times") == "hotWaterBurningTimes"


# ═════════════════════════════════════════════════════════════════════════════
# 3. Processor chain correctness
# ═════════════════════════════════════════════════════════════════════════════

class TestProcessorChains:
    """Verify processor chains produce correct values for known raw inputs."""

    # ── Boiler G56/G58/G55 ───────────────────────────────────────────────────

    @pytest.mark.parametrize("device_type", CLIMATE_BOILER_TYPES)
    def test_boiler_hot_water_temp_hex2(self, device_type):
        """hotWaterTempSetting: hex2 "2A" → 42°C"""
        d = load(device_type)
        chain = d["processors"]["hotWaterTempSetting"]
        assert process_value("2A", chain) == 42

    @pytest.mark.parametrize("device_type", BOILER_TYPES)
    def test_boiler_gas_used_to_m3(self, device_type):
        """gasUsed: "00002710" (10000 dec) → 1.0 m³ (÷10000)"""
        d = load(device_type)
        chain = d["processors"]["gasUsed"]
        assert process_value("00002710", chain) == pytest.approx(1.0)

    @pytest.mark.parametrize("device_type", BOILER_TYPES)
    def test_boiler_supply_time_to_days(self, device_type):
        """supplyTime: "A87" (2695 dec hours) → ~112.3 days (÷24)"""
        d = load(device_type)
        chain = d["processors"]["supplyTime"]
        result = process_value("A87", chain)
        assert result == pytest.approx(2695 / 24, rel=1e-4)

    @pytest.mark.parametrize("device_type", BOILER_TYPES)
    def test_boiler_total_power_supply_time_to_days(self, device_type):
        """totalPowerSupplyTime: hours → days via ÷24"""
        d = load(device_type)
        chain = d["processors"]["totalPowerSupplyTime"]
        assert process_value("18", chain) == pytest.approx(24 / 24)  # 0x18=24h → 1 day

    @pytest.mark.parametrize("device_type", BOILER_TYPES)
    def test_boiler_burning_time_stays_hours(self, device_type):
        """totalHeatingBurningTime: no divide, stays in hours"""
        d = load(device_type)
        chain = d["processors"]["totalHeatingBurningTime"]
        # "07E6" = 2022 dec → 2022 h (no divide)
        assert process_value("7E6", chain) == 2022

    @pytest.mark.parametrize("device_type", CLIMATE_BOILER_TYPES)
    def test_boiler_heating_temp_nm(self, device_type):
        """heatingTempSettingNM: "38" → 56°C"""
        d = load(device_type)
        chain = d["processors"]["heatingTempSettingNM"]
        assert process_value("38", chain) == 56

    # ── E-series ─────────────────────────────────────────────────────────────

    @pytest.mark.parametrize(
        "device_type",
        [model for model in E_SERIES_TYPES if model not in {"02720E86", "0272000E"}],
    )
    def test_e_series_hot_water_temp_hex_to_int(self, device_type):
        """hotWaterTempSetting hex4_to_int: "2A00" → 42°C (E-series uses 4-byte hex)"""
        d = load(device_type)
        chain = d["processors"]["hotWaterTempSetting"]
        assert process_value("2A00", chain) == 42

    @pytest.mark.parametrize("device_type", E_SERIES_TYPES)
    def test_e_series_gas_consumption_to_m3(self, device_type):
        """gasConsumption: "00004E20" (20000 dec) → 2.0 m³"""
        d = load(device_type)
        chain = d["processors"]["gasConsumption"]
        assert process_value("00004E20", chain) == pytest.approx(2.0)

    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_hot_water_temp_hex2(self, device_type):
        """E32 hotWaterTempSetting uses hex_to_int: "28" -> 40C."""
        d = load(device_type)
        chain = d["processors"]["hotWaterTempSetting"]
        assert process_value("28", chain) == 40

    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_gas_consumption_to_m3(self, device_type):
        """E32 gasConsumption uses the same divide-by-10000 chain as E-series."""
        d = load(device_type)
        chain = d["processors"]["gasConsumption"]
        assert process_value("00004E20", chain) == pytest.approx(2.0)

    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_hot_water_burning_times(self, device_type):
        """E32 hotWaterBurningTimes is a hex counter."""
        d = load(device_type)
        chain = d["processors"]["hotWaterBurningTimes"]
        assert process_value("000036BC", chain) == 14012

    # ── RTC-626 温控器 ────────────────────────────────────────────────────────

    def test_rtc626_room_temp_setting(self):
        d = load("0F090004")
        chain = d["processors"]["roomTempSetting"]
        assert process_value("14", chain) == 20  # 0x14=20

    def test_rtc626_room_temperature_sensor(self):
        d = load("0F090004")
        chain = d["processors"]["roomTemperature"]
        assert process_value("16", chain) == 22

    # ── 热泵温控器 ────────────────────────────────────────────────────────────

    def test_heatpump_cold_temp_setting(self):
        d = load("0F090011A")
        chain = d["processors"]["hpUnitColdTempSetting"]
        assert process_value("18", chain) == 24

    def test_heatpump_hot_temp_setting(self):
        d = load("0F090011A")
        chain = d["processors"]["hpUnitHotTempSetting"]
        assert process_value("1C", chain) == 28


# ═════════════════════════════════════════════════════════════════════════════
# 4. Temperature encoding (hex2 vs hex4)
# ═════════════════════════════════════════════════════════════════════════════

class TestTemperatureEncoding:
    """
    Boiler water heater: no temp_format (defaults to hex2) → 40°C encodes as "28"
    E-series water heater: temp_format="hex4"               → 40°C encodes as "2800"
    """

    @pytest.mark.parametrize("device_type", CLIMATE_BOILER_TYPES)
    def test_boiler_water_heater_uses_hex2(self, device_type):
        d = load(device_type)
        wh = d["entities"]["water_heater"][0]
        fmt = wh.get("temp_format", "hex2")
        assert fmt == "hex2", \
            f"{device_type}: water_heater should use hex2, got '{fmt}'"

    @pytest.mark.parametrize("device_type", E_ABSOLUTE_TYPES)
    def test_e_series_water_heater_uses_hex4(self, device_type):
        d = load(device_type)
        wh = d["entities"]["water_heater"][0]
        assert wh.get("temp_format") == "hex4", \
            f"{device_type}: water_heater should declare temp_format=hex4"

    @pytest.mark.parametrize("device_type", ["02720E86", "0272000E"])
    def test_e86_e88_water_heater_uses_relative_temperature_control(self, device_type):
        d = load(device_type)
        wh = d["entities"]["water_heater"][0]
        assert wh.get("temp_format", "hex2") != "hex4"
        control = wh["relative_temperature_control"]
        assert control["command_key"] == "hotWaterTempOperate"
        assert control["increase"] == "01"
        assert control["decrease"] == "00"

    @pytest.mark.parametrize("device_type", E_RELATIVE_TYPES)
    def test_legacy_e_series_uses_relative_temperature_commands(self, device_type):
        wh = load(device_type)["entities"]["water_heater"][0]
        control = wh["relative_temperature_control"]
        assert "command_topic" not in wh
        assert control["command_key"] == "hotWaterTempOperate"
        assert (control["increase"], control["decrease"]) == ("01", "00")

    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_water_heater_does_not_use_hex4(self, device_type):
        d = load(device_type)
        wh = d["entities"]["water_heater"][0]
        assert wh.get("temp_format", "hex2") != "hex4"
        assert "relative_temperature_control" in wh
        assert wh["name"] == "设定温度"
        assert wh["operation_mode"] == "热水"
        assert wh["changing_operation_template"] == "正在更改至{temperature}℃"
        assert wh["temperature_notice_attribute"] == "温度提示"
        control = wh["relative_temperature_control"]
        assert control["step_delay_seconds"] > 0
        assert control["refresh_retries"] > 1
        assert control["adjust_unsupported_temperature"] is True
        assert control["unsupported_temperature_template"] == "不支持{requested}℃，已切换至最近支持的{temperature}℃"

    def test_hex2_encoding_40c(self):
        """40°C → hex2 → "28" (2-char)"""
        t = 40
        encoded = hex(t)[2:].upper().zfill(2)
        assert encoded == "28"
        assert len(encoded) == 2

    def test_hex4_encoding_40c(self):
        """40°C → hex4 → "2800" (4-char with trailing 00)"""
        t = 40
        encoded = hex(t)[2:].upper().zfill(2) + "00"
        assert encoded == "2800"
        assert len(encoded) == 4

    def test_hex2_min_max_boiler_water(self):
        """Boiler water heater range 35-65°C → hex2"""
        assert hex(35)[2:].upper().zfill(2) == "23"
        assert hex(65)[2:].upper().zfill(2) == "41"

    def test_hex2_min_max_boiler_heating(self):
        """Boiler heating range 35-85°C → hex2"""
        assert hex(35)[2:].upper().zfill(2) == "23"
        assert hex(85)[2:].upper().zfill(2) == "55"


# ═════════════════════════════════════════════════════════════════════════════
# 5. Entity platform completeness
# ═════════════════════════════════════════════════════════════════════════════

class TestEntityPlatforms:
    """Each device family must declare the correct set of entity platforms."""

    @pytest.mark.parametrize("device_type", CLIMATE_BOILER_TYPES)
    def test_boiler_has_all_platforms(self, device_type):
        d = load(device_type)
        entities = d["entities"]
        for p in ("water_heater", "climate", "sensor", "switch"):
            assert p in entities, f"{device_type}: missing platform '{p}'"

    def test_g58_has_protocol_specific_platforms(self):
        entities = load("0F060016")["entities"]
        for platform in (
            "water_heater", "number", "sensor", "switch", "select", "text", "button"
        ):
            assert platform in entities
        assert "climate" not in entities

    @pytest.mark.parametrize("device_type", E_SERIES_TYPES)
    def test_e_series_has_water_heater_and_sensor(self, device_type):
        d = load(device_type)
        for p in ("water_heater", "sensor"):
            assert p in d["entities"], f"{device_type}: missing platform '{p}'"

    @pytest.mark.parametrize("device_type", E_SERIES_TYPES)
    def test_e_series_no_climate(self, device_type):
        d = load(device_type)
        assert "climate" not in d["entities"], \
            f"{device_type}: E-series should NOT have climate platform"

    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_has_expected_platforms(self, device_type):
        d = load(device_type)
        entities = d["entities"]
        for platform in ("water_heater", "sensor", "switch", "select", "text"):
            assert platform in entities, f"{device_type}: missing platform '{platform}'"
        assert "climate" not in entities

    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_has_required_entities(self, device_type):
        d = load(device_type)
        switches = {s["key"]: s for s in d["entities"].get("switch", [])}
        selects = {s["key"]: s for s in d["entities"].get("select", [])}
        sensors = {s["key"]: s for s in d["entities"].get("sensor", [])}

        assert "power" in switches
        assert "cycle_insulation" in switches
        assert "hot_water_reservation_switch" in switches
        assert "operation_mode" in selects
        assert "cycle_mode" in selects
        for key in (
            "hot_water_temp",
            "burning_state",
            "gas_usage",
            "hot_water_burning_times",
            "fault_code",
            "child_lock",
            "faucet_not_close",
            "hot_water_useable",
            "hot_water_reservation",
        ):
            assert key in sensors
        assert "operation_mode" not in sensors
        assert "error_code" not in sensors
        assert sensors["fault_code"]["fallback_state_attribute"] == "error_code"
        assert "00" in sensors["fault_code"]["fallback_when"]
        assert sensors["hot_water_useable"]["name"] == "热水供应中"
        assert sensors["hot_water_useable"]["value_map"] == {"0": "否", "1": "是"}
        assert sensors["faucet_not_close"]["name"] == "水流状态"
        assert sensors["faucet_not_close"]["value_map"] == {"0": "关", "1": "开"}
        assert sensors["gas_usage"]["name"] == "总计燃气用量"
        assert sensors["hot_water_burning_times"]["name"] == "总计点火次数"

    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_diagnostic_sensor_order(self, device_type):
        d = load(device_type)
        sensor_keys = [
            s["key"]
            for s in d["entities"]["sensor"]
            if s.get("entity_category") == "diagnostic"
        ]

        assert sensor_keys == [
            "burning_state",
            "hot_water_useable",
            "fault_code",
            "child_lock",
            "faucet_not_close",
            "today_gas_consumption",
            "monthly_gas_consumption",
            "yearly_gas_consumption",
            "gas_usage",
            "hot_water_burning_times",
            "yesterday_gas_consumption",
        ]
    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_control_entity_names_and_order(self, device_type):
        d = load(device_type)

        assert [s["key"] for s in d["entities"]["switch"]] == [
            "power",
            "cycle_insulation",
            "hot_water_reservation_switch",
        ]
        assert d["entities"]["water_heater"][0]["name"] == "设定温度"
        switches = {s["key"]: s for s in d["entities"]["switch"]}
        assert switches["power"]["name"] == "电源"
        assert switches["cycle_insulation"]["name"] == "一键循环(1h)"
        assert switches["hot_water_reservation_switch"]["name"] == "循环预约"
        assert d["entities"]["text"][0]["name"] == "循环预约设置"
        assert [s["key"] for s in d["entities"]["select"]] == [
            "cycle_mode",
            "operation_mode",
        ]

    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_schedule_config_uses_single_mode(self, device_type):
        d = load(device_type)
        assert d["schedule_config"]["total_length"] == 34
        assert d["schedule_config"]["status_byte_index"] == 0
        assert d["schedule_config"]["data_start_byte_index"] == 2
        assert d["schedule_config"]["bytes_per_mode"] == 3
        assert d["schedule_config"]["mode_count"] == 1

    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_switch_command_values(self, device_type):
        d = load(device_type)
        switches = {s["key"]: s for s in d["entities"]["switch"]}

        power = switches["power"]
        assert power["command_key"] == "power"
        assert power["command_on"] == "01"
        assert power["command_off"] == "00"
        assert power["state_attribute"] == "operation_mode"
        assert power["on_values"] == [
            "E0",
            "A0",
            "80",
            "C1",
            "81",
            "C0",
            "90",
            "D0",
        ]
        assert power["off_values"] == ["20"]

        cycle_insulation = switches["cycle_insulation"]
        assert cycle_insulation["command_key"] == "temporaryCycleInsulationSetting"
        assert cycle_insulation["command_on"] == "01"
        assert cycle_insulation["command_off"] == "00"
        assert cycle_insulation["on_values"] == ["1", "01"]
        assert cycle_insulation["off_values"] == ["0", "00"]

    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_burning_state_maps_standby_codes(self, device_type):
        d = load(device_type)
        sensors = {s["key"]: s for s in d["entities"]["sensor"]}
        assert sensors["burning_state"]["value_map"]["0"] == "待机"
        assert sensors["burning_state"]["value_map"]["1"] == "待机"
        assert sensors["burning_state"]["value_map"]["30"] == "待机"

    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_operation_mode_select_is_localized_without_off(self, device_type):
        d = load(device_type)
        selects = {s["key"]: s for s in d["entities"]["select"]}
        operation_mode = selects["operation_mode"]

        assert operation_mode["name"] == "运行模式"
        assert operation_mode["options_map"] == {
            "普通": "E0",
            "厨房": "C1",
            "淋浴": "90",
        }
        assert operation_mode["value_aliases"] == {
            "普通": ["A0", "E0", "80"],
            "厨房": ["81", "C0"],
            "淋浴": ["90", "D0"],
        }
        assert "Off" not in operation_mode["options_map"]
        assert "关机" not in operation_mode["options_map"]
        assert operation_mode["option_commands"]["普通"] == {"regularMode": "01"}
        assert operation_mode["option_commands"]["厨房"] == {"kitchenMode": "01"}
        assert operation_mode["option_commands"]["淋浴"] == {"showerMode": "01"}

        allowed_temps = d["entities"]["water_heater"][0][
            "relative_temperature_control"
        ]["allowed_temps_by_mode"]
        assert allowed_temps["80"] == allowed_temps["E0"] == allowed_temps["A0"]
        assert allowed_temps["C0"] == allowed_temps["C1"] == allowed_temps["81"]
        assert allowed_temps["D0"] == allowed_temps["90"]

    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_cycle_mode_select_writes_hex_values(self, device_type):
        d = load(device_type)
        selects = {s["key"]: s for s in d["entities"]["select"]}
        cycle_mode = selects["cycle_mode"]
        assert cycle_mode["options_map"] == {
            "标准": "00",
            "节能": "01",
            "舒适": "02",
        }
        assert cycle_mode["value_aliases"] == {
            "标准": ["0"],
            "节能": ["1"],
            "舒适": ["2"],
        }
        assert "option_commands" not in cycle_mode

    @pytest.mark.parametrize("device_type", E32_TYPES)
    def test_e32_reservation_entities_have_notes(self, device_type):
        d = load(device_type)
        sensors = {s["key"]: s for s in d["entities"]["sensor"]}
        texts = {t["key"]: t for t in d["entities"]["text"]}

        reservation = sensors["hot_water_reservation"]
        assert reservation["name"] == "热水预约状态"
        assert reservation["on_label"] == "开启"
        assert reservation["off_label"] == "关闭"
        assert "说明" in reservation["extra_state_attributes"]

        schedule = texts["schedule_mode_1"]
        assert schedule["name"] == "循环预约设置"
        assert "说明" in schedule["extra_state_attributes"]
        assert "格式" in schedule["extra_state_attributes"]

    @pytest.mark.parametrize("device_type", E_MASSAGE)
    def test_e_massage_has_massage_switch(self, device_type):
        d = load(device_type)
        switches = d["entities"].get("switch", [])
        keys = [s["key"] for s in switches]
        assert "massage_mode" in keys, \
            f"{device_type}: missing massage_mode switch"

    @pytest.mark.parametrize("device_type", E_CYCLE)
    def test_e_cycle_has_cycle_insulation_switch(self, device_type):
        d = load(device_type)
        switches = d["entities"].get("switch", [])
        keys = [s["key"] for s in switches]
        assert "cycle_insulation" in keys, \
            f"{device_type}: missing cycle_insulation switch"

    @pytest.mark.parametrize("device_type", E_THICK_THIN)
    def test_e_thick_thin_has_operation_mode_select(self, device_type):
        """E65/E75 must have a select for 浓薄水 (thick/thin water) mode."""
        d = load(device_type)
        selects = d["entities"].get("select", [])
        keys = [s["key"] for s in selects]
        assert "operation_mode" in keys, \
            f"{device_type}: missing operation_mode select (thick/thin water)"

    def test_e89_min_temp_is_32(self):
        """E89 (bath injection) has higher minimum temperature."""
        d = load("02720022")
        wh = d["entities"]["water_heater"][0]
        assert wh["min_temp"] == 32, "E89 water_heater min_temp should be 32°C"

    def test_e51_uses_observed_dynamic_temperature_bounds(self):
        """E51 reports the water-heater settable range in the J00 payload."""
        d = load("0272000D")
        wh = d["entities"]["water_heater"][0]
        assert wh["min_temp_attribute"] == "temp_setting_lower"
        assert wh["max_temp_attribute"] == "temp_setting_upper"

    def test_e51_eco_heat_load_is_command_select(self):
        """E51 energy-saving level is user-selectable, not a read-only sensor."""
        d = load("0272000D")
        sensors = {s["key"]: s for s in d["entities"]["sensor"]}
        selects = {s["key"]: s for s in d["entities"]["select"]}

        assert "eco_heat_load" not in sensors
        eco_heat_load = selects["eco_heat_load"]
        assert eco_heat_load["command_key"] == "ecoHeatLoad"
        assert eco_heat_load["state_attribute"] == "eco_heat_load"
        assert eco_heat_load["options_map"] == {
            "一般节能": "5a",
            "标准节能": "50",
            "强力节能": "46",
        }

    def test_softener_force_regen_is_stateless_button(self):
        d = load("0F070006")
        buttons = d["entities"].get("button", [])
        assert buttons == [
            {
                "key": "force_regen",
                "name": "立即再生",
                "type": "command_button",
                "command_key": "forceRegen",
                "command_value": "01",
            }
        ]

    def test_softener_has_required_sensors(self):
        d = load("0F070006")
        sensors = d["entities"].get("sensor", [])
        keys = [s["key"] for s in sensors]
        for expected in ("salt_level", "water_hardness", "fault_code"):
            assert expected in keys, f"0F070006: missing sensor '{expected}'"

    def test_rtc626_has_power_switch_and_number(self):
        d = load("0F090004")
        assert "switch" in d["entities"]
        assert "number" in d["entities"]
        num_keys = [n["key"] for n in d["entities"]["number"]]
        assert "room_temp_setpoint" in num_keys

    def test_heatpump_parent_and_child_entities_are_separated(self):
        parent = load("0F090011")["entities"]
        child = load("0F090011A")["entities"]
        assert {item["key"] for item in parent["number"]} == {
            "heating_temp_setpoint"
        }
        assert {item["key"] for item in child["number"]} == {
            "hp_unit_cold_temp_setpoint",
            "hp_unit_hot_temp_setpoint",
        }
        assert "hp_unit_operation_mode" in {
            item["key"] for item in child["select"]
        }
        assert not any(
            item["key"].startswith("hp_unit")
            for configs in parent.values()
            for item in configs
        )


class TestApkProtocolAlignment:
    """Device-family contracts recovered from the official Android app."""

    def test_known_working_device_paths_remain_compatible(self):
        g56 = load("0F06000C")
        e32 = load("02720E32")
        e51 = load("0272000D")

        assert g56["features"]["heat_type"] == "G56_HEAT_OVEN"
        assert e32["entities"]["water_heater"][0][
            "relative_temperature_control"
        ]["command_key"] == "hotWaterTempOperate"
        assert e51["entities"]["water_heater"][0]["command_topic"] == (
            "hotWaterTempSetting"
        )
        assert e51["entities"]["water_heater"][0]["temp_format"] == "hex4"

    def test_q85_exposes_heating_and_hot_water_schedule_channels(self):
        config = load("0F060001")
        channels = config["schedule_channels"]
        assert channels["heating"]["get_type"] == "Q85_HEAT_OVEN"
        assert channels["hot_water"]["get_type"] == "Q85_HOT_WATER"
        assert channels["heating"]["state_key"] == "heatingReservationMode"
        assert channels["hot_water"]["state_key"] == "hotWaterReservationMode"

    def test_c66l_uses_app_schedule_type_names(self):
        config = load("0F060002")
        assert config["features"]["heat_type"] == "C66_HEAT_OVEN"
        assert config["schedule_channels"]["heating"]["save_type"] == (
            "C66_HEAT_OVEN"
        )
        assert config["schedule_channels"]["hot_water"]["save_type"] == (
            "C66_HOT_WATER"
        )

    def test_g58_uses_combined_temperatures_and_split_schedule_saves(self):
        config = load("0F060016")
        water_heater = config["entities"]["water_heater"][0]
        heating_number = config["entities"]["number"][0]
        channels = config["schedule_channels"]

        assert water_heater["command_topic"] == "tempSetting"
        assert water_heater["combined_temperature_position"] == "hot_water"
        assert heating_number["command_key"] == "tempSetting"
        assert heating_number["combined_temperature_position"] == "heating"
        assert {channel["get_type"] for channel in channels.values()} == {"0"}
        assert channels["heating"]["save_type"] == "1"
        assert channels["hot_water"]["save_type"] == "2"
        switches = {item["key"]: item for item in config["entities"]["switch"]}
        reservation_rules = switches["heating_reservation"]["command_on_rules"]
        assert reservation_rules[0]["command"] == {"operationMode": "00"}
        assert reservation_rules[1]["command"] == {"rapidHeatingSetting": "00"}
        assert switches["heating_reservation"]["state_attribute"] == (
            "heating_reservation_setting"
        )
        rapid = next(
            item
            for item in config["entities"]["select"]
            if item["key"] == "rapid_heating"
        )
        assert rapid["command_key"] == "rapidHeatingSetting"
        assert rapid["option_command_rules"]["快速"][0]["command"] == {
            "operationMode": "00"
        }

    def test_g55_uses_action_toggles_without_unverified_schedule_api(self):
        config = load("0F060G55")
        switches = {item["key"]: item for item in config["entities"]["switch"]}
        assert "get_schedule" not in config["supported_requests"]
        assert "save_schedule" not in config["supported_requests"]
        assert "schedule_config" not in config
        for key, command_key in {
            "heating_timing": "heatingTiming",
            "room_temp_control": "roomTempControl",
            "rapid_hot_water": "rapidHotWater",
        }.items():
            switch = switches[key]
            assert switch["command_key"] == command_key
            assert switch["command_on"] == switch["command_off"] == "31"
            assert (switch["optimistic_on"], switch["optimistic_off"]) == (
                "31",
                "30",
            )

    @pytest.mark.parametrize("device_type", ["02720E66", "02720E76"])
    def test_legacy_e_modes_use_action_command_keys(self, device_type):
        config = load(device_type)
        mode = next(
            item
            for item in config["entities"]["select"]
            if item["key"] == "operation_mode"
        )
        assert mode["option_commands"]["普通"] == {"regularMode": "01"}
        assert mode["option_commands"]["厨房"] == {"kitchenMode": "01"}
        assert mode["option_commands"]["淋浴"] == {"showerMode": "01"}
        if device_type in {"02720E76", "02720E66"}:
            assert mode["option_commands"]["低温"] == {"lowTempMode": "01"}

    def test_v2_e_models_use_the_app_schedule_save_types(self):
        assert load("02720010")["features"]["heat_type"] == "E51_HOT_WATER"
        assert load("02720022")["features"]["heat_type"] == "E51_HOT_WATER"
        assert load("0272001C")["features"]["heat_type"] == "1"

    def test_softener_regeneration_time_is_writable(self):
        config = load("0F070006")
        text = config["entities"]["text"][0]
        assert config["state_mapping"]["regen_start_time"] == "regenStartTime"
        assert text["command_type"] == "time_hex_pair"
        assert text["command_key"] == "regenStartTime"


# ═════════════════════════════════════════════════════════════════════════════
# 6. Climate transitions completeness (boilers)
# ═════════════════════════════════════════════════════════════════════════════

class TestClimateTransitions:
    """All N×(N-1) mode transitions must be defined for boiler climate entities."""

    @pytest.mark.parametrize("device_type", CLIMATE_BOILER_TYPES)
    def test_all_transitions_present(self, device_type):
        d = load(device_type)
        climate = d["entities"]["climate"][0]
        transitions = climate["transitions"]
        mode_keys = [m for m in climate["modes"] if m != "standby"]
        all_modes = ["standby"] + mode_keys

        missing = []
        for src in all_modes:
            for dst in all_modes:
                if src != dst:
                    key = f"{src}_to_{dst}"
                    if key not in transitions:
                        missing.append(key)

        assert not missing, \
            f"{device_type}: missing transitions: {missing}"

    @pytest.mark.parametrize("device_type", CLIMATE_BOILER_TYPES)
    def test_standby_to_normal_uses_summer_winter(self, device_type):
        """Turning on heating always starts with summerWinter command."""
        d = load(device_type)
        climate = d["entities"]["climate"][0]
        steps = climate["transitions"]["standby_to_normal"]
        cmds = [s["cmd"] for s in steps]
        assert "summerWinter" in cmds, \
            f"{device_type}: standby_to_normal must include summerWinter command"

    @pytest.mark.parametrize("device_type", CLIMATE_BOILER_TYPES)
    def test_any_to_standby_uses_summer_winter(self, device_type):
        """All →standby transitions use summerWinter (toggle off)."""
        d = load(device_type)
        climate = d["entities"]["climate"][0]
        for src in ("normal", "energy_saving", "outdoor", "rapid"):
            key = f"{src}_to_standby"
            steps = climate["transitions"][key]
            cmds = [s["cmd"] for s in steps]
            assert "summerWinter" in cmds, \
                f"{device_type}: {key} must include summerWinter command"

    @pytest.mark.parametrize("device_type", CLIMATE_BOILER_TYPES)
    def test_mode_codes_cover_all_modes(self, device_type):
        """mode_codes must include entries for all 5 modes."""
        d = load(device_type)
        climate = d["entities"]["climate"][0]
        mode_codes = climate["mode_codes"]
        for mode in CLIMATE_MODES:
            assert mode in mode_codes, \
                f"{device_type}: mode_codes missing '{mode}'"
            assert len(mode_codes[mode]) > 0, \
                f"{device_type}: mode_codes['{mode}'] is empty"

    @pytest.mark.parametrize("device_type", CLIMATE_BOILER_TYPES)
    def test_boiler_climate_fallback_temp_attribute(self, device_type):
        """The standby-mode fallback temperature attribute is config-driven."""
        d = load(device_type)
        climate = d["entities"]["climate"][0]
        assert climate["defaults"]["fallback_temp_attribute"] == "heating_temp_nm"

    @pytest.mark.parametrize("device_type", CLIMATE_BOILER_TYPES)
    def test_temp_settings_for_normal_and_energy_saving(self, device_type):
        """normal and energy_saving modes must have read/write temp settings."""
        d = load(device_type)
        climate = d["entities"]["climate"][0]
        ts = climate["temp_settings"]
        for mode in ("normal", "energy_saving"):
            assert mode in ts, f"{device_type}: temp_settings missing '{mode}'"
            assert "read" in ts[mode], \
                f"{device_type}: temp_settings['{mode}'] missing 'read'"
            assert "write" in ts[mode], \
                f"{device_type}: temp_settings['{mode}'] missing 'write'"

    @pytest.mark.parametrize("device_type", CLIMATE_BOILER_TYPES)
    def test_outdoor_and_rapid_have_fixed_temps(self, device_type):
        """outdoor and rapid modes have fixed temperatures (no adjustable setpoint)."""
        d = load(device_type)
        climate = d["entities"]["climate"][0]
        ts = climate["temp_settings"]
        for mode in ("outdoor", "rapid"):
            assert "fixed" in ts.get(mode, {}), \
                f"{device_type}: temp_settings['{mode}'] should have 'fixed' temp"


# ═════════════════════════════════════════════════════════════════════════════
# 7. process_data pipeline integration (end-to-end state simulation)
# ═════════════════════════════════════════════════════════════════════════════

class TestEndToEndStatePipeline:
    """Simulate a full MQTT inf/ payload going through process_data."""

    def test_g56_full_inf_payload(self):
        """G56: full device state MQTT payload → correct processed values."""
        d = load("0F06000C")
        raw = {
            "hotWaterTempSetting":   "2A",   # 42°C
            "heatingTempSettingNM":  "38",   # 56°C
            "heatingTempSettingHES": "37",   # 55°C
            "operationMode":         "3",    # normal heating
            "burningState":          "30",   # standby
        }
        result = process_data(raw, d["processors"])
        assert result["hotWaterTempSetting"]   == 42
        assert result["heatingTempSettingNM"]  == 56
        assert result["heatingTempSettingHES"] == 55
        assert result["operationMode"]         == "3"   # not in processors, unchanged

    def test_g56_energy_stg_payload(self):
        """G56: stg/ energy push → gas m³ and time in days."""
        d = load("0F06000C")
        # energy data extracted from egy[] array by _process_energy_data
        raw = {
            "gasUsed":                "00002710",  # 10000 dec → 1.0 m³
            "supplyTime":             "A87",        # 2695 dec hours → ~112.3 d
            "totalPowerSupplyTime":   "A87",        # same
            "totalHeatingBurningTime":"7E6",        # 2022 dec hours (no divide)
            "heatingBurningTimes":    "71",         # 113 dec
        }
        result = process_data(raw, d["processors"])
        assert result["gasUsed"] == pytest.approx(1.0)
        assert result["supplyTime"] == pytest.approx(2695 / 24, rel=1e-4)
        assert result["totalPowerSupplyTime"] == pytest.approx(2695 / 24, rel=1e-4)
        assert result["totalHeatingBurningTime"] == 2022  # unchanged, hours
        assert result["heatingBurningTimes"] == 113       # no multiply, raw count

    def test_e86_full_inf_payload(self):
        """E86: water heater temp with hex_to_int ("29" → 41°C)."""
        d = load("02720E86")
        raw = {
            "hotWaterTempSetting": "29",        # 41°C in 1-byte hex format
            "gasConsumption":      "00004E20",  # 20000 dec → 2.0 m³
            "burningState":        "0",
        }
        result = process_data(raw, d["processors"])
        assert result["hotWaterTempSetting"] == 41
        assert result["gasConsumption"] == pytest.approx(2.0)

    def test_e51_observed_full_inf_payload(self):
        """E51: observed J00 payload fields and hex4 temperature limits."""
        d = load("0272000D")
        raw = {
            "burningState": "0",
            "errorCode": "0",
            "errorType": "0",
            "hotWaterTempSetting": "3200",
            "tempSettingUpper": "3c00",
            "tempSettinglower": "2300",
            "frozenState": "30",
            "power": "31",
            "ecoMode": "30",
            "ecoHeatLoad": "46",
            "temporaryCycleInsulationSetting": "30",
            "cycleModeSetting": "1",
            "pressurizationMode": "30",
            "operationMode": "0",
        }
        result = process_data(raw, d["processors"])
        assert result["hotWaterTempSetting"] == 50
        assert result["tempSettingUpper"] == 60
        assert result["tempSettinglower"] == 35
        assert result["burningState"] == "0"
        assert result["power"] == "31"
        assert result["ecoMode"] == "30"
        assert result["ecoHeatLoad"] == "46"
        assert result["temporaryCycleInsulationSetting"] == "30"
        assert result["cycleModeSetting"] == "1"
        assert result["pressurizationMode"] == "30"
        assert result["operationMode"] == "0"

    def test_e32_full_payload(self):
        """E32: hex2 temp, cycle fields, diagnostics, and energy fields."""
        d = load("02720E32")
        raw = {
            "hotWaterTempSetting": "28",
            "cycleModeSetting": "02",
            "temporaryCycleInsulationSetting": "01",
            "childLock": "01",
            "faucetNotCloseSign": "00",
            "hotWaterUseableSign": "01",
            "gasConsumption": "00004E20",
            "hotWaterBurningTimes": "000036BC",
            "operationMode": "E0",
            "burningState": "0",
        }
        result = process_data(raw, d["processors"])
        assert result["hotWaterTempSetting"] == 40
        assert result["cycleModeSetting"] == "02"
        assert result["temporaryCycleInsulationSetting"] == "01"
        assert result["childLock"] == 1
        assert result["faucetNotCloseSign"] == 0
        assert result["hotWaterUseableSign"] == 1
        assert result["gasConsumption"] == pytest.approx(2.0)
        assert result["hotWaterBurningTimes"] == 14012
        assert result["operationMode"] == "E0"
        assert result["burningState"] == "0"

    def test_rtc626_payload(self):
        """RTC-626: room temperature and setpoint processing."""
        d = load("0F090004")
        raw = {
            "roomTemperature":  "15",  # 21°C
            "roomTempSetting":  "16",  # 22°C
        }
        result = process_data(raw, d["processors"])
        assert result["roomTemperature"] == 21
        assert result["roomTempSetting"]  == 22

    def test_heatpump_thermostat_payload(self):
        """Thermostat temperatures use a whole byte plus a tenths byte."""
        d = load("0F090011")
        raw = {
            "heatingTempSetting": "1405",
            "roomTemperature": "1500",
        }
        result = process_data(raw, d["processors"])
        assert result["heatingTempSetting"] == 20.5
        assert result["roomTemperature"] == 21.0

    def test_heatpump_main_unit_payload(self):
        d = load("0F090011A")
        raw = {"hpUnitColdTempSetting": "1A", "hpUnitHotTempSetting": "1E"}
        result = process_data(raw, d["processors"])
        assert result["hpUnitColdTempSetting"] == 26
        assert result["hpUnitHotTempSetting"] == 30


# ═════════════════════════════════════════════════════════════════════════════
# 8. Water heater temperature range validation
# ═════════════════════════════════════════════════════════════════════════════

class TestWaterHeaterTempRanges:

    EXPECTED_RANGES = {
        "0F06000C": (35, 65),  # G56 boiler DHW
        "0F060016": (35, 60),  # G58 fallback without hotWaterTempBound
        "0F060G55": (35, 65),
        "02720E86": (32, 60),  # E86/E88 legacy App limits
        "0272000E": (32, 60),  # E88 shadow protocol
        "02720022": (32, 65),  # E89 – bath injection, higher minimum
        "02720010": (35, 65),  # E65
        "0272001C": (35, 65),  # E75
        "02720E76": (35, 65),  # E76
        "02720E66": (35, 65),  # E66
        "0272000D": (35, 60),  # E51 basic
        "02720E32": (35, 60),  # E32 relative temperature control
    }

    @pytest.mark.parametrize("device_type,expected", EXPECTED_RANGES.items())
    def test_water_heater_temp_range(self, device_type, expected):
        d = load(device_type)
        wh = d["entities"]["water_heater"][0]
        assert wh["min_temp"] == expected[0], \
            f"{device_type}: min_temp {wh['min_temp']} != {expected[0]}"
        assert wh["max_temp"] == expected[1], \
            f"{device_type}: max_temp {wh['max_temp']} != {expected[1]}"
