"""Configuration manager for Rinnai devices."""
from __future__ import annotations

from copy import deepcopy
import json
import logging
import os

from ..models.config import RinnaiDeviceConfig

_LOGGER = logging.getLogger(__name__)

# Android product aliases and shared control screens. The actual class ID stays on the device
# and in outbound commands; only the HA capability profile is shared.
MODEL_ALIASES = {
    "0F060014": ("0F060002", "C66L_CRL1"),
    "0F060008": ("0F060001", "Q55A"),
    "0F06000F": ("0F060001", "Q86"),
    "0F06001B": ("0F06000C", "G56_ZR"),
    "0F090015": ("0F090004", "RTC-626-WF-HR"),
    "0F060023": ("0F060016", "G53"),
    "0F060021": ("0F060016", "NG58"),
    "0272000A": ("02720E66", "S71W"),
    "02720013": ("0272000D", "E51_CRQ2"),
    "02720012": ("0272000D", "U53"),
    "02720027": ("0272000D", "E61"),
    "0272001A": ("0272000D", "E42"),
    "0272001D": ("02720010", "E66G"),
    "02720024": ("0272001C", "GS87r"),
}


def _variant_config(base: RinnaiDeviceConfig, model: str) -> RinnaiDeviceConfig:
    config = deepcopy(base)
    config.name = model
    if model == "Q55A":
        config.features["heat_type"] = "Q55_HEAT_OVEN"
        for channel, schedule_type in (("heating", "Q55_HEAT_OVEN"), ("hot_water", "Q55_HOT_WATER")):
            config.schedule_channels[channel].update(get_type=schedule_type, save_type=schedule_type)
    excluded = {
        "G53": {"energy_mode", "outdoor_mode", "rapid_heating", "auto_adjust"},
        "GS87r": {"massage_mode"},
        "S71W": {"massage_mode"},
    }.get(model, set())
    for platform, entities in config.entities.items():
        config.entities[platform] = [entity for entity in entities if entity["key"] not in excluded]
    if model == "S71W":
        for entity in config.entities.get("select", []):
            if entity["key"] == "operation_mode":
                for field in ("options_map", "option_commands", "value_aliases"):
                    for name in list(entity.get(field, {})):
                        if "按摩" in name:
                            del entity[field][name]
    return config


class ConfigManager:
    """Manage device configurations."""

    _instance = None
    _configs: dict[str, RinnaiDeviceConfig] = {}

    def __new__(cls):
        """Singleton pattern."""
        if cls._instance is None:
            cls._instance = super(ConfigManager, cls).__new__(cls)
        return cls._instance

    def load_configs(self, config_dir: str) -> None:
        """Load all configurations from directory."""
        if not os.path.exists(config_dir):
            _LOGGER.error("Config directory not found: %s", config_dir)
            return

        configs = {}
        for filename in os.listdir(config_dir):
            if filename.endswith(".json"):
                try:
                    file_path = os.path.join(config_dir, filename)
                    with open(file_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        config = RinnaiDeviceConfig.from_dict(data)

                        # Use filename (without extension) as key
                        key = filename[:-5]
                        configs[key.upper()] = config

                        _LOGGER.debug("Loaded device config: %s", key)
                except Exception as e:
                    _LOGGER.error("Failed to load config %s: %s", filename, e)

        for alias, (parent, model) in MODEL_ALIASES.items():
            if alias not in configs and parent in configs:
                configs[alias] = _variant_config(configs[parent], model)
        self._configs = configs

        if self._configs:
            _LOGGER.info("Loaded %d device configs: %s", len(self._configs), list(self._configs.keys()))
        else:
            _LOGGER.error("No device configs loaded from %s — integration will not create any entities", config_dir)

    def get_config(self, device_model: str = None) -> RinnaiDeviceConfig | None:
        """Get configuration for specific device model."""
        if device_model and device_model.upper() in self._configs:
            return self._configs[device_model.upper()]
            
        _LOGGER.warning("No configuration found for device model: '%s'. Available configs: %s", device_model, list(self._configs.keys()))
        return None

# Global instance
config_manager = ConfigManager()
