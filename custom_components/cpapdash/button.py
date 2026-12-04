"""Buttons: the server's actions (Sync now, Read now per transport, ...)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import CpapDashError
from .coordinator import CpapDashCoordinator
from .entity import device_info


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: CpapDashCoordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def add_new() -> None:
        new = [
            aid
            for aid, a in coordinator.snapshot.actions.items()
            if a.get("button", True) and aid not in known
        ]
        known.update(new)
        if new:
            async_add_entities(CpapDashButton(coordinator, aid) for aid in new)

    add_new()
    entry.async_on_unload(coordinator.async_add_snapshot_listener(add_new))


class CpapDashButton(ButtonEntity):
    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, coordinator: CpapDashCoordinator, action_id: str) -> None:
        self.coordinator = coordinator
        self._action_id = action_id
        action = coordinator.snapshot.actions[action_id]
        self._attr_unique_id = f"{coordinator.snapshot.server.get('id', '')}_{action_id}"
        self._attr_name = action.get("name")
        self._attr_icon = action.get("icon")
        self._attr_device_info = device_info(coordinator, action.get("device"))

    @property
    def available(self) -> bool:
        return self.coordinator.connected and self._action_id in self.coordinator.snapshot.actions

    async def async_press(self) -> None:
        action = self.coordinator.snapshot.actions.get(self._action_id)
        if action is None:
            raise HomeAssistantError("This action is no longer offered by hms-cpap")
        try:
            await self.coordinator.client.action(action["path"], action.get("body"))
        except CpapDashError as err:
            raise HomeAssistantError(str(err)) from err
