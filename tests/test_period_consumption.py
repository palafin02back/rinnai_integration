"""Exercise gas/water chart totals through the coordinator refresh path."""
from datetime import datetime
import importlib
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from .test_client_energy import client_env


@pytest.mark.asyncio
async def test_cost_totals_keep_history_and_fallback(client_env, monkeypatch):
    for name, attr, value in [
        ("homeassistant.exceptions", "HomeAssistantError", Exception),
        ("homeassistant.helpers.storage", "Store", object),
        ("homeassistant.helpers.update_coordinator", "DataUpdateCoordinator", object),
        ("homeassistant.util", "dt", SimpleNamespace(now=lambda: datetime(2026, 1, 2))),
    ]:
        mod = ModuleType(name)
        setattr(mod, attr, value)
        monkeypatch.setitem(sys.modules, name, mod)
    module = importlib.import_module("custom_components.rinnai.coordinator")
    coord = object.__new__(module.RinnaiCoordinator)
    readings = {"monthlyWaterConsumption": 4}
    coord._devices = {"id": SimpleNamespace(
        state=SimpleNamespace(raw_data=readings),
        config=SimpleNamespace(supported_requests=["air_consumption", "gas_water_consumption"],
                               features={"gas_water_period_totals": True}),
    )}
    coord._inject_daily_statistics = AsyncMock()

    async def request(device_id, name, **kwargs):
        assert device_id == "id"
        if name == "air_consumption":
            return {"airConsumption": {"1": [2, 3], "3": [32]}[kwargs["type"]]}
        assert name == "gas_water_consumption"
        period, resource = kwargs["date_type"], kwargs["search_type"]
        assert kwargs["date"] == {"1": "2026-01-02", "2": "2026-01", "3": "2026"}[period]
        return {"consumption": [90], "total": {
            ("1", "1"): "1.25", ("1", "2"): "0", ("2", "1"): "7",
            ("2", "2"): "nan", ("3", "1"): None, ("3", "2"): "12.3",
        }[period, resource]}

    coord.client = SimpleNamespace(perform_request=AsyncMock(side_effect=request))
    await coord._fetch_consumption_data("id")
    coord._inject_daily_statistics.assert_awaited_once_with("id", [2, 3])
    assert readings == {
        "todayGasConsumption": 1.25, "yesterdayGasConsumption": 2,
        "monthlyGasConsumption": 7, "yearlyGasConsumption": 32,
        "todayWaterConsumption": 0, "monthlyWaterConsumption": 4,
        "yearlyWaterConsumption": 12.3,
    }
