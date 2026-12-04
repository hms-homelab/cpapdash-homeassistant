"""The base entity: built from one entity description in the server's snapshot."""

from __future__ import annotations

from typing import Any

from homeassistant.const import EntityCategory
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .coordinator import CpapDashCoordinator


def device_info(coordinator: CpapDashCoordinator, device_id: str | None) -> DeviceInfo | None:
    """Points an entity at its device; the devices themselves are registered by
    async_sync_devices (in __init__), which also links each machine to the server."""
    if not device_id or device_id not in coordinator.snapshot.devices:
        return None
    return DeviceInfo(identifiers={(DOMAIN, device_id)})


class CpapDashEntity(Entity):
    """Mirrors one entity the server describes; pushed, never polled."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, coordinator: CpapDashCoordinator, uid: str) -> None:
        self.coordinator = coordinator
        self._uid = uid
        desc = self.desc
        self._attr_unique_id = uid
        self._attr_name = desc.get("name")
        self._attr_icon = desc.get("icon")
        cat = desc.get("entity_category")
        self._attr_entity_category = EntityCategory(cat) if cat in ("config", "diagnostic") else None
        self._attr_device_info = device_info(coordinator, desc.get("device"))

    @property
    def desc(self) -> dict[str, Any]:
        return self.coordinator.snapshot.entities.get(self._uid, {})

    @property
    def available(self) -> bool:
        return (
            self.coordinator.connected
            and self._uid in self.coordinator.snapshot.entities
            and self.desc.get("available", True)
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        return self.desc.get("attrs") or None

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            self.coordinator.async_add_entity_listener(self._uid, self.async_write_ha_state)
        )
