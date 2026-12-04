"""CpapDash: an hms-cpap server's nights, live night and machines, pushed (SDD-090)."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import CpapDashClient, CpapDashError
from .const import CONF_URL, DOMAIN
from .coordinator import CpapDashCoordinator

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON]

type CpapDashConfigEntry = ConfigEntry[CpapDashCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: CpapDashConfigEntry) -> bool:
    client = CpapDashClient(async_get_clientsession(hass), entry.data[CONF_URL])
    coordinator = CpapDashCoordinator(hass, client)
    try:
        await coordinator.async_start()
    except CpapDashError as err:
        raise ConfigEntryNotReady(str(err)) from err
    entry.runtime_data = coordinator

    # Devices first (registered before the platforms' own snapshot listeners),
    # so every entity finds its device and each machine its server.
    @callback
    def sync_devices() -> None:
        async_sync_devices(hass, entry, coordinator)

    sync_devices()
    entry.async_on_unload(coordinator.async_add_snapshot_listener(sync_devices))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


@callback
def async_sync_devices(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: CpapDashCoordinator
) -> None:
    """Register the server's devices; a device with `via` is linked to that one."""
    registry = dr.async_get(hass)
    devices = coordinator.snapshot.devices
    # Devices without `via` first, so a machine's server already has an id.
    for dev in sorted(devices.values(), key=lambda d: bool(d.get("via"))):
        via_id = None
        if dev.get("via") in devices:
            via = registry.async_get_device_by_identifier((DOMAIN, dev["via"]), entry.entry_id)
            via_id = via.id if via else None
        registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, dev["id"])},
            name=dev.get("name"),
            manufacturer=dev.get("manufacturer"),
            model=dev.get("model"),
            serial_number=dev.get("serial"),
            sw_version=dev.get("sw_version"),
            via_device_id=via_id,
        )


async def async_unload_entry(hass: HomeAssistant, entry: CpapDashConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_stop()
    return unloaded
