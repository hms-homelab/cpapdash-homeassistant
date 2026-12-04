"""The push coordinator: one watch socket per server, no polling (SDD-090 D6)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
import logging
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback

from .api import CpapDashClient, CpapDashError
from .const import RECONNECT_MAX_S, RECONNECT_MIN_S

_LOGGER = logging.getLogger(__name__)


@dataclass
class Snapshot:
    """The server's devices, entities and actions as last described."""

    server: dict[str, Any] = field(default_factory=dict)
    devices: dict[str, dict[str, Any]] = field(default_factory=dict)
    entities: dict[str, dict[str, Any]] = field(default_factory=dict)
    actions: dict[str, dict[str, Any]] = field(default_factory=dict)


class CpapDashCoordinator:
    """Keeps the latest snapshot and tells entities when their state changes.

    The server sends a snapshot on connect, then one frame per change. A
    dropped link marks everything unavailable and reconnects with a backoff;
    the snapshot that follows the reconnect is the truth again.
    """

    def __init__(self, hass: HomeAssistant, client: CpapDashClient) -> None:
        self.hass = hass
        self.client = client
        self.snapshot = Snapshot()
        self.connected = False
        self._first = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._entity_listeners: dict[str, list[Callable[[], None]]] = {}
        self._snapshot_listeners: list[Callable[[], None]] = []

    # -- lifecycle -----------------------------------------------------------

    async def async_start(self, first_snapshot_timeout: float = 30) -> None:
        """Connect, and wait for the first snapshot so platforms can set up."""
        self._task = self.hass.async_create_background_task(self._run(), "cpapdash watch")
        try:
            async with asyncio.timeout(first_snapshot_timeout):
                await self._first.wait()
        except TimeoutError as err:
            await self.async_stop()
            raise CpapDashError("no snapshot from the watch route") from err

    async def async_stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _hello(self) -> dict[str, Any]:
        """Who is connecting: this Home Assistant and this integration's version."""
        from homeassistant.helpers.instance_id import async_get as async_get_instance_id
        from homeassistant.loader import async_get_integration

        from .const import DOMAIN

        integration = await async_get_integration(self.hass, DOMAIN)
        return {
            "ha_id": await async_get_instance_id(self.hass),
            "version": str(integration.version or ""),
        }

    async def _run(self) -> None:
        delay = RECONNECT_MIN_S
        hello = await self._hello()
        while True:
            try:
                async for frame in self.client.watch(hello):
                    self._handle(frame)
                    delay = RECONNECT_MIN_S
            except CpapDashError as err:
                _LOGGER.debug("watch dropped: %s", err)
            if self.connected:
                self.connected = False
                self._notify_all()
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX_S)

    # -- frames --------------------------------------------------------------

    @callback
    def _handle(self, frame: dict[str, Any]) -> None:
        kind = frame.get("t")
        if kind == "snapshot":
            self.snapshot = Snapshot(
                server=frame.get("server") or {},
                devices={d["id"]: d for d in frame.get("devices") or [] if "id" in d},
                entities={e["uid"]: e for e in frame.get("entities") or [] if "uid" in e},
                actions={a["id"]: a for a in frame.get("actions") or [] if "id" in a},
            )
            self.connected = True
            self._first.set()
            for listener in list(self._snapshot_listeners):
                listener()
            self._notify_all()
        elif kind == "state":
            ent = self.snapshot.entities.get(frame.get("uid", ""))
            if ent is None:
                return
            ent["state"] = frame.get("state")
            if "attrs" in frame:
                ent["attrs"] = frame.get("attrs") or {}
            self._notify(ent["uid"])
        elif kind == "available":
            uid = frame.get("uid")
            dev = frame.get("device")
            avail = bool(frame.get("available", True))
            for ent in self.snapshot.entities.values():
                if ent["uid"] == uid or (dev and ent.get("device") == dev):
                    ent["available"] = avail
                    self._notify(ent["uid"])

    # -- listeners -----------------------------------------------------------

    @callback
    def async_add_entity_listener(self, uid: str, listener: Callable[[], None]) -> CALLBACK_TYPE:
        self._entity_listeners.setdefault(uid, []).append(listener)

        @callback
        def remove() -> None:
            self._entity_listeners.get(uid, []).remove(listener)

        return remove

    @callback
    def async_add_snapshot_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        self._snapshot_listeners.append(listener)

        @callback
        def remove() -> None:
            self._snapshot_listeners.remove(listener)

        return remove

    @callback
    def _notify(self, uid: str) -> None:
        for listener in list(self._entity_listeners.get(uid, [])):
            listener()

    @callback
    def _notify_all(self) -> None:
        for uid in list(self._entity_listeners):
            self._notify(uid)
