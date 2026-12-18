"""Config flow: a typed URL, the add-on's own announcement, or mDNS (SDD-090 D5)."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.hassio import HassioServiceInfo
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from . import mqtt_machine_names
from .api import CpapDashClient, CpapDashError, CpapDashUnsupported, ServerInfo, normalize_url
from .const import CONF_TAKEOVER, CONF_URL, DEFAULT_PORT, DOMAIN
from .coordinator import CpapDashCoordinator

# How long the takeover step waits for the server's snapshot (seconds).
TAKEOVER_SNAPSHOT_TIMEOUT = 10


class CpapDashConfigFlow(ConfigFlow, domain=DOMAIN):
    """One config entry per hms-cpap server."""

    VERSION = 1

    def __init__(self) -> None:
        self._url: str | None = None
        self._info: ServerInfo | None = None
        self._machines: list[str] = []

    async def _probe(self, url: str) -> tuple[ServerInfo | None, str | None]:
        client = CpapDashClient(async_get_clientsession(self.hass), url)
        try:
            return await client.server_info(), None
        except CpapDashUnsupported:
            return None, "unsupported"
        except CpapDashError:
            return None, "cannot_connect"

    async def _create(self, takeover: bool = False) -> ConfigFlowResult:
        assert self._url and self._info
        return self.async_create_entry(
            title=self._info.name, data={CONF_URL: self._url, CONF_TAKEOVER: takeover}
        )

    async def _mqtt_machines(self) -> list[str]:
        """The server's machines that already have MQTT entities here, by name.

        One snapshot from the watch route says which entities the server
        describes; the MQTT ones among them are looked up read-only.
        """
        assert self._url
        coordinator = CpapDashCoordinator(self.hass, CpapDashClient(async_get_clientsession(self.hass), self._url))
        try:
            await coordinator.async_start(first_snapshot_timeout=TAKEOVER_SNAPSHOT_TIMEOUT)
        except CpapDashError:
            return []
        try:
            return mqtt_machine_names(self.hass, coordinator)
        finally:
            await coordinator.async_stop()

    async def _after_server(self) -> ConfigFlowResult:
        """The takeover step when there is something to take over, else the entry."""
        self._machines = await self._mqtt_machines()
        if not self._machines:
            return await self._create()
        return await self.async_step_takeover()

    async def async_step_takeover(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask whether these machines' MQTT entity ids, and their history, move here."""
        return self.async_show_menu(
            step_id="takeover",
            menu_options=["takeover_accept", "takeover_decline"],
            description_placeholders={"machines": ", ".join(self._machines)},
        )

    async def async_step_takeover_accept(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._create(takeover=True)

    async def async_step_takeover_decline(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._create(takeover=False)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """A URL typed by hand."""
        errors: dict[str, str] = {}
        if user_input is not None:
            url = normalize_url(user_input[CONF_URL])
            info, error = await self._probe(url)
            if info:
                await self.async_set_unique_id(info.server_id)
                self._abort_if_unique_id_configured(updates={CONF_URL: url})
                self._url, self._info = url, info
                return await self._after_server()
            errors["base"] = error or "cannot_connect"
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_URL, default=f"http://homeassistant.local:{DEFAULT_PORT}"): str}
            ),
            errors=errors,
        )

    async def async_step_hassio(self, discovery_info: HassioServiceInfo) -> ConfigFlowResult:
        """The CpapDash add-on announced itself through the Supervisor."""
        host = discovery_info.config.get("host")
        port = discovery_info.config.get("port", DEFAULT_PORT)
        if not host:
            return self.async_abort(reason="cannot_connect")
        return await self._discovered(f"http://{host}:{port}")

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """A native or Docker hms-cpap advertising _cpapdash._tcp on the LAN."""
        host = discovery_info.host
        if ":" in host:  # IPv6 literal
            host = f"[{host}]"
        return await self._discovered(f"http://{host}:{discovery_info.port or DEFAULT_PORT}")

    async def _discovered(self, url: str) -> ConfigFlowResult:
        info, error = await self._probe(url)
        if not info:
            return self.async_abort(reason=error or "cannot_connect")
        await self.async_set_unique_id(info.server_id)
        self._abort_if_unique_id_configured(updates={CONF_URL: url})
        self._url, self._info = url, info
        self.context["title_placeholders"] = {"name": info.name}
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask once before adding a server that was found."""
        assert self._url and self._info
        if user_input is not None:
            return await self._after_server()
        return self.async_show_form(
            step_id="discovery_confirm",
            description_placeholders={"name": self._info.name, "url": self._url},
        )
