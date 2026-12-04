"""The config flow: typed URL, too-old server, unreachable server, discovery."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.hassio import HassioServiceInfo

from custom_components.cpapdash.api import CpapDashError, CpapDashUnsupported
from custom_components.cpapdash.const import DOMAIN

from .conftest import INFO, SERVER_ID

PROBE = "custom_components.cpapdash.api.CpapDashClient.server_info"


async def test_user_url_creates_entry(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    with patch(PROBE, return_value=INFO), patch(
        "custom_components.cpapdash.async_setup_entry", return_value=True
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"url": "192.168.1.20:8893/"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"url": "http://192.168.1.20:8893"}
    assert result["result"].unique_id == SERVER_ID


async def test_user_url_too_old(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(PROBE, side_effect=CpapDashUnsupported("old")):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"url": "http://192.168.1.20:8893"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unsupported"}


async def test_user_url_unreachable(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(PROBE, side_effect=CpapDashError("down")):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"url": "http://192.168.1.20:8893"}
        )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_zeroconf_discovery_asks_then_creates(hass: HomeAssistant) -> None:
    """A native hms-cpap advertising _cpapdash._tcp with kind=hms-cpap."""
    from ipaddress import ip_address

    from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

    info = ZeroconfServiceInfo(
        ip_address=ip_address("192.0.2.20"),
        ip_addresses=[ip_address("192.0.2.20")],
        hostname="Bedroom.local.",
        name="Bedroom._cpapdash._tcp.local.",
        port=8893,
        type="_cpapdash._tcp.local.",
        properties={"kind": "hms-cpap", "install_id": SERVER_ID, "version": "7.9.0"},
    )
    with patch(PROBE, return_value=INFO):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_ZEROCONF}, data=info
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "discovery_confirm"
    with patch("custom_components.cpapdash.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"url": "http://192.0.2.20:8893"}


async def test_addon_discovery_asks_then_creates(hass: HomeAssistant) -> None:
    info = HassioServiceInfo(
        config={"host": "a0d7b954-cpapdash", "port": 8893},
        name="CpapDash", slug="a0d7b954_cpapdash", uuid="1234",
    )
    with patch(PROBE, return_value=INFO):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_HASSIO}, data=info
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "discovery_confirm"
    with patch("custom_components.cpapdash.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"url": "http://a0d7b954-cpapdash:8893"}
