"""Binary sensors: every `binary_sensor` entity the server describes."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import CpapDashCoordinator
from .entity import CpapDashEntity

COMPONENT = "binary_sensor"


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
            async_add_entities(CpapDashBinarySensor(coordinator, uid) for uid in new)

    add_new()
    entry.async_on_unload(coordinator.async_add_snapshot_listener(add_new))


class CpapDashBinarySensor(CpapDashEntity, BinarySensorEntity):
    def __init__(self, coordinator: CpapDashCoordinator, uid: str) -> None:
        super().__init__(coordinator, uid)
        try:
            self._attr_device_class = BinarySensorDeviceClass(self.desc.get("device_class"))
        except ValueError:
            self._attr_device_class = None

    @property
    def is_on(self) -> bool | None:
        state = self.desc.get("state")
        if state is None:
            return None
        on = str(self.desc.get("on", "ON"))
        off = str(self.desc.get("off", "OFF"))
        if str(state) == on:
            return True
        if str(state) == off:
            return False
        return None
