"""Unified client for Rinnai integration."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
import hashlib
import json
import logging
import re
import time
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..const import (
    AK,
    API_DEFINITIONS,
    API_HEADERS,
    APP_VERSION,
    BASE_URL,
    MQTT_DEFINITIONS,
    REFESH_TIME,
)
from .config_manager import config_manager
from .command import build_mqtt_command_message
from .entity_utils import (
    is_dynamic_mqtt_code_enabled,
    normalize_dynamic_mqtt_code,
)
from .mqtt_client import RinnaiMQTTClient
from .schedule_manager import RinnaiScheduleManager

_LOGGER = logging.getLogger(__name__)


class RinnaiClient:
    """Unified client for interacting with Rinnai devices."""

    def __init__(
        self,
        hass: HomeAssistant,
        username: str,
        password: str,
        update_interval: int = 300,
        connect_timeout: int = 30,
    ) -> None:
        """Initialize the unified Rinnai client."""
        self.hass = hass
        self.username = username
        # MD5 hash for HTTP API
        self.password_hash = str.upper(
            hashlib.md5(password.encode("utf-8")).hexdigest()
        )
        self.connect_timeout = connect_timeout
        self.update_interval = update_interval

        # HTTP session
        self._session = async_get_clientsession(hass)
        self._token: str | None = None
        self._lock = asyncio.Lock()
        self._last_login_time = 0

        # Device data storage
        self.devices: dict[str, dict[str, Any]] = {}
        self.device_states: dict[str, dict[str, Any]] = {}
        self._device_configs: dict[str, Any] = {}

        # Per-field revisions preserve newer MQTT reports during HTTP refreshes.
        self._live_revisions: dict[str, dict[str, int]] = {}

        # Callbacks
        self._state_callbacks: dict[str, list[Callable[[dict[str, Any]], None]]] = {}

        # Initialize custom MQTT client
        self._mqtt_client = RinnaiMQTTClient(hass, self.username, self.password_hash)

        # Track MQTT subscriptions
        self._mqtt_subscriptions: dict[str, Callable[[], None]] = {}

        # Track initialization status
        self._initialized = False

    def _http_headers(self, *, authenticated: bool = False) -> dict[str, str]:
        """Build headers accepted by the Rinnai API gateway."""
        headers = dict(API_HEADERS)
        if authenticated:
            headers["Authorization"] = f"Basic {self._token}"
        return headers

    def _invalidate_token(self, expected_token: str | None = None) -> bool:
        """Drop the cached token so the next login() re-authenticates.

        The API does not distinguish auth failures from other errors, and a
        server-side-invalidated token would otherwise be reused for up to
        REFESH_TIME (24 h). ``expected_token`` prevents one failing concurrent
        request from clearing a token that another request already refreshed.
        """
        if expected_token is not None and self._token != expected_token:
            return False
        self._token = None
        return True

    async def _authenticated_request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Perform an authenticated request and refresh a rejected token once."""
        for attempt in range(2):
            if not self._token and not await self.login():
                return None

            request_token = self._token
            headers = self._http_headers(authenticated=True)
            async with asyncio.timeout(self.connect_timeout):
                if method == "GET":
                    response = await self._session.get(
                        url, params=params, headers=headers
                    )
                elif method == "POST":
                    body = {"json": json_body} if json_body is not None else {"data": data}
                    response = await self._session.post(url, headers=headers, **body)
                else:
                    raise ValueError(f"Unsupported HTTP method: {method}")

                resp_json = await response.json()

            if resp_json.get("success") is True:
                return resp_json

            self._invalidate_token(request_token)
            if attempt == 0:
                _LOGGER.warning(
                    "Authenticated Rinnai request was rejected; "
                    "refreshing the token and retrying once"
                )

        return resp_json

    def register_callback(
        self, device_id: str, callback_func: Callable[[dict[str, Any]], None]
    ) -> Callable[[], None]:
        """Register a callback for device state updates."""
        if device_id not in self._state_callbacks:
            self._state_callbacks[device_id] = []

        self._state_callbacks[device_id].append(callback_func)

        def remove_callback() -> None:
            """Remove the callback."""
            if device_id in self._state_callbacks:
                if callback_func in self._state_callbacks[device_id]:
                    self._state_callbacks[device_id].remove(callback_func)

        return remove_callback

    async def async_initialize(self) -> bool:
        """Initialize the client and fetch initial device data."""
        if not await self.login():
            return False

        # Get devices
        if not await self.fetch_devices():
            return False

        # Connect to MQTT
        if not await self._mqtt_client.async_connect():
            _LOGGER.warning("Failed to connect to Rinnai MQTT broker, will retry later")

        # Setup MQTT for each device
        for device_id in self.devices:
            await self._setup_mqtt_for_device(device_id)

        self._initialized = True
        return True

    async def login(self) -> bool:
        """Log in to the Rinnai HTTP API."""
        now = time.time()
        if self._token and now - self._last_login_time < REFESH_TIME:
            return True

        async with self._lock:
            now = time.time()
            if self._token and now - self._last_login_time < REFESH_TIME:
                return True

            try:
                async with asyncio.timeout(self.connect_timeout):
                    login_data = {
                        "username": self.username,
                        "password": self.password_hash,
                        "accessKey": AK,
                        "appType": "2",
                        "appVersion": APP_VERSION,
                        "identityLevel": "0",
                    }

                    url = f"{BASE_URL}{API_DEFINITIONS['login']['url']}"
                    response = await self._session.get(
                        url,
                        params=login_data,
                        headers=self._http_headers(),
                    )

                    resp_json = await response.json()
                    if resp_json.get("success") is not True:
                        _LOGGER.error(
                            "Failed to login to Rinnai: %s",
                            resp_json.get("msg", "Unknown error"),
                        )
                        return False

                    self._token = resp_json.get("data", {}).get("token")
                    self._last_login_time = time.time()
                    return True
            except aiohttp.ContentTypeError as err:
                content_type = (
                    err.headers.get("Content-Type", "unknown")
                    if err.headers
                    else "unknown"
                )
                _LOGGER.error(
                    "Rinnai API returned a non-JSON login response "
                    "(status=%s, content_type=%s)",
                    err.status,
                    content_type,
                )
                return False
            except (TimeoutError, aiohttp.ClientError) as err:
                _LOGGER.error("Error connecting to Rinnai API: %s", err)
                return False

    async def fetch_devices(self) -> bool:
        """Fetch devices from the Rinnai API."""
        try:
            url = f"{BASE_URL}{API_DEFINITIONS['device_list']['url']}"
            resp_json = await self._authenticated_request("GET", url)
            if resp_json is None:
                return False

            if resp_json.get("success") is not True:
                _LOGGER.error(
                    "Failed to get devices: %s",
                    resp_json.get("msg", "Unknown error"),
                )
                return False

            devices_list = resp_json.get("data", {}).get("list", [])
            if not devices_list:
                _LOGGER.warning("No devices found")
                return False

            for device in devices_list:
                device_id = device.get("id")
                if not device_id:
                    continue

                self.devices[device_id] = device
                if device_id not in self.device_states:
                    self.device_states[device_id] = {}

                device_type = device.get("deviceType")
                device_config = config_manager.get_config(device_type)
                self._device_configs[device_id] = device_config
                if device_config is None:
                    _LOGGER.error(
                        "Device %s (name=%s) has unsupported deviceType '%s' — "
                        "no entities will be created. To add support, create "
                        "custom_components/rinnai/devices/%s.json",
                        device_id, device.get("name"), device_type, device_type,
                    )

            return True
        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error("Error getting devices from Rinnai API: %s", err)
            return False

    async def fetch_device_state(self, device_id: str) -> bool:
        """Fetch the state of a device via HTTP API."""
        try:
            config = self._device_configs.get(device_id)
            live_fields = config.features.get("live_state_fields", ()) if config else ()
            if live_fields:
                revisions = self._live_revisions.setdefault(device_id, {})
                started_at = revisions.copy()
                started_offline = self.device_states.get(device_id, {}).get("_online") is False
            url = f"{BASE_URL}{API_DEFINITIONS['device_state']['url']}"
            resp_json = await self._authenticated_request(
                "GET", url, params={"deviceId": device_id}
            )
            if resp_json is None:
                return False

            if resp_json.get("success") is not True:
                _LOGGER.error(
                    "Failed to get device %s: %s",
                    device_id,
                    resp_json.get("msg", "Unknown error"),
                )
                return False

            state = resp_json.get("data")
            if not isinstance(state, dict):
                return False
            keys = config.features.get("energy_data_keys", []) if config else []
            cached = self.device_states.get(device_id, {})
            snapshot = {key: cached[key] for key in keys if key in cached}
            snapshot.update(self._validated_state(self._canonical_state(state, config), keys))
            # A general device snapshot may omit the separately queried schedule
            # or still contain the pre-save value. Keep the latest schedule read.
            if config and config.features.get("schedule_poll_interval"):
                if "byteStr" in cached:
                    snapshot["byteStr"] = cached["byteStr"]
                elif not self._valid_schedule_table(config, snapshot.get("byteStr")):
                    snapshot.pop("byteStr", None)
            if live_fields:
                if "_online" in cached:
                    snapshot["_online"] = cached["_online"]
                for field in live_fields:
                    if started_offline or cached.get("_online") is False or revisions.get(field) != started_at.get(field):
                        snapshot[field] = cached.get(field)
            self.device_states[device_id] = snapshot
            return True

        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error("Error fetching state for device %s: %s", device_id, err)
            return False

    async def perform_request(
        self, device_id: str, request_name: str, *, json_fields: dict[str, str] | None = None,
        success_only: bool = False, **kwargs,
    ) -> dict[str, Any] | bool | None:
        """
        Perform a configurable request.
        
        Args:
            device_id: The device ID.
            request_name: The name of the request in config (e.g., 'get_schedule').
            **kwargs: Parameters to substitute in the request template.
        """
        device = self.devices.get(device_id)
        if not device:
            _LOGGER.error("Device %s not found", device_id)
            return None
            
        config = self._device_configs.get(device_id)
        if not config:
            _LOGGER.error("No config for device %s", device_id)
            return None
            
        # Check if request is supported by device
        if request_name not in config.supported_requests:
            _LOGGER.warning("Request %s not supported by device %s", request_name, device_id)
            return None
            
        # Get request definition from central constants
        from ..const import API_DEFINITIONS
        request_config = API_DEFINITIONS.get(request_name)
        
        if not request_config:
            _LOGGER.error("Request definition for %s not found in API_DEFINITIONS", request_name)
            return None

        # Prepare context for substitution
        context = {
            "mac": device.get("mac"),
            "device_id": device_id,
            **config.features, # Include features like heat_type
            **kwargs
        }
        
        url_path = request_config.get("url", "")
        method = request_config.get("method", "GET")
        
        # Construct full URL
        # If url_path starts with http, use it as is, otherwise append to BASE_URL
        if url_path.startswith("http"):
            url = url_path
        else:
            # Remove leading slash if present to avoid double slash issue if BASE_URL ends with slash
            # But simple concatenation is usually fine if we are careful
            url = f"{BASE_URL}{url_path}"

        # Substitute params
        params = request_config.get("params", {})
        data = request_config.get("data", {})
        
        # Helper to substitute values
        def substitute(obj):
            if isinstance(obj, dict):
                return {k: substitute(v) for k, v in obj.items()}
            if isinstance(obj, str):
                try:
                    return obj.format(**context)
                except KeyError as e:
                    _LOGGER.warning("Missing key %s for request %s", e, request_name)
                    return obj
            return obj

        final_params = substitute(params)
        final_data = substitute(data)

        try:
            if method not in ("GET", "POST"):
                _LOGGER.error("Unsupported method %s", method)
                return None

            json_body = None
            if "json" in request_config:
                json_body = {**(json_fields or {}), **substitute(request_config["json"])}
            resp_json = await self._authenticated_request(
                method,
                url,
                params=final_params if method == "GET" else None,
                data=final_data if method == "POST" else None,
                json_body=json_body,
            )
            if resp_json is None:
                return None

            if resp_json.get("success") is not True:
                _LOGGER.error(
                    "Request %s failed. URL: %s, Params: %s, Data: %s, Response: %s",
                    request_name,
                    url,
                    final_params,
                    final_data,
                    resp_json,
                )
                return False

            return True if success_only else resp_json.get("data", True)

        except (TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.error("Error performing request %s: %s", request_name, err)
            return None

    async def get_schedule_info(
        self,
        device_id: str,
        schedule_channel: str | None = None,
    ) -> dict[str, Any] | None:
        """Get one or all configured schedule channels."""
        config = self._device_configs.get(device_id)
        channels = getattr(config, "schedule_channels", {}) if config else {}
        if not channels:
            if config and config.features.get("schedule_poll_interval"):
                revisions = self._live_revisions.setdefault(device_id, {})
                before = revisions.get("byteStr")
                response = await self.perform_request(device_id, "get_schedule")
                if not isinstance(response, dict) or revisions.get("byteStr") != before:
                    return None
                table = response.get("byteStr")
                if not self._valid_schedule_table(config, table):
                    return None
                # The schedule endpoint is not authoritative for other device fields.
                return {"byteStr": table}
            return await self.perform_request(device_id, "get_schedule")

        if schedule_channel is not None:
            channel = channels.get(schedule_channel)
            if channel is None:
                _LOGGER.error(
                    "Unknown schedule channel %s for device %s",
                    schedule_channel,
                    device_id,
                )
                return None
            response = await self.perform_request(
                device_id,
                "get_schedule",
                heat_type=channel.get("get_type", config.features.get("heat_type")),
            )
            return self._map_schedule_response(response, {schedule_channel: channel})

        merged: dict[str, Any] = {}
        channels_by_type: dict[str, dict[str, dict[str, Any]]] = {}
        for name, channel in channels.items():
            get_type = str(channel.get("get_type", config.features.get("heat_type")))
            channels_by_type.setdefault(get_type, {})[name] = channel

        for get_type, grouped_channels in channels_by_type.items():
            response = await self.perform_request(
                device_id, "get_schedule", heat_type=get_type
            )
            mapped = self._map_schedule_response(response, grouped_channels)
            if mapped:
                merged.update(mapped)
        return merged or None

    @staticmethod
    def _map_schedule_response(
        response: Any,
        channels: dict[str, dict[str, Any]],
    ) -> dict[str, Any] | None:
        """Map API schedule fields onto raw state keys declared by channels."""
        if not isinstance(response, dict):
            return None
        mapped: dict[str, Any] = {}
        for channel in channels.values():
            response_key = channel.get("response_key", "byteStr")
            state_key = channel.get("state_key", response_key)
            if response_key in response:
                mapped[state_key] = response[response_key]
        # A split save needs the named channel, not an unrelated byteStr
        # returned alongside a missing or failed channel.
        if any(channel.get("active_bitmap_key") for channel in channels.values()):
            return mapped or None
        return mapped or response

    async def save_schedule_hour(
        self,
        device_id: str,
        schedule_data: str,
        schedule_channel: str | None = None,
    ) -> bool:
        """Save schedule info using the configured channel request type."""
        kwargs: dict[str, Any] = {"data": schedule_data}
        config = self._device_configs.get(device_id)
        channels = getattr(config, "schedule_channels", {}) if config else {}
        if schedule_channel is not None:
            channel = channels.get(schedule_channel)
            if channel is None:
                _LOGGER.error(
                    "Unknown schedule channel %s for device %s",
                    schedule_channel,
                    device_id,
                )
                return False
            kwargs["heat_type"] = channel.get(
                "save_type", config.features.get("heat_type")
            )
        result = await self.perform_request(device_id, "save_schedule", success_only=True, **kwargs)
        return bool(result)

    @staticmethod
    def _valid_schedule_table(config: Any, table: Any) -> bool:
        """Only accept complete single-channel tables with a known on/off byte."""
        manager = RinnaiScheduleManager(config.schedule_config)
        start = manager.status_byte_index * 2
        return manager.validate_hex(table) and table[start:start + 2] in ("00", "01")

    @callback
    def _handle_state_update(self, device_id: str, state_data: dict[str, Any]) -> None:
        """Handle state updates from MQTT."""
        config = self._device_configs.get(device_id)
        energy_keys = config.features.get("energy_data_keys", []) if config else []
        changes = self._validated_state(self._canonical_state(state_data, config), energy_keys)
        if not changes:
            return
        channels = getattr(config, "schedule_channels", {}) if config else {}
        if channels:
            for channel in channels.values():
                if channel.get("state_key") != "byteStr":
                    continue
                reservation_key = channel.get("mqtt_state_key", "byteStr")
                if reservation_key in state_data:
                    changes["byteStr"] = state_data[reservation_key]
                    break
        elif config and config.features.get("schedule_poll_interval"):
            # Only this profile's heating report belongs to the schedule switch.
            key = config.state_mapping["reservation_mode"]
            table = changes.get(key, changes.get("byteStr"))
            if table is not None and self._valid_schedule_table(config, table):
                changes["byteStr"] = table
                revisions = self._live_revisions.setdefault(device_id, {})
                revisions["byteStr"] = revisions.get("byteStr", 0) + 1
            else:
                changes.pop("byteStr", None)
                if not changes:
                    return
        else:
            # Legacy single-channel configs expose their reservation as byteStr.
            for reservation_key in ("heatingReservationMode", "hotWaterReservationMode"):
                if reservation_key in state_data:
                    changes["byteStr"] = state_data[reservation_key]
                    break

        cached = self.device_states.setdefault(device_id, {})
        live_fields = config.features.get("live_state_fields", ()) if config else ()
        if live_fields:
            if changes.get("_online") is False:
                changes.update(dict.fromkeys(live_fields))
            elif "_online" not in changes:
                # A device report also brings it back online without a sys frame.
                cached["_online"] = True
            revisions = self._live_revisions.setdefault(device_id, {})
            for field in live_fields:
                if field in changes:
                    revisions[field] = revisions.get(field, 0) + 1
        cached.update(changes)
        # An online event applies only to the sys/ frame that carried it.
        if device_id in self._state_callbacks:
            for callback_func in self._state_callbacks[device_id]:
                try:
                    callback_func(changes)
                except Exception as err:
                    _LOGGER.error("Error in state callback for device %s: %s", device_id, err)

    async def _setup_mqtt_for_device(self, device_id: str) -> None:
        """Set up MQTT subscriptions for a device.

        Subscriptions are registered even when the broker is unreachable —
        the MQTT client activates them once its background reconnect succeeds.
        """
        if not self._mqtt_client.connected:
            if not await self._mqtt_client.async_connect():
                _LOGGER.warning(
                    "MQTT broker unreachable; subscriptions for device %s "
                    "will activate after reconnect",
                    device_id,
                )

        device_mac = self.devices.get(device_id, {}).get("mac")
        if not device_mac:
            return


        topics = {
            "inf": MQTT_DEFINITIONS["topics"]["info"].format(mac=device_mac),
            "stg": MQTT_DEFINITIONS["topics"]["energy"].format(mac=device_mac),
            "sys": MQTT_DEFINITIONS["topics"]["sys"].format(mac=device_mac),
            "res": MQTT_DEFINITIONS["topics"]["res"].format(mac=device_mac),
        }

        proto = MQTT_DEFINITIONS["protocol"]

        for topic_type, topic in topics.items():
            @callback
            def message_received(msg, topic_type=topic_type, device_id=device_id):
                try:
                    payload = json.loads(msg.payload)

                    if topic_type in ("inf", "stg"):
                        state_data: dict[str, Any] = {}

                        if topic_type == "inf" and payload.get("enl"):
                            code = payload.get("code")
                            if code == proto["reservation_code"]:
                                state_data = self._process_reservation_info(payload)
                            elif code == proto["info_code"]:
                                state_data = self._process_device_info(payload)
                            else:
                                config = self._device_configs.get(device_id)
                                dynamic_code = None
                                if is_dynamic_mqtt_code_enabled(config):
                                    dynamic_code = normalize_dynamic_mqtt_code(
                                        code,
                                        {
                                            "0",
                                            proto["info_code"],
                                            proto["reservation_code"],
                                        },
                                    )
                                if dynamic_code:
                                    candidate_state = self._process_device_info(payload)
                                    known_fields = set(config.state_mapping.values())
                                    if known_fields.intersection(candidate_state):
                                        self.devices[device_id]["authCode"] = dynamic_code
                                        state_data = candidate_state

                        # E86/E88 push J05 energy frames on inf/ without enl;
                        # boilers use stg/. Parse egy independently so a frame
                        # carrying both enl and egy keeps both payloads.
                        if (
                            payload.get("egy")
                            and payload.get("ptn") == proto["energy_pattern"]
                        ):
                            state_data.update(
                                self._process_energy_data(payload, device_id)
                            )

                        if state_data:
                            self._handle_state_update(device_id, state_data)
                    elif topic_type == "sys":
                        ptn = payload.get("ptn")
                        if ptn == proto["online_pattern"]:
                            # Device online/offline notification
                            is_online = payload.get("online") in ("1", "01")
                            _LOGGER.debug(
                                "Device %s online status: %s", device_id, is_online
                            )
                            self._handle_state_update(
                                device_id, {"_online": is_online}
                            )
                        elif ptn == proto["heartbeat_pattern"]:
                            _LOGGER.debug("Heartbeat received for device %s", device_id)
                    elif topic_type == "res":
                        # Response to an active get/ query (same ENL format as inf/)
                        if payload.get("enl"):
                            state_data = self._process_device_info(payload)
                            if state_data:
                                self._handle_state_update(device_id, state_data)

                except Exception as err:
                    _LOGGER.error("Error processing MQTT message: %s", err)

            subscription = await self._mqtt_client.async_subscribe(topic, message_received)
            self._mqtt_subscriptions[f"{device_id}_{topic_type}"] = subscription

    def _process_device_info(self, parsed_data: dict[str, Any]) -> dict[str, Any]:
        state_data = {}
        for param in parsed_data.get("enl", []):
            if param_id := param.get("id"):
                state_data[param_id] = param.get("data")
        return state_data
    
    def _process_reservation_info(self, parsed_data: dict[str, Any]) -> dict[str, Any]:
        return self._process_device_info(parsed_data)

    def _process_energy_data(self, parsed_data: dict[str, Any], device_id: str) -> dict[str, Any]:
        updates = {}
        config = self._device_configs.get(device_id)
        energy_keys = config.features.get("energy_data_keys", []) if config else []
        for item in parsed_data.get("egy", []):
            if not isinstance(item, dict):
                continue
            for key, value in item.items():
                if key in energy_keys and self._valid_energy_counter(value):
                    updates[key] = value
        return updates

    @staticmethod
    def _canonical_state(state, config) -> dict[str, Any]:
        """Resolve alternate wire field names on each individual report."""
        normalized = dict(state)
        aliases = config.features.get("state_aliases", {}) if config else {}
        for source, target in aliases.items():
            if source in state and target not in state:
                normalized[target] = state[source]
        return normalized

    @classmethod
    def _validated_state(cls, state: dict[str, Any], energy_keys: list[str]) -> dict[str, Any]:
        """Drop malformed counters before they can replace the last reading."""
        return {
            key: value for key, value in state.items()
            if key not in energy_keys or cls._valid_energy_counter(value)
        }

    @staticmethod
    def _valid_energy_counter(value: Any) -> bool:
        """Energy frames contain unsigned hex strings or decoded integers."""
        if isinstance(value, str):
            return re.fullmatch(r"[0-9a-fA-F]+", value) is not None
        return type(value) is int and value >= 0

    async def send_command(self, device_id: str, command: dict[str, Any]) -> bool:
        """Send command to a device via MQTT."""
        if not self._mqtt_client.connected:
            if not await self._mqtt_client.async_connect():
                return False

        if device_id not in self.devices:
            return False

        device_data = self.devices[device_id]
        proto = MQTT_DEFINITIONS["protocol"]
        
        config = self._device_configs.get(device_id)
        device_mac = device_data.get("mac")
        if not device_mac:
            return False

        set_topic = MQTT_DEFINITIONS["topics"]["set"].format(mac=device_mac)
        
        rinnai_message = build_mqtt_command_message(
            device_data, command, proto,
            command_format=config.features.get("mqtt_command_format") if config else None,
        )

        try:
            return await self._mqtt_client.async_publish(
                set_topic, json.dumps(rinnai_message), qos=1
            )
        except Exception as err:
            _LOGGER.error("Error sending MQTT command: %s", err)
            return False

    async def async_close(self) -> None:
        """Close the client connections."""
        for unsub in self._mqtt_subscriptions.values():
            if callable(unsub):
                unsub()
        self._mqtt_subscriptions.clear()
        await self._mqtt_client.async_disconnect()
