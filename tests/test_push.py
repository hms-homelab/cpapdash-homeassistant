"""Entities come from the snapshot, states from pushed frames, buttons call actions."""

from __future__ import annotations

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.loader import async_get_integration
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.cpapdash.const import DOMAIN

from .conftest import SERVER_ID


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=SERVER_ID, data={"url": "http://x:8893"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _eid(hass: HomeAssistant, platform: str, uid: str) -> str:
    eid = er.async_get(hass).async_get_entity_id(platform, DOMAIN, uid)
    assert eid, uid
    return eid


async def test_snapshot_creates_entities_and_devices(hass: HomeAssistant, fake_server) -> None:
    entry = await _setup(hass)
    ahi = hass.states.get(_eid(hass, "sensor", "resmed_test0000001_ahi"))
    assert ahi.state == "1.4"
    assert ahi.attributes["unit_of_measurement"] == "events/h"
    assert hass.states.get(_eid(hass, "binary_sensor", "resmed_test0000001_session_active")).state == STATE_OFF

    reg = dr.async_get(hass)
    machine = reg.async_get_device_by_identifier((DOMAIN, "resmed_test0000001"), entry.entry_id)
    assert machine and machine.manufacturer == "ResMed" and machine.serial_number == "TEST0000001"
    server = reg.async_get_device_by_identifier((DOMAIN, SERVER_ID), entry.entry_id)
    assert machine.via_device_id == server.id


async def test_pushed_state_frames_update_entities(hass: HomeAssistant, fake_server) -> None:
    await _setup(hass)
    fake_server.queue.put_nowait({"t": "state", "uid": "resmed_test0000001_ahi", "state": "2.75"})
    fake_server.queue.put_nowait({"t": "state", "uid": "resmed_test0000001_session_active", "state": "ON"})
    await hass.async_block_till_done()
    assert hass.states.get(_eid(hass, "sensor", "resmed_test0000001_ahi")).state == "2.75"
    assert hass.states.get(_eid(hass, "binary_sensor", "resmed_test0000001_session_active")).state == STATE_ON


async def test_unavailable_frame(hass: HomeAssistant, fake_server) -> None:
    await _setup(hass)
    fake_server.queue.put_nowait({"t": "available", "device": "resmed_test0000001", "available": False})
    await hass.async_block_till_done()
    assert hass.states.get(_eid(hass, "sensor", "resmed_test0000001_ahi")).state == STATE_UNAVAILABLE


async def test_new_entity_in_a_later_snapshot_is_added(hass: HomeAssistant, fake_server) -> None:
    await _setup(hass)
    from .conftest import SNAPSHOT
    later = {**SNAPSHOT, "entities": SNAPSHOT["entities"] + [
        {"uid": "resmed_test0000001_leak", "component": "sensor", "name": "Leak 95%",
         "device": "resmed_test0000001", "unit": "L/min", "state_class": "measurement", "state": "12"}
    ]}
    fake_server.queue.put_nowait(later)
    await hass.async_block_till_done()
    assert hass.states.get(_eid(hass, "sensor", "resmed_test0000001_leak")).state == "12.0"


async def test_timestamp_and_date_sensors_get_real_dates(hass: HomeAssistant, fake_server) -> None:
    """Found on a real Home Assistant (2026-12-03): a timestamp sensor given
    text failed to add ('str' object has no attribute 'tzinfo')."""
    await _setup(hass)
    from .conftest import SNAPSHOT
    later = {**SNAPSHOT, "entities": SNAPSHOT["entities"] + [
        {"uid": "resmed_test0000001_card_last_answered", "component": "sensor", "name": "Card last answered",
         "device": "resmed_test0000001", "device_class": "timestamp", "state": "2026-12-03T21:40:00Z"},
        {"uid": "resmed_test0000001_last_session_time", "component": "sensor", "name": "Last session time",
         "device": "resmed_test0000001", "device_class": "timestamp", "state": "2026-12-03 06:12:00"},
        {"uid": "resmed_test0000001_last_night", "component": "sensor", "name": "Last night",
         "device": "resmed_test0000001", "device_class": "date", "state": "2026-12-02"},
    ]}
    fake_server.queue.put_nowait(later)
    await hass.async_block_till_done()
    assert hass.states.get(_eid(hass, "sensor", "resmed_test0000001_card_last_answered")).state == "2026-12-03T21:40:00+00:00"
    assert hass.states.get(_eid(hass, "sensor", "resmed_test0000001_last_session_time")).state == "2026-12-03T06:12:00+00:00"
    assert hass.states.get(_eid(hass, "sensor", "resmed_test0000001_last_night")).state == "2026-12-02"


async def test_button_calls_the_action(hass: HomeAssistant, fake_server) -> None:
    await _setup(hass)
    eid = _eid(hass, "button", f"{SERVER_ID}_sync_now")
    await hass.services.async_call("button", "press", {"entity_id": eid}, blocking=True)
    assert fake_server.actions == [("/api/sync/now", None)]


async def test_hello_names_this_home_assistant(hass: HomeAssistant, fake_server) -> None:
    await _setup(hass)
    from homeassistant.helpers.instance_id import async_get as async_get_instance_id
    version = (await async_get_integration(hass, DOMAIN)).version
    assert version and str(version) != "0.0.0"
    assert fake_server.hellos == [{"ha_id": await async_get_instance_id(hass), "version": str(version)}]


async def test_unload(hass: HomeAssistant, fake_server) -> None:
    entry = await _setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
