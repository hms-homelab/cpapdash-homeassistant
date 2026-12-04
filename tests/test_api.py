"""The HTTP client against a mocked hms-cpap (no fake client)."""

from __future__ import annotations

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.cpapdash.api import (
    CpapDashBrokerAway,
    CpapDashClient,
    CpapDashError,
    CpapDashOwnedElsewhere,
    CpapDashUnsupported,
    normalize_url,
)

URL = "http://hms.test:8893"


def _client(hass: HomeAssistant) -> CpapDashClient:
    return CpapDashClient(async_get_clientsession(hass), URL)


def test_normalize_url() -> None:
    assert normalize_url("hms.test:8893/") == "http://hms.test:8893"
    assert normalize_url(" https://hms.test ") == "https://hms.test"


async def test_server_info_reads_flags_and_identity(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{URL}/api/capabilities", json={"version": "7.9.0", "features": {"ha_watch": True, "pdf_reports": False}})
    aioclient_mock.get(f"{URL}/api/config", json={"device_id": "cpapdash_test01", "device_name": "Bedroom"})
    info = await _client(hass).server_info()
    assert info.server_id == "cpapdash_test01"
    assert info.name == "Bedroom"
    assert info.version == "7.9.0"
    assert info.features == frozenset({"ha_watch"})   # a false flag is not a feature


async def test_server_without_the_route_is_too_old(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{URL}/api/capabilities", json={"version": "7.7.0", "features": {"pdf_reports": True}})
    aioclient_mock.get(f"{URL}/api/config", json={"device_id": "cpapdash_test01"})
    with pytest.raises(CpapDashUnsupported):
        await _client(hass).server_info()


async def test_server_without_an_id_is_refused(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{URL}/api/capabilities", json={"features": {"ha_watch": True}})
    aioclient_mock.get(f"{URL}/api/config", json={})
    with pytest.raises(CpapDashError):
        await _client(hass).server_info()


async def test_an_error_status_is_an_error(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.get(f"{URL}/api/capabilities", status=500)
    with pytest.raises(CpapDashError):
        await _client(hass).server_info()


async def test_claim_ok(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.put(f"{URL}/api/ha/owner", json={"ok": True})
    await _client(hass).claim(["m1"], "ha-1", "Home")
    assert aioclient_mock.mock_calls[0][2] == {"machines": ["m1"], "ha_id": "ha-1", "name": "Home"}


async def test_claim_owned_elsewhere(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.put(f"{URL}/api/ha/owner", status=409, json={"ok": False, "owner": "Cabin", "error": "owned by Cabin"})
    with pytest.raises(CpapDashOwnedElsewhere) as err:
        await _client(hass).claim(["m1"], "ha-2", "Home")
    assert err.value.owner == "Cabin"


async def test_claim_broker_away(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.put(f"{URL}/api/ha/owner", status=503, json={"ok": False, "error": "broker away"})
    with pytest.raises(CpapDashBrokerAway):
        await _client(hass).claim(["m1"], "ha-1", "Home")


async def test_claim_other_error(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.put(f"{URL}/api/ha/owner", status=400, json={"ok": False, "error": "machines and ha_id are required"})
    with pytest.raises(CpapDashError):
        await _client(hass).claim([], "ha-1", "Home")


async def test_release(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.delete(f"{URL}/api/ha/owner", json={"ok": True})
    await _client(hass).release("ha-1")
    assert aioclient_mock.mock_calls[0][2] == {"ha_id": "ha-1"}


async def test_release_error(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.delete(f"{URL}/api/ha/owner", status=500)
    with pytest.raises(CpapDashError):
        await _client(hass).release("ha-1")


async def test_action_posts_and_reads_the_answer(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.post(f"{URL}/api/sync/now", json={"status": "queued"})
    assert await _client(hass).action("/api/sync/now") == {"status": "queued"}


async def test_action_error(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    aioclient_mock.post(f"{URL}/api/sync/now", status=409, text="busy")
    with pytest.raises(CpapDashError):
        await _client(hass).action("/api/sync/now")
