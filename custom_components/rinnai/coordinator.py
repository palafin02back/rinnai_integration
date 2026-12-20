"""Data update coordinator for Rinnai integration."""
from __future__ import annotations

import datetime
from datetime import timedelta
import logging
import math
import time
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .core.client import RinnaiClient
from .core.command import RinnaiCommand
from .core.schedule_manager import RinnaiScheduleManager
from .const import DOMAIN
from .models.device import RinnaiDevice, RinnaiDeviceState
from .core.entity_utils import get_state_value

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
STORAGE_KEY = f"{DOMAIN}.energy_data"


class RinnaiCoordinator(DataUpdateCoordinator):
    """Data update coordinator for Rinnai devices."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: RinnaiClient,
        update_interval: int = 300,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=update_interval),
        )
        self.client = client
        self._first_update = True
        self._devices: dict[str, RinnaiDevice] = {}
        self._last_http_update: dict[str, float] = {}
        self._next_schedule_poll: dict[str, float] = {}
        self.data = {"devices": {}, "device_states": {}}

        self._store = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._energy_data_loaded = False
        self._last_consumption_fetch: dict[str, float] = {}  # device_id → timestamp

    async def _load_energy_data(self) -> None:
        """Load saved energy data from storage."""
        try:
            if saved_data := await self._store.async_load():
                for device_id, energy_data in saved_data.items():
                    if device := self._devices.get(device_id):
                        for key, value in energy_data.items():
                            device.state.raw_data.setdefault(key, value)
                        _LOGGER.debug("Loaded saved energy data for device %s", device_id)
        except (ValueError, TypeError, KeyError) as err:
            _LOGGER.error("Error loading energy data: %s", err)

    async def _save_energy_data(self) -> None:
        """Save energy data to storage."""
        if not self._energy_data_loaded:
            return
        try:
            energy_data = {}
            for device_id, device in self._devices.items():
                if not device.config:
                    continue
                    
                # Get energy keys from config features
                energy_keys = device.config.features.get("energy_data_keys", [])
                device_energy = {}
                
                for key in energy_keys:
                    if key in device.state.raw_data:
                        device_energy[key] = device.state.raw_data[key]
                

                energy_data[device_id] = device_energy

            await self._store.async_save(energy_data)
            _LOGGER.debug("Saved energy data for all devices")
        except (ValueError, TypeError, KeyError) as err:
            _LOGGER.error("Error saving energy data: %s", err)

    async def _async_update_data(self) -> dict[str, Any]:
        """Update data via API."""

        def handle_error(msg: str) -> None:
            """Handle error in data update."""
            _LOGGER.error(msg)
            raise HomeAssistantError(msg)

        try:
            if not await self.client.login():
                handle_error("Failed to login to Rinnai API")

            if self._first_update or not self.client.devices:
                _LOGGER.debug("Performing initial/full HTTP update for devices")
                if not await self.client.fetch_devices():
                    _LOGGER.warning("Failed to fetch devices from HTTP API")

                for device_id in self.client.devices:
                    _LOGGER.debug("Fetching initial state for device: %s", device_id)
                    if not await self.client.fetch_device_state(device_id):
                        _LOGGER.warning("Failed to fetch state for device: %s", device_id)

                self._first_update = False
                self._process_devices_data()
                if not self._energy_data_loaded and self._devices:
                    await self._load_energy_data()
                    self._energy_data_loaded = True
                    await self._save_energy_data()

                for device_id in self.client.devices:
                    await self.async_refresh_schedule(device_id)
            else:
                _LOGGER.debug("Refreshing cached device states and due HTTP data")
                current_time = time.time()
                for device_id in self.client.devices:
                    device_state = self.client.device_states.get(device_id, {})
                    if (not device_state or 
                        getattr(self, "_last_http_update", {}).get(device_id, 0) < current_time - 3600):
                        _LOGGER.debug("Fetching HTTP state update for device: %s", device_id)
                        if await self.client.fetch_device_state(device_id):
                            self._last_http_update[device_id] = current_time

                self._process_device_states()
                for device_id, due in tuple(self._next_schedule_poll.items()):
                    device = self._devices.get(device_id)
                    if not device or device.schedule_lock.locked() or time.monotonic() < due:
                        continue
                    # Edits already hold this lock through their immediate readback.
                    async with device.schedule_lock:
                        await self.async_refresh_schedule(device_id, notify=False)

            # Fetch consumption data for all applicable devices (throttled to once per 6 hours)
            current_time = time.time()
            for device_id in self._devices:
                last = self._last_consumption_fetch.get(device_id, 0)
                if current_time - last >= 21600:
                    await self._fetch_consumption_data(device_id)
                    self._last_consumption_fetch[device_id] = current_time

            self._log_device_states()

        except (ValueError, TypeError, KeyError) as err:
            handle_error(f"Error updating Rinnai data: {err}")

        return {
            "devices": self._devices,
            "device_states": {
                device_id: device.state for device_id, device in self._devices.items()
            },
            "raw_devices": self.client.devices,
            "raw_device_states": self.client.device_states,
        }

    def _process_devices_data(self) -> None:
        """Process devices data from client into structured format."""
        for device_id, device_data in self.client.devices.items():
            if device_id not in self._devices:
                self._devices[device_id] = RinnaiDevice(device_id=device_id)
                self.client.register_callback(
                    device_id,
                    lambda data, did=device_id: self._handle_device_update(did, data)
                )

            self._devices[device_id].update_from_api_data(device_data)

            if device_id in self.client.device_states:
                self._devices[device_id].update_state(
                    self.client.device_states[device_id], is_command=False
                )

    def _process_device_states(self) -> None:
        """Process device states from client into structured format."""
        for device_id, state_data in self.client.device_states.items():
            if device_id in self._devices:
                _LOGGER.debug("Received state data from client: %s: %s", device_id, state_data)
                self._devices[device_id].update_state(state_data, is_command=False)
            else:
                _LOGGER.warning("Received state for unknown device %s, fetching device info", device_id)
                self._process_devices_data()

        # One save per refresh cycle (not per device); MQTT energy pushes
        # trigger their own targeted save in _handle_device_update.
        self.hass.create_task(self._save_energy_data())

    def process_device_states(self) -> None:
        """Process device states from client (public method)."""
        self._process_device_states()
        self.async_set_updated_data(self.data)

    def _notify_device_update(self) -> None:
        """Frequent MQTT pushes must not keep resetting the HA poll timer."""
        if self.data and self._next_schedule_poll and self.last_update_success:
            self.async_update_listeners()
        else:
            self.async_set_updated_data(self.data)

    def _handle_device_update(self, device_id: str, data: dict[str, Any]) -> None:
        """Handle real-time update from client."""
        if device_id not in self._devices:
            return

        _LOGGER.debug("Received real-time update for device %s", device_id)

        # Handle JA3 online/offline notification from sys/ topic
        if "_online" in data:
            device = self._devices[device_id]
            device.online = data["_online"]
            if not device.online and device.config:
                live_fields = device.config.features.get("live_state_fields", ())
                if live_fields:
                    device.update_state(dict.fromkeys(live_fields))
            _LOGGER.info(
                "Device %s online status updated to: %s", device_id, data["_online"]
            )
            self._notify_device_update()
            return

        if not self._devices[device_id].online:
            _LOGGER.info("Device %s is sending updates, marking as online", device_id)
            self._devices[device_id].online = True

        self._devices[device_id].update_state(data, is_command=False)
        self._notify_device_update()

        # Save energy data when an energy update arrives (stg/ topic keys present)
        device = self._devices[device_id]
        if device.config:
            energy_keys = device.config.features.get("energy_data_keys", [])
            if any(k in data for k in energy_keys):
                self.hass.create_task(self._save_energy_data())

    async def async_send_command(
        self,
        device_id: str,
        command: RinnaiCommand | dict[str, Any],
    ) -> bool:
        """Send command to a device."""
        command_request = RinnaiCommand.coerce(command)
        result = await self.client.send_command(device_id, command_request.payload)

        if result and device_id in self._devices:
            if command_request.optimistic_state:
                self._devices[device_id].update_state(
                    command_request.optimistic_state, is_command=True
                )
                self.async_set_updated_data(self.data)
                self.data["device_states"][device_id] = self._devices[device_id].state

            _LOGGER.debug(
                "Command sent successfully to %s: %s",
                device_id,
                command_request.payload,
            )
        else:
            _LOGGER.warning("Command Send Failed: %s", command_request.payload)

        return result

    async def async_refresh_device_state(self, device_id: str) -> bool:
        """Force an immediate HTTP state refresh for one device."""
        if not await self.client.fetch_device_state(device_id):
            _LOGGER.warning("Failed to refresh state for device: %s", device_id)
            return False

        self._last_http_update[device_id] = time.time()
        self._process_device_states()
        self.async_set_updated_data(self.data)
        return True

    async def async_read_bitmap_schedule(
        self, device_id: str, channel_name: str, manager: RinnaiScheduleManager
    ) -> str:
        """Read a complete slot table under the device schedule lock, never a cached fallback."""
        device = self._devices[device_id]
        channel = device.config.schedule_channels[channel_name]
        key = channel["state_key"]
        expected = device.pending_schedules.get(channel_name)
        response = await self.client.get_schedule_info(device_id, schedule_channel=channel_name)
        table = response.get(key) if isinstance(response, dict) else None
        if (
            not manager.validate_hex(table)
            or len(table) != manager.total_length
            or table[2 * manager.status_byte_index:2 * manager.status_byte_index + 2] not in ("00", "01")
            or manager.parse_mode_index(table) not in range(1, manager.mode_count + 1)
            or (expected and table.upper() != expected.upper())
        ):
            table = None

        # A later no-fetch coordinator refresh or unrelated MQTT report must
        # not replay the old table over a successful readback or invalidation.
        cached = self.client.device_states.get(device_id)
        if cached is not None:
            cached[key] = table
        device.update_state({key: table})
        self.async_set_updated_data(self.data)
        if table is None:
            if expected:
                raise HomeAssistantError(
                    "Schedule save accepted, but the saved schedule could not be confirmed. "
                    "No device command sent. Retry after the server updates. If another app "
                    "changed the schedule, verify it there and reload this integration."
                )
            raise HomeAssistantError("Could not read a valid schedule. No changes made.")
        return table

    async def async_refresh_schedule(
        self, device_id: str, schedule_channel: str | None = None, *, notify: bool = True
    ) -> None:
        """Refresh schedule info; regular coordinator ticks already notify listeners."""
        device = self._devices.get(device_id)
        if not device or not device.config or "get_schedule" not in device.config.supported_requests:
            return
        _LOGGER.debug("Refreshing schedule info for device: %s", device_id)
        interval = device.config.features.get("schedule_poll_interval")
        if interval:
            # Throttle failed attempts too. Explicit post-save reads never wait.
            self._next_schedule_poll[device_id] = time.monotonic() + interval
        schedule_data = await self.client.get_schedule_info(
            device_id, schedule_channel=schedule_channel
        )
        if not isinstance(schedule_data, dict) or not schedule_data:
            return
        if self._devices.get(device_id) is not device:
            return
        if interval:
            self.client.device_states.setdefault(device_id, {}).update(schedule_data)
            device.update_state(schedule_data, is_command=False)
        else:
            device.update_from_api_data(schedule_data)
        if notify:
            self.async_set_updated_data(self.data)

    def get_device(self, device_id: str) -> RinnaiDevice | None:
        """Get device by ID."""
        return self._devices.get(device_id)

    def get_device_state(self, device_id: str) -> RinnaiDeviceState | None:
        """Get device state by ID."""
        device = self.get_device(device_id)
        return device.state if device else None

    async def _fetch_consumption_data(self, device_id: str) -> None:
        """Fetch monthly/yearly gas consumption via air_consumption API."""
        device = self._devices.get(device_id)
        if not device or not device.config:
            return
        if "air_consumption" not in device.config.supported_requests:
            _LOGGER.debug("Device %s: air_consumption not in supported_requests, skipping", device_id)
            return

        updates: dict[str, float] = {}

        # Daily: air_consumption type=1 — last=today, second-to-last=yesterday
        daily = await self.client.perform_request(device_id, "air_consumption", type="1")
        if isinstance(daily, dict):
            values = daily.get("airConsumption", [])
            try:
                if len(values) >= 1:
                    updates["todayGasConsumption"] = float(values[-1])
                if len(values) >= 2:
                    updates["yesterdayGasConsumption"] = float(values[-2])
            except (ValueError, TypeError):
                pass
            if values:
                await self._inject_daily_statistics(device_id, values)

        if device.config.features.get("gas_water_period_totals"):
            today = dt_util.now().date()
            periods = (
                ("today", "1", today.isoformat()),
                ("monthly", "2", today.strftime("%Y-%m")),
                ("yearly", "3", str(today.year)),
            )
            for prefix, date_type, date in periods:
                for resource, search_type in (("Gas", "1"), ("Water", "2")):
                    response = await self.client.perform_request(
                        device_id, "gas_water_consumption",
                        date=date, date_type=date_type, search_type=search_type,
                    )
                    total = response.get("total") if isinstance(response, dict) else None
                    if isinstance(total, bool):
                        continue
                    try:
                        value = float(total)
                    except (ValueError, TypeError, OverflowError):
                        continue
                    if math.isfinite(value) and value >= 0:
                        updates[f"{prefix}{resource}Consumption"] = value

        # Keep the legacy period totals for older profiles and cloud versions.
        for prefix, period_type in (("monthly", "2"), ("yearly", "3")):
            key = f"{prefix}GasConsumption"
            if key in updates:
                continue
            result = await self.client.perform_request(device_id, "air_consumption", type=period_type)
            if isinstance(result, dict) and (values := result.get("airConsumption")):
                try:
                    updates[key] = float(values[-1])
                except (ValueError, TypeError):
                    pass

        if updates:
            # Store directly - already floats, no processor needed
            device.state.raw_data.update(updates)
            _LOGGER.debug(
                "Consumption data for device %s: %s", device_id, updates
            )

    async def _inject_daily_statistics(self, device_id: str, values: list) -> None:
        """Inject daily gas consumption history into HA long-term statistics.

        The cumulative sum is anchored to the last recorded statistic so the
        sliding API window never rewrites history with a lower baseline (which
        would show up as negative usage in the energy dashboard). Only days
        after the last recorded one are appended; the last recorded day itself
        is refreshed in place (today's value grows during the day).
        """
        try:
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.statistics import (
                async_add_external_statistics,
                get_last_statistics,
                StatisticData,
                StatisticMetaData,
            )
        except ImportError:
            _LOGGER.debug("Recorder statistics not available, skipping injection")
            return

        # mean_type + unit_class required from HA 2026.11; import gracefully for older versions
        extra_meta: dict = {"unit_class": "volume"}
        try:
            from homeassistant.components.recorder.statistics import StatisticMeanType
            extra_meta["mean_type"] = StatisticMeanType.NONE
        except ImportError:
            pass

        statistic_id = f"{DOMAIN}:gas_daily_{device_id}"

        metadata = StatisticMetaData(
            has_mean=False,
            has_sum=True,
            name=f"Rinnai Daily Gas {device_id}",
            source=DOMAIN,
            statistic_id=statistic_id,
            unit_of_measurement="m³",
            **extra_meta,
        )

        # Anchor to the last recorded row so sums stay monotonic.
        try:
            last_stats = await get_instance(self.hass).async_add_executor_job(
                get_last_statistics,
                self.hass,
                1,
                statistic_id,
                True,
                {"state", "sum"},
            )
        except Exception as err:  # noqa: BLE001 - never corrupt stats on failure
            _LOGGER.warning(
                "Could not read last statistics for %s, skipping injection: %s",
                statistic_id,
                err,
            )
            return

        last_start_ts: float | None = None
        base_sum = 0.0
        last_state = 0.0
        if rows := last_stats.get(statistic_id):
            last = rows[0]
            raw_start = last.get("start")
            if isinstance(raw_start, datetime.datetime):
                last_start_ts = raw_start.timestamp()
            elif raw_start is not None:
                last_start_ts = float(raw_start)
            base_sum = float(last.get("sum") or 0.0)
            last_state = float(last.get("state") or 0.0)

        # values[0] = oldest day (up to 30 days ago), values[-1] = today
        n = len(values)
        today = dt_util.now().date()
        tz = dt_util.get_default_time_zone()

        stats: list[StatisticData] = []
        running_sum: float | None = None
        for i, val in enumerate(values):
            try:
                delta = float(val)
            except (ValueError, TypeError):
                delta = 0.0

            days_ago = n - 1 - i
            day = today - datetime.timedelta(days=days_ago)
            start = datetime.datetime.combine(day, datetime.time.min).replace(tzinfo=tz)
            start_ts = start.timestamp()

            if last_start_ts is not None:
                if start_ts < last_start_ts - 1:
                    # Already recorded — never rewrite history.
                    continue
                if abs(start_ts - last_start_ts) <= 1:
                    # Refresh the last recorded day with its updated value.
                    running_sum = base_sum - last_state
                elif running_sum is None:
                    # First day after the recorded ones.
                    running_sum = base_sum
            elif running_sum is None:
                running_sum = 0.0

            running_sum += delta
            stats.append(
                StatisticData(
                    start=start,
                    state=delta,
                    sum=running_sum,
                )
            )

        if not stats:
            return

        async_add_external_statistics(self.hass, metadata, stats)
        _LOGGER.debug(
            "Injected %d daily gas statistics for device %s", len(stats), device_id
        )

    def _log_device_states(self) -> None:
        """Log detailed state information for all devices."""
        for device_id, device in self._devices.items():
            _LOGGER.debug("Device %s (%s) - Online: %s", device.device_name, device_id, device.online)
