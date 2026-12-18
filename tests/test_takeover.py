"""D4: the integration takes a machine over from MQTT, keeping its entity ids."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
import asyncio
from unittest.mock import patch

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.instance_id import async_get as async_get_instance_id
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.cpapdash.api import CpapDashBrokerAway, CpapDashOwnedElsewhere
from custom_components.cpapdash.const import DOMAIN

from .conftest import SERVER_ID

AHI = "resmed_test0000001_ahi"


def _entry(hass: HomeAssistant, takeover: bool = True) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=SERVER_ID, data={"url": "http://x:8893", "takeover": takeover}
    )
    entry.add_to_hass(hass)
    return entry


def _mqtt_lets_go(hass: HomeAssistant, *entity_ids: str):
    """The MQTT integration removing its own entities once discovery stops."""
    return lambda: [er.async_get(hass).async_remove(e) for e in entity_ids]


async def test_setup_claims_the_machines(hass: HomeAssistant, fake_server) -> None:
    hass.config.location_name = "Home"
    entry = _entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert len(fake_server.claims) == 1
    machines, ha_id, name = fake_server.claims[0]
    assert machines == ["resmed_test0000001"]
    assert ha_id == await async_get_instance_id(hass)
    assert name == "Home"


async def test_mqtt_entities_are_taken_over_with_their_entity_ids(hass: HomeAssistant, fake_server) -> None:
    registry = er.async_get(hass)
    # As MQTT discovery left it: same unique_id, its own (customised) entity id.
    mqtt_entry = MockConfigEntry(domain="mqtt")
    mqtt_entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt_entry.entry_id, identifiers={("mqtt", "resmed_test0000001")}
    )
    old = registry.async_get_or_create("sensor", "mqtt", AHI, suggested_object_id="bedroom_cpap_ahi",
                                       device_id=device.id, config_entry=mqtt_entry)
    assert old.entity_id == "sensor.bedroom_cpap_ahi"
    real_remove = registry.async_remove
    fake_server.on_claim = lambda: real_remove("sensor.bedroom_cpap_ahi")
    removed_by_us: list[str] = []
    entry = _entry(hass)
    with patch.object(registry, "async_remove", side_effect=lambda e: removed_by_us.append(e)):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert removed_by_us == [], "only the MQTT integration removes MQTT's entries"
    assert registry.async_get_entity_id("sensor", "mqtt", AHI) is None
    assert registry.async_get_entity_id("sensor", DOMAIN, AHI) == "sensor.bedroom_cpap_ahi"
    assert hass.states.get("sensor.bedroom_cpap_ahi").state == "1.4"
    # the MQTT device is the MQTT integration's to remove, not ours
    assert dr.async_get(hass).async_get(device.id) is not None
    # done once
    assert entry.data["takeover_done"] is True


async def test_declined_takes_nothing_over(hass: HomeAssistant, fake_server) -> None:
    registry = er.async_get(hass)
    registry.async_get_or_create("sensor", "mqtt", AHI, suggested_object_id="bedroom_cpap_ahi")
    hass.states.async_set("sensor.bedroom_cpap_ahi", "2.1")
    entry = _entry(hass, takeover=False)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    ours = registry.async_get_entity_id("sensor", DOMAIN, AHI)
    assert ours and ours != "sensor.bedroom_cpap_ahi"
    assert hass.states.get(ours).state == "1.4"
    assert registry.async_get_entity_id("sensor", "mqtt", AHI) == "sensor.bedroom_cpap_ahi"
    assert "takeover_done" not in entry.data


async def test_the_takeover_runs_once(hass: HomeAssistant, fake_server) -> None:
    registry = er.async_get(hass)
    registry.async_get_or_create("sensor", "mqtt", AHI, suggested_object_id="bedroom_cpap_ahi")
    entry = MockConfigEntry(domain=DOMAIN, unique_id=SERVER_ID,
                            data={"url": "http://x:8893", "takeover": True, "takeover_done": True})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get_entity_id("sensor", DOMAIN, AHI) != "sensor.bedroom_cpap_ahi"


async def test_an_entry_from_before_the_step_takes_nothing_over(hass: HomeAssistant, fake_server) -> None:
    registry = er.async_get(hass)
    registry.async_get_or_create("sensor", "mqtt", AHI, suggested_object_id="bedroom_cpap_ahi")
    entry = MockConfigEntry(domain=DOMAIN, unique_id=SERVER_ID, data={"url": "http://x:8893"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get_entity_id("sensor", "mqtt", AHI) == "sensor.bedroom_cpap_ahi"


def _live_mqtt_entity(hass: HomeAssistant, object_id: str) -> str:
    """An MQTT entity as a running Home Assistant has it: registered AND with a
    state. Like a real entity, its state goes only once the registry's removal
    event reaches it, not at the moment the registry entry is removed."""
    registry = er.async_get(hass)
    entity_id = registry.async_get_or_create("sensor", "mqtt", AHI, suggested_object_id=object_id).entity_id
    hass.states.async_set(entity_id, "2.1")

    # As Entity._async_registry_updated does: a task that awaits before the
    # state is removed, so the removal lands after the registry call returns.
    async def remove_later() -> None:
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        hass.states.async_remove(entity_id)

    @callback
    def on_registry(event) -> None:
        if event.data["action"] == "remove" and event.data["entity_id"] == entity_id:
            hass.async_create_task(remove_later())

    hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, on_registry)
    return entity_id


async def test_a_live_mqtt_entity_keeps_its_entity_id(hass: HomeAssistant, fake_server) -> None:
    # The registry refuses an id that still has a state, so taking the id over
    # before the MQTT entity's state has gone gave ours "_2" on a real HA.
    entity_id = _live_mqtt_entity(hass, "bedroom_cpap_ahi")
    fake_server.on_claim = _mqtt_lets_go(hass, entity_id)
    entry = _entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("sensor", DOMAIN, AHI) == entity_id
    assert hass.states.get("sensor.bedroom_cpap_ahi_2") is None
    assert hass.states.get(entity_id).state == "1.4"


async def test_an_mqtt_state_that_never_goes_leaves_ours_its_own_id(
    hass: HomeAssistant, fake_server, caplog
) -> None:
    # A state nothing removes: after the wait ours is registered anyway, under
    # an id of its own, and the log says which entity could not be taken over.
    registry = er.async_get(hass)
    registry.async_get_or_create("sensor", "mqtt", AHI, suggested_object_id="bedroom_cpap_ahi")
    hass.states.async_set("sensor.bedroom_cpap_ahi", "2.1")
    entry = _entry(hass)
    with patch("custom_components.cpapdash.MQTT_HANDOVER_WAIT", 0.05):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert registry.async_get_entity_id("sensor", DOMAIN, AHI) == "sensor.bedroom_cpap_ahi_2"
    assert "sensor.bedroom_cpap_ahi" in caplog.text
    # left as MQTT has it
    assert registry.async_get_entity_id("sensor", "mqtt", AHI) == "sensor.bedroom_cpap_ahi"


async def test_another_home_assistant_owns_it(hass: HomeAssistant, fake_server) -> None:
    fake_server.claim_error = CpapDashOwnedElsewhere("Cabin", "This machine is already sent to another Home Assistant (Cabin).")
    entry = _entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR


async def test_broker_away_retries_later(hass: HomeAssistant, fake_server) -> None:
    fake_server.claim_error = CpapDashBrokerAway("The MQTT broker is not reachable.")
    entry = _entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_removing_the_integration_gives_the_machines_back(hass: HomeAssistant, fake_server) -> None:
    entry = _entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert fake_server.releases == [await async_get_instance_id(hass)]


async def test_mqtt_gets_the_entity_ids_back_on_removal(hass: HomeAssistant, fake_server) -> None:
    """hms-cpap replays MQTT discovery the moment it releases a machine, while
    Home Assistant still holds this integration's registry entries. On a real
    Home Assistant (the same design, 2026-12-05) the first MQTT entities came
    back with "_2" ids and lost their history."""
    registry = er.async_get(hass)
    registry.async_get_or_create("sensor", "mqtt", AHI, suggested_object_id="bedroom_cpap_ahi")
    fake_server.on_claim = _mqtt_lets_go(hass, "sensor.bedroom_cpap_ahi")
    entry = _entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get_entity_id("sensor", DOMAIN, AHI) == "sensor.bedroom_cpap_ahi"

    async def release_and_rediscover(ha_id: str) -> None:
        # what MQTT discovery does when hms-cpap replays the machine's configs
        registry.async_get_or_create("sensor", "mqtt", AHI, suggested_object_id="bedroom_cpap_ahi")

    fake_server.release = release_and_rediscover
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get_entity_id("sensor", "mqtt", AHI) == "sensor.bedroom_cpap_ahi"
