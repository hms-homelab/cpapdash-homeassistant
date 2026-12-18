"""CpapDash: an hms-cpap server's nights, live night and machines, pushed (SDD-090)."""

from __future__ import annotations

import asyncio
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.instance_id import async_get as async_get_instance_id

from .api import CpapDashBrokerAway, CpapDashClient, CpapDashError, CpapDashOwnedElsewhere
from .const import CONF_TAKEOVER, CONF_TAKEOVER_DONE, CONF_URL, DOMAIN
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

    # D4: the integration replaces MQTT for these machines. When the user
    # accepted the takeover in the config flow, the MQTT entity ids are read
    # BEFORE the claim (the claim makes hms-cpap stop its discovery, and the
    # MQTT integration then removes its own entities), and ours take them
    # over once, so history stays on the same entities.
    machines = sorted({e.get("device") for e in coordinator.snapshot.entities.values() if e.get("device")})
    take_over = entry.data.get(CONF_TAKEOVER, False) and not entry.data.get(CONF_TAKEOVER_DONE, False)
    mqtt_ids = mqtt_entity_ids(hass, coordinator) if take_over else {}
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
    if take_over:
        await adopt_mqtt_entities(hass, entry, mqtt_ids)
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_TAKEOVER_DONE: True})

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


@callback
def mqtt_machine_names(hass: HomeAssistant, coordinator: CpapDashCoordinator) -> list[str]:
    """The names of the machines that have MQTT entities, for the takeover step."""
    names: set[str] = set()
    for uid in mqtt_entity_ids(hass, coordinator):
        machine = coordinator.snapshot.entities[uid].get("device")
        if machine:
            names.add(coordinator.snapshot.devices.get(machine, {}).get("name") or machine)
    return sorted(names)


@callback
def mqtt_still_there(hass: HomeAssistant, mqtt_ids: dict[str, str]) -> set[str]:
    """The MQTT entities that still hold their registry entry or a state."""
    registry = er.async_get(hass)
    left: set[str] = set()
    for uid, entity_id in mqtt_ids.items():
        domain = entity_id.split(".", 1)[0]
        if registry.async_get_entity_id(domain, "mqtt", uid) or hass.states.get(entity_id) is not None:
            left.add(entity_id)
    return left


async def wait_mqtt_gone(hass: HomeAssistant, mqtt_ids: dict[str, str], limit: float) -> set[str]:
    """Wait until the MQTT integration has removed these entities by itself.

    Only reads: the claim makes hms-cpap stop its MQTT discovery for these
    machines, and the MQTT integration then removes its own registry entries
    and states. Returns the entity ids still there when the time is up.
    """
    if not mqtt_still_there(hass, mqtt_ids):
        return set()
    gone = asyncio.Event()

    @callback
    def check(_event: Event) -> None:
        if not mqtt_still_there(hass, mqtt_ids):
            gone.set()

    unsub_states = async_track_state_change_event(hass, list(mqtt_ids.values()), check)
    unsub_registry = hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, check)
    try:
        async with asyncio.timeout(limit):
            await gone.wait()
    except TimeoutError:
        pass
    finally:
        unsub_states()
        unsub_registry()
    return mqtt_still_there(hass, mqtt_ids)


async def adopt_mqtt_entities(hass: HomeAssistant, entry: ConfigEntry, mqtt_ids: dict[str, str]) -> None:
    """Register ours under the MQTT entities' ids, once MQTT has let them go.

    Recorder history and long-term statistics are keyed by entity id, so the
    machine's history continues on the same entities. Nothing of the MQTT
    integration's is removed here, its devices included (HACS review,
    hacs/default#15596): it removes its own once hms-cpap stops the discovery,
    and this waits for that. An id still taken after the wait falls back to a
    new id.
    """
    registry = er.async_get(hass)
    stuck = await wait_mqtt_gone(hass, mqtt_ids, MQTT_HANDOVER_WAIT) if mqtt_ids else set()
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
