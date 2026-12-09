"""Data processor for Rinnai integration."""
from __future__ import annotations

import logging
from typing import Any, Callable

_LOGGER = logging.getLogger(__name__)

PROCESSORS: dict[str, Callable] = {}

def processor(func, name: str = None):
    if not name:
        name = func.__name__
    if name in PROCESSORS:
        raise Exception("processor with name " + name + " is already defined.")
    PROCESSORS[name] = func
    return func

@processor
def hex_to_int(value: Any, *args) -> int:
    """Convert hex string to integer."""
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        if not value:
            return 0
        try:
            return int(value, 16)
        except ValueError:
            _LOGGER.warning("Failed to convert hex value: %s", value)
            return 0
    return 0

@processor
def hex4_to_int(value: Any, *args) -> int:
    """Convert hex string to integer."""
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        if len(value) >= 4:
            try:
                return int(value[:-2], 16)
            except ValueError:
                pass
    _LOGGER.warning("Failed to convert hex4 value: %s", value)
    return 0


@processor
def hex_byte_or_padded_temperature(value: Any, *args) -> int:
    """Read a legacy E-series setpoint from a byte or a padded report."""
    if isinstance(value, str) and len(value) <= 2:
        return hex_to_int(value)
    return hex4_to_int(value)


@processor
def signed_tenths_temperature(value: Any, *args) -> float | None:
    """Decode a heat-pump return temperature in signed 16-bit tenths."""
    if isinstance(value, str):
        if not 1 <= len(value) <= 4 or any(c not in "0123456789abcdefABCDEF" for c in value):
            return None
        value = int(value, 16)
    if type(value) is not int or not -32768 <= value <= 65535:
        return None
    if value >= 32768:
        value -= 65536
    return value / 10


@processor
def hex_fraction_to_float(value: Any, *args) -> float:
    """Decode a two-byte temperature whose second byte stores tenths."""
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and len(value) == 4:
        try:
            whole = int(value[:2], 16)
            tenths = int(value[2:], 16)
            if 0 <= tenths <= 9:
                return whole + tenths / 10
        except ValueError:
            pass
    _LOGGER.warning("Failed to convert fractional hex value: %s", value)
    return 0.0

@processor
def reported_fractional_setpoint(value: Any, lower: float, upper: float) -> float | None:
    """Read the degrees/tenths report without substituting a default."""
    if (
        not isinstance(value, str)
        or len(value) not in (2, 4)
        or any(digit not in "0123456789abcdefABCDEF" for digit in value)
    ):
        return None
    whole = int(value[:2], 16)
    tenths = int(value[2:], 16) if len(value) == 4 else 0
    temperature = whole + tenths / 10
    return temperature if tenths <= 9 and lower <= temperature <= upper else None


@processor
def reported_hex_minutes(value: Any, options: list[int]) -> int | None:
    """Read an unsigned hexadecimal duration, not a countdown."""
    if not isinstance(value, str) or not 1 <= len(value) <= 2:
        return None
    if any(digit not in "0123456789abcdefABCDEF" for digit in value):
        return None
    minutes = int(value, 16)
    return minutes if minutes in options else None


@processor
def gc67r_cycle_setting(value: Any) -> str | None:
    """Recognize only the cycle states used by the GC67r model."""
    if not isinstance(value, str):
        return None
    return {"30": "Off", "31": "On"}.get(value)


@processor
def multiply(value: Any, factor: float | int) -> float | int:
    """Multiply value by factor."""
    try:
        result = float(value) * float(factor)
        # Return int if the result is effectively an integer
        if result.is_integer():
            return int(result)
        return result
    except (ValueError, TypeError):
        return 0

@processor
def divide(value: Any, factor: float | int) -> float:
    """Divide value by factor."""
    try:
        if float(factor) == 0:
            return 0.0
        return float(value) / float(factor)
    except (ValueError, TypeError):
        return 0.0

@processor
def to_type(value: Any, target_type: str) -> Any:
    """Convert value to target type."""
    try:
        if target_type == "int":
            return int(float(value))
        elif target_type == "float":
            return float(value)
        elif target_type == "str":
            return str(value)
    except (ValueError, TypeError):
        pass
    return value

def process_value(value: Any, processor_configs: list[dict[str, Any] | str]) -> Any:
    """
    Process a single value through a chain of processors.
    
    Args:
        value: The value to process.
        processor_configs: List of processor configurations. 
                           Can be a string (name only) or dict ({"func": "name", "args": [...]}).
    """
    result = value
    for config in processor_configs:
        func_name = ""
        args = []
        
        if isinstance(config, str):
            func_name = config
        elif isinstance(config, dict):
            func_name = config.get("func", "")
            args = config.get("args", [])
            
        if processor_func := PROCESSORS.get(func_name):
            try:
                result = processor_func(result, *args)
            except Exception as e:
                _LOGGER.warning("Error in processor '%s' (value=%r): %s", func_name, result, e)
        else:
            _LOGGER.warning("Unknown processor: '%s'", func_name)
            
    return result

def process_data(raw_data: dict[str, Any], config_processors: dict[str, list[Any]]) -> dict[str, Any]:
    """Process raw data dictionary based on configuration."""
    processed_data = {}
    
    # First copy all raw data
    processed_data.update(raw_data)
    
    # Apply processors
    for field, processor_list in config_processors.items():
        if field in raw_data:
            try:
                processed_data[field] = process_value(raw_data[field], processor_list)
            except Exception as e:
                _LOGGER.warning("Failed to process field '%s' (value=%r): %s", field, raw_data[field], e)
            
    return processed_data
