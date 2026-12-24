"""Fragt die App regelmäßig ab."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_URL, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import FinanceClient, FinanceData, FinanceError, LoginRequiredError
from .const import DOMAIN, LOGGER, SCAN_INTERVAL

type FinanceConfigEntry = ConfigEntry[FinanceCoordinator]


class FinanceCoordinator(DataUpdateCoordinator[FinanceData]):
    """Hält den zuletzt geladenen Stand."""

    config_entry: FinanceConfigEntry

    def __init__(self, hass: HomeAssistant, entry: FinanceConfigEntry) -> None:
        """Mit den Zugangsdaten des Eintrags einrichten."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
            always_update=False,
        )
        self._client = FinanceClient(
            async_get_clientsession(hass),
            entry.data[CONF_URL],
            entry.data.get(CONF_USERNAME),
            entry.data.get(CONF_PASSWORD),
        )

    async def _async_update_data(self) -> FinanceData:
        try:
            return await self._client.async_fetch(dt_util.now().date())
        except LoginRequiredError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except FinanceError as err:
            raise UpdateFailed(str(err)) from err

    async def async_logout(self) -> None:
        """Sitzung in der App beenden."""
        try:
            await self._client.async_logout()
        except FinanceError as err:
            LOGGER.debug("Abmelden fehlgeschlagen: %s", err)
