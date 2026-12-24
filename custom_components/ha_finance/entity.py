"""Gemeinsame Basis der Entitäten."""

from collections.abc import Callable, Mapping

from homeassistant.const import CONF_URL
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import FinanceData
from .const import DOMAIN
from .coordinator import FinanceCoordinator


class FinanceEntity(CoordinatorEntity[FinanceCoordinator]):
    """Entität einer HA-Finance-Installation."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: FinanceCoordinator, key: str) -> None:
        """Entität dem Gerät des Eintrags zuordnen."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = unique_id(coordinator, key)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="HA Finance",
            manufacturer="HA Finance",
            entry_type=DeviceEntryType.SERVICE,
            # Der interne Name des Add-ons ist im Browser nicht erreichbar.
            configuration_url=(
                url
                if "." in (url := entry.data[CONF_URL]).split("://")[1].split("/")[0]
                else None
            ),
        )


def unique_id(coordinator: FinanceCoordinator, key: str) -> str:
    """Eindeutige ID einer Entität des Eintrags."""
    return f"{coordinator.config_entry.entry_id}_{key}"


@callback
def sync_entities(
    coordinator: FinanceCoordinator,
    async_add_entities: AddConfigEntryEntitiesCallback,
    platform: str,
    build: Callable[[FinanceData], Mapping[str, Callable[[], Entity]]],
) -> None:
    """Entitäten an die Daten anpassen, jetzt und nach jeder Abfrage.

    Neue Konten, Budgets und Kredite erscheinen von selbst, entfallene verschwinden.
    `build` liefert je Schlüssel, wie die Entität entsteht.
    """
    registry = er.async_get(coordinator.hass)
    entry = coordinator.config_entry
    known: set[str] = set()

    @callback
    def update() -> None:
        if not coordinator.last_update_success:
            return
        wanted = build(coordinator.data)
        ids = {unique_id(coordinator, key) for key in wanted}
        for registered in er.async_entries_for_config_entry(registry, entry.entry_id):
            if registered.domain == platform and registered.unique_id not in ids:
                registry.async_remove(registered.entity_id)
        new = wanted.keys() - known
        known.clear()
        known.update(wanted)
        async_add_entities(wanted[key]() for key in wanted if key in new)

    update()
    entry.async_on_unload(coordinator.async_add_listener(update))
