"""A small client for one hms-cpap server's HTTP API and its push route."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
import json
import time
from typing import Any

import aiohttp

from .const import PING_INTERVAL_S, PONG_TIMEOUT_S, REQUIRED_FEATURE, WATCH_PATH


class CpapDashError(Exception):
    """hms-cpap could not be reached or answered something unusable."""


class CpapDashUnsupported(CpapDashError):
    """hms-cpap answered, but is too old for this integration."""


@dataclass(frozen=True)
class ServerInfo:
    """What the config flow needs to know about a server."""

    server_id: str
    name: str
    version: str
    features: frozenset[str]


def normalize_url(url: str) -> str:
    """A typed URL with its scheme, without a trailing slash."""
    url = url.strip()
    if "://" not in url:
        url = f"http://{url}"
    return url.rstrip("/")


class CpapDashClient:
    """Reads one hms-cpap server. The session belongs to Home Assistant."""

    def __init__(self, session: aiohttp.ClientSession, url: str) -> None:
        self._session = session
        self.url = normalize_url(url)

    async def _get(self, path: str) -> Any:
        try:
            async with self._session.get(
                f"{self.url}{path}", timeout=aiohttp.ClientTimeout(total=15)
            ) as resp:
                if resp.status != 200:
                    raise CpapDashError(f"GET {path} answered {resp.status}")
                return await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, json.JSONDecodeError) as err:
            raise CpapDashError(f"GET {path}: {err}") from err

    async def _post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        try:
            async with self._session.post(
                f"{self.url}{path}", json=body or {}, timeout=aiohttp.ClientTimeout(total=30)
            ) as resp:
                text = await resp.text()
                if resp.status >= 400:
                    raise CpapDashError(f"POST {path} answered {resp.status}: {text[:200]}")
                return json.loads(text) if text else {}
        except (aiohttp.ClientError, TimeoutError, json.JSONDecodeError) as err:
            raise CpapDashError(f"POST {path}: {err}") from err

    async def server_info(self) -> ServerInfo:
        """Who this server is, and whether it serves the push route."""
        caps = await self._get("/api/capabilities")
        config = await self._get("/api/config")
        # hms-cpap sends features as flags: {"pdf_reports": true, "ha_watch": true, ...}
        raw = caps.get("features") or {}
        if isinstance(raw, dict):
            features = frozenset(name for name, on in raw.items() if on is True)
        else:
            features = frozenset(raw)
        server_id = str(config.get("device_id") or "").strip()
        if not server_id:
            raise CpapDashError("/api/config has no device_id")
        info = ServerInfo(
            server_id=server_id,
            name=str(config.get("device_name") or "CpapDash"),
            version=str(caps.get("version") or ""),
            features=features,
        )
        if REQUIRED_FEATURE not in features:
            raise CpapDashUnsupported(
                f"hms-cpap {info.version or '(unknown)'} does not list '{REQUIRED_FEATURE}'"
            )
        return info

    async def action(self, path: str, body: dict[str, Any] | None = None) -> Any:
        """One of the server's action routes (sync now, read now, ...)."""
        return await self._post(path, body)

    async def watch(self, hello: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        """The push route: a snapshot frame first, then one frame per change.

        Sends `hello` on connect, then a ping every PING_INTERVAL_S that the
        server answers with a pong; the server uses them to show whether the
        integration is there (plan 3b). Pongs are consumed here; every other
        frame is yielded. Ends when the server closes the socket, the link
        drops, or a ping goes unanswered for PONG_TIMEOUT_S; the coordinator
        then reconnects and reads a fresh snapshot.
        """
        ws_url = self.url.replace("http://", "ws://", 1).replace("https://", "wss://", 1)
        try:
            async with self._session.ws_connect(f"{ws_url}{WATCH_PATH}") as ws:
                await ws.send_json({"t": "hello", **hello})
                state = {"seq": 0, "answered": time.monotonic()}

                async def pinger() -> None:
                    while not ws.closed:
                        await asyncio.sleep(PING_INTERVAL_S)
                        if time.monotonic() - state["answered"] > PONG_TIMEOUT_S:
                            await ws.close()
                            return
                        state["seq"] += 1
                        await ws.send_json({"t": "ping", "seq": state["seq"]})

                ping_task = asyncio.create_task(pinger())
                try:
                    async for msg in ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            try:
                                frame = json.loads(msg.data)
                            except json.JSONDecodeError:
                                continue
                            if not isinstance(frame, dict):
                                continue
                            if frame.get("t") == "pong":
                                state["answered"] = time.monotonic()
                                continue
                            yield frame
                        elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            break
                finally:
                    ping_task.cancel()
        except aiohttp.ClientError as err:
            raise CpapDashError(f"watch: {err}") from err
