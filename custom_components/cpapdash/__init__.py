"""CpapDash: an hms-cpap server's nights, live night and machines, pushed (SDD-090)."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.instance_id import async_get as async_get_instance_id

from .api import CpapDashBrokerAway, CpapDashClient, CpapDashError, CpapDashOwnedElsewhere
from .const import CONF_URL, DOMAIN
from .coordinator import CpapDashCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON]

type CpapDashConfigEntry = ConfigEntry[CpapDashCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: CpapDashConfigEntry) -> bool:
    client = CpapDashClient(async_get_clientsession(hass), entry.data[CONF_URL])
    coordinator = CpapDashCoordinator(hass, client)
    try:
        await coordinator.async_start()
    except CpapDashError as err:
        raise ConfigEntryNotReady(str(err)) from err

    # D4: the integration replaces MQTT for these machines. The MQTT entity
    # ids are read BEFORE the claim (the claim makes the MQTT integration
    # remove them), then taken over, so history stays on the same entities.
    machines = sorted({e.get("device") for e in coordinator.snapshot.entities.values() if e.get("device")})
    mqtt_ids = mqtt_entity_ids(hass, coordinator)
    try:
        await client.claim(machines, await async_get_instance_id(hass), hass.config.location_name or "Home Assistant")
    except CpapDashOwnedElsewhere as err:
        await coordinator.async_stop()
        raise ConfigEntryError(str(err)) from err
    except CpapDashBrokerAway as err:
        await coordinator.async_stop()
        raise ConfigEntryNotReady(str(err)) from err
    except CpapDashError as err:
        await coordinator.async_stop()
        raise ConfigEntryNotReady(str(err)) from err
    adopt_mqtt_entities(hass, entry, coordinator, mqtt_ids)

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


async def async_unload_entry(hass: HomeAssistant, entry: CpapDashConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_stop()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Removing the integration gives the machines back to MQTT."""
    client = CpapDashClient(async_get_clientsession(hass), entry.data[CONF_URL])
    try:
        await client.release(await async_get_instance_id(hass))
    except CpapDashError as err:
        _LOGGER.warning(
            "Could not give the machines back to MQTT (%s). Press Send over MQTT again "
            "on the CpapDash Devices page.", err
        )


@callback
def mqtt_entity_ids(hass: HomeAssistant, coordinator: CpapDashCoordinator) -> dict[str, str]:
    """unique_id -> entity_id of the MQTT entities this server describes."""
    registry = er.async_get(hass)
    found: dict[str, str] = {}
    for uid, ent in coordinator.snapshot.entities.items():
        domain = ent.get("component")
        if not domain:
            continue
        entity_id = registry.async_get_entity_id(domain, "mqtt", uid)
        if entity_id:
            found[uid] = entity_id
    return found


@callback
def adopt_mqtt_entities(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: CpapDashCoordinator, mqtt_ids: dict[str, str]
) -> None:
    """Remove the MQTT entities and register ours under their entity ids.

    Recorder history and long-term statistics are keyed by entity id, so the
    machine's history continues on the same entities.
    """
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    for uid, entity_id in mqtt_ids.items():
        old = registry.async_get(entity_id)
        if old is not None and old.platform == "mqtt":
            registry.async_remove(entity_id)
        domain, object_id = entity_id.split(".", 1)
        if registry.async_get_entity_id(domain, DOMAIN, uid):
            continue
        if registry.async_get(entity_id) is not None:
            continue   # the id is taken by something else; ours gets its own
        registry.async_get_or_create(
            domain, DOMAIN, uid, suggested_object_id=object_id, config_entry=entry
        )
    # The MQTT devices of these machines, now empty, go too.
    for machine in {e.get("device") for e in coordinator.snapshot.entities.values() if e.get("device")}:
        for device in list(devices.devices.values()):
            if ("mqtt", machine) in device.identifiers and not er.async_entries_for_device(
                registry, device.id, include_disabled_entities=True
            ):
                devices.async_remove_device(device.id)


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
