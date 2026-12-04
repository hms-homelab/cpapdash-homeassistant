"""Sensors: every `sensor` entity the server describes."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import CpapDashCoordinator
from .entity import CpapDashEntity

COMPONENT = "sensor"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: CpapDashCoordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def add_new() -> None:
        new = [
            uid
            for uid, e in coordinator.snapshot.entities.items()
            if e.get("component") == COMPONENT and uid not in known
        ]
        known.update(new)
        if new:
            async_add_entities(CpapDashSensor(coordinator, uid) for uid in new)

    add_new()
    entry.async_on_unload(coordinator.async_add_snapshot_listener(add_new))


def _enum(cls, value):
    try:
        return cls(value) if value else None
    except ValueError:
        return None


class CpapDashSensor(CpapDashEntity, SensorEntity):
    def __init__(self, coordinator: CpapDashCoordinator, uid: str) -> None:
        super().__init__(coordinator, uid)
        desc = self.desc
        self._attr_native_unit_of_measurement = desc.get("unit") or None
        self._attr_device_class = _enum(SensorDeviceClass, desc.get("device_class"))
        self._attr_state_class = _enum(SensorStateClass, desc.get("state_class"))
        self._attr_suggested_display_precision = desc.get("precision")

    @property
    def native_value(self) -> Any:
        value = self.desc.get("state")
        if value in (None, "", "unknown", "None"):
            return None
        # Home Assistant wants a datetime (with a zone) for a timestamp and a
        # date for a date; MQTT parses the text for its entities, so do we.
        if self._attr_device_class is SensorDeviceClass.TIMESTAMP:
            parsed = dt_util.parse_datetime(str(value))
            if parsed is None:
                return None
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt_util.UTC)
        if self._attr_device_class is SensorDeviceClass.DATE:
            return dt_util.parse_date(str(value)[:10])
        if self._attr_state_class is not None or self._attr_native_unit_of_measurement:
            try:
                return float(value)
            except (TypeError, ValueError):
                return None
        return value
