"""CpapDash: an hms-cpap server's nights, live night and machines, pushed (SDD-090)."""

from __future__ import annotations

import asyncio
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.instance_id import async_get as async_get_instance_id

from .api import CpapDashBrokerAway, CpapDashClient, CpapDashError, CpapDashOwnedElsewhere
from .const import CONF_URL, DOMAIN
from .coordinator import CpapDashCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.BUTTON]

# How long a taken-over MQTT entity gets to drop its state (seconds).
MQTT_HANDOVER_WAIT = 30.0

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
    await adopt_mqtt_entities(hass, entry, coordinator, mqtt_ids)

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
    """Removing the integration gives the machines back to MQTT.

    The entity ids are freed first. Home Assistant drops this entry's registry
    entries only after this hook returns, while hms-cpap replays MQTT discovery
    the moment it releases a machine, so MQTT would otherwise find the ids
    still taken and register `_2` entities with no history.
    """
    registry = er.async_get(hass)
    for ent in er.async_entries_for_config_entry(registry, entry.entry_id):
        registry.async_remove(ent.entity_id)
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


async def wait_states_gone(hass: HomeAssistant, entity_ids: set[str], limit: float) -> set[str]:
    """Wait until none of these entities has a state; return those that still do."""
    left = {e for e in entity_ids if hass.states.get(e) is not None}
    if not left:
        return left
    gone = asyncio.Event()

    @callback
    def on_change(event: Event[EventStateChangedData]) -> None:
        if event.data["new_state"] is None:
            left.discard(event.data["entity_id"])
            if not left:
                gone.set()

    unsub = async_track_state_change_event(hass, list(left), on_change)
    try:
        async with asyncio.timeout(limit):
            await gone.wait()
    except TimeoutError:
        pass
    finally:
        unsub()
    return left


async def adopt_mqtt_entities(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: CpapDashCoordinator, mqtt_ids: dict[str, str]
) -> None:
    """Remove the MQTT entities and register ours under their entity ids.

    Recorder history and long-term statistics are keyed by entity id, so the
    machine's history continues on the same entities.

    The registry will not hand out an id that still has a state, and a removed
    MQTT entity drops its state a little after its registry entry goes. So all
    of them are removed first, their states are waited out, and only then are
    ours registered.
    """
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    for entity_id in mqtt_ids.values():
        old = registry.async_get(entity_id)
        if old is not None and old.platform == "mqtt":
            registry.async_remove(entity_id)
    stuck = await wait_states_gone(hass, set(mqtt_ids.values()), MQTT_HANDOVER_WAIT)
    if stuck:
        _LOGGER.warning(
            "These MQTT entities did not go away, so their CpapDash entities get new entity ids "
            "and start a new history: %s", ", ".join(sorted(stuck))
        )
    for uid, entity_id in mqtt_ids.items():
        domain, object_id = entity_id.split(".", 1)
        if registry.async_get_entity_id(domain, DOMAIN, uid):
            continue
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
