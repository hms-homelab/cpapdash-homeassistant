"""Shared fixtures: a fake hms-cpap behind the client."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
import copy
from typing import Any
from unittest.mock import patch

import pytest

from custom_components.cpapdash.api import ServerInfo

pytest_plugins = "pytest_homeassistant_custom_component"

SERVER_ID = "cpapdash_test01"

SNAPSHOT: dict[str, Any] = {
    "t": "snapshot",
    "server": {"id": SERVER_ID, "name": "Test hms-cpap", "version": "7.9.0"},
    "devices": [
        {"id": SERVER_ID, "name": "hms-cpap", "manufacturer": "CpapDash", "model": "hms-cpap",
         "sw_version": "7.9.0"},
        {"id": "resmed_test0000001", "name": "AirSense 10", "manufacturer": "ResMed",
         "model": "AirSense 10 AutoSet", "serial": "TEST0000001", "via": SERVER_ID},
    ],
    "entities": [
        {"uid": "resmed_test0000001_ahi", "component": "sensor", "name": "AHI",
         "device": "resmed_test0000001", "unit": "events/h", "state_class": "measurement",
         "state": "1.4"},
        {"uid": "resmed_test0000001_session_active", "component": "binary_sensor",
         "name": "Session active", "device": "resmed_test0000001", "on": "ON", "off": "OFF",
         "state": "OFF"},
    ],
    "actions": [
        {"id": "sync_now", "name": "Sync now", "device": SERVER_ID, "method": "POST",
         "path": "/api/sync/now"},
    ],
}

INFO = ServerInfo(server_id=SERVER_ID, name="Test hms-cpap", version="7.9.0",
                  features=frozenset({"ha_watch"}))


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


class FakeWatch:
    """Feeds frames to the coordinator: the snapshot first, then whatever a test pushes."""

    def __init__(self) -> None:
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        # A copy, as a real socket's frame is freshly parsed JSON: the
        # coordinator updates the entity dicts it keeps.
        self.queue.put_nowait(copy.deepcopy(SNAPSHOT))
        self.actions: list[tuple[str, Any]] = []
        self.hellos: list[dict[str, Any]] = []
        self.claims: list[tuple[list[str], str, str]] = []
        self.releases: list[str] = []
        self.claim_error: Exception | None = None
        # What the claim sets off elsewhere: hms-cpap stops the machines' MQTT
        # discovery, and the MQTT integration then removes its own entities.
        self.on_claim: Callable[[], None] | None = None

    async def claim(self, machines: list[str], ha_id: str, name: str) -> None:
        if self.claim_error:
            raise self.claim_error
        self.claims.append((machines, ha_id, name))
        if self.on_claim:
            self.on_claim()

    async def release(self, ha_id: str) -> None:
        self.releases.append(ha_id)

    async def watch(self, hello: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        self.hellos.append(hello)
        while True:
            yield await self.queue.get()

    async def action(self, path: str, body: Any = None) -> Any:
        self.actions.append((path, body))
        return {"ok": True}


@pytest.fixture
def fake_server():
    fake = FakeWatch()
    with (
        patch("custom_components.cpapdash.api.CpapDashClient.server_info", return_value=INFO),
        patch("custom_components.cpapdash.api.CpapDashClient.watch",
              lambda self, hello: fake.watch(hello)),
        patch("custom_components.cpapdash.api.CpapDashClient.action",
              lambda self, path, body=None: fake.action(path, body)),
        patch("custom_components.cpapdash.api.CpapDashClient.claim",
              lambda self, machines, ha_id, name: fake.claim(machines, ha_id, name)),
        patch("custom_components.cpapdash.api.CpapDashClient.release",
              lambda self, ha_id: fake.release(ha_id)),
    ):
        yield fake
