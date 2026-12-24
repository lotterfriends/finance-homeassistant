"""HA Finance: Kontostände, Ausgaben und Budgets in Home Assistant."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback

from .api import FinanceData
from .coordinator import FinanceConfigEntry, FinanceCoordinator

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: FinanceConfigEntry) -> bool:
    """Eintrag einrichten."""
    coordinator = FinanceCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    labels = _labels(coordinator.data)

    @callback
    def reload_after_rename() -> None:
        """Name und Währung stehen bei einer Entität ab dem Anlegen fest."""
        current = _labels(coordinator.data)
        if any(labels.get(key, label) != label for key, label in current.items()):
            hass.config_entries.async_schedule_reload(entry.entry_id)
        labels.update(current)

    entry.async_on_unload(coordinator.async_add_listener(reload_after_rename))
    return True


def _labels(data: FinanceData) -> dict[tuple[str, int], tuple[str, ...]]:
    return {
        **{("account", a.id): (a.name, a.currency) for a in data.accounts.values()},
        **{("budget", b.category_id): (b.name,) for b in data.budgets.values()},
        **{("loan", loan.id): (loan.name,) for loan in data.loans.values()},
    }


async def async_unload_entry(hass: HomeAssistant, entry: FinanceConfigEntry) -> bool:
    """Eintrag entladen."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.async_logout()
    return True
