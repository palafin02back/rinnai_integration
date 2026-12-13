"""Support for Rinnai text entities."""
from __future__ import annotations

import logging
import re
from typing import Any

from homeassistant.components.text import TextEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import RinnaiCoordinator
from .core.command import decode_time_hex_pair, encode_time_hex_pair
from .core.util import decode_schedule_bitmap, format_schedule_string, parse_schedule_string
from .entity import RinnaiEntity

_LOGGER = logging.getLogger(__name__)

async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Rinnai text entities."""
    coordinator: RinnaiCoordinator = hass.data[DOMAIN][entry.entry_id]

    entities = []
    for device_id in coordinator.data["devices"]:
        device = coordinator.get_device(device_id)
        if not device or not device.config:
            continue
            
        if text_configs := device.config.entities.get("text"):
            for config in text_configs:
                entities.append(RinnaiGenericText(coordinator, device_id, config))

    _LOGGER.debug("Setting up %d text entities", len(entities))
    async_add_entities(entities)


class RinnaiGenericText(RinnaiEntity, TextEntity):
    """Representation of a generic Rinnai text entity."""

    def __init__(self, coordinator: RinnaiCoordinator, device_id: str, config: dict[str, Any]) -> None:
        """Initialize the text entity."""
        super().__init__(coordinator, device_id, config)
        self._command_type = config["command_type"]
        self._mode_index = config.get("mode_index")
        self._state_attribute = config.get("state_attribute")
        self._command_key = config.get("command_key")
        if config.get("min") is not None:
            self._attr_native_min = config["min"]
        if config.get("max") is not None:
            self._attr_native_max = config["max"]
        if config.get("pattern") is not None:
            self._attr_pattern = config["pattern"]
        self._attr_native_value = "Unknown"
        if extra_state_attributes := config.get("extra_state_attributes"):
            self._attr_extra_state_attributes = dict(extra_state_attributes)
        self._update_attributes()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._update_attributes()
        self.async_write_ha_state()

    def _update_attributes(self) -> None:
        if self._command_type == "schedule_data" and self._mode_index:
            self._update_schedule_data()
        elif self._command_type == "mqtt_schedule_bitmap":
            raw = "".join(str(self.get_state_value(self._state_attribute)).split())
            self._attr_native_value = (
                format_schedule_string(decode_schedule_bitmap(raw))
                if re.fullmatch(r"[0-9a-fA-F]{6}", raw) else None
            )
        elif self._command_type == "time_hex_pair" and self._state_attribute:
            try:
                self._attr_native_value = decode_time_hex_pair(
                    str(self.get_state_value(self._state_attribute))
                )
            except (TypeError, ValueError) as err:
                _LOGGER.warning(
                    "Device %s: cannot decode %s: %s",
                    self._device_id,
                    self._state_attribute,
                    err,
                )

    def _update_schedule_data(self) -> None:
        if not self.schedule_manager or not self._state_attribute:
            return

        raw_hex = self.get_state_value(self._state_attribute)
        schedule_str = self.schedule_manager.parse_schedule(raw_hex, self._mode_index)
        
        if schedule_str or self.active_bitmap_key:
            self._attr_native_value = schedule_str

    async def async_set_value(self, value: str) -> None:
        """Set the text value."""
        if self._command_type == "schedule_data" and self._mode_index:
            async with self._device.schedule_lock:
                await self._set_schedule_data(value)
        elif self._command_type == "mqtt_schedule_bitmap":
            if str(self.get_state_value("child_lock")) not in {"0", "00"}:
                raise ValueError("Unlock the device before changing its circulation schedule")
            bitmap = parse_schedule_string(value)
            wire = "".join(f"{bitmap[i:i+2]} " for i in (0, 2, 4))
            if await self.coordinator.async_send_command(self._device_id, {self._command_key: wire}):
                self._attr_native_value = format_schedule_string(decode_schedule_bitmap(bitmap))
                self.async_write_ha_state()
        elif self._command_type == "time_hex_pair" and self._command_key:
            await self._set_time_hex_pair(value)

    async def _set_time_hex_pair(self, value: str) -> None:
        """Encode and send a water-softener regeneration start time."""
        try:
            encoded = encode_time_hex_pair(value)
        except ValueError as err:
            _LOGGER.warning(
                "Device %s: invalid time %s: %s", self._device_id, value, err
            )
            return
        if await self.coordinator.async_send_command(
            self._device_id, {self._command_key: encoded}
        ):
            self._attr_native_value = value
            self.async_write_ha_state()

    async def _set_schedule_data(self, value: str) -> None:
        if not self.schedule_manager or not self._state_attribute:
            return

        raw_hex = await self.schedule_for_edit()
        new_hex = self.schedule_manager.update_schedule_data(raw_hex, self._mode_index, value)
        
        if not new_hex:
            if self.active_bitmap_key:
                raise HomeAssistantError("Invalid schedule hours. No changes made.")
            return

        if await self.save_selected_schedule(new_hex, self._mode_index):
            if self.active_bitmap_key:
                self._update_schedule_data()
            else:
                self._attr_native_value = value
            self.async_write_ha_state()
