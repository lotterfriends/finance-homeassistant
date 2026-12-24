"""Binärsensor: Probleme beim Abruf der Umsätze von der Bank."""

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import FinanceConfigEntry
from .entity import FinanceEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FinanceConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Binärsensor anlegen."""
    async_add_entities([BankSyncProblemSensor(entry.runtime_data, "bank_sync")])


class BankSyncProblemSensor(FinanceEntity, BinarySensorEntity):
    """An, wenn ein Bankabruf fehlschlug oder auf eine TAN wartet."""

    _attr_translation_key = "bank_sync"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def is_on(self) -> bool:
        """Gibt es ein Problem?"""
        return bool(self.coordinator.data.sync_problems)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Meldungen der App."""
        return {"messages": self.coordinator.data.sync_problems}
