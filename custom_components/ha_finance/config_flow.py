"""Einrichtung über die Oberfläche."""

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_PASSWORD, CONF_URL, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.hassio import is_hassio
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import voluptuous as vol

from .api import (
    FinanceClient,
    FinanceError,
    LoginRequiredError,
    NoFinanceUserError,
    RedirectError,
    TwoFactorError,
    normalize_url,
)
from .const import APP_PORT, APP_SLUG_SUFFIX, DOMAIN, LOGGER

URL_SCHEMA = vol.Schema({vol.Required(CONF_URL): TextSelector()})
LOGIN_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): TextSelector(
            TextSelectorConfig(autocomplete="username")
        ),
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.PASSWORD, autocomplete="current-password"
            )
        ),
    }
)


@callback
def find_app_url(hass: HomeAssistant) -> str | None:
    """Interne Adresse des Add-ons, wenn es auf diesem System installiert ist."""
    if not is_hassio(hass):
        return None
    # Ohne Supervisor fehlen dessen Abhängigkeiten.
    from homeassistant.components.hassio import get_apps_list

    try:
        apps = get_apps_list(hass)
    except HomeAssistantError:
        return None
    for app in apps:
        if app["slug"].endswith(APP_SLUG_SUFFIX):
            return f"http://{app['slug'].replace('_', '-')}:{APP_PORT}"
    return None


def _error(err: FinanceError) -> str:
    match err:
        case TwoFactorError():
            return "two_factor"
        case NoFinanceUserError():
            return "root_user"
        case LoginRequiredError():
            return "invalid_auth"
        case RedirectError():
            return "redirect"
    LOGGER.debug("Prüfung der Verbindung fehlgeschlagen: %s", err)
    return "cannot_connect"


class FinanceConfigFlow(ConfigFlow, domain=DOMAIN):
    """Fragt nach der Adresse und, falls nötig, nach Benutzer und Passwort."""

    VERSION = 1

    def __init__(self) -> None:
        """Noch ohne Adresse."""
        self._url = ""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Neu einrichten."""
        return await self._async_url_form(
            "user", user_input, {CONF_URL: find_app_url(self.hass)}
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Adresse oder Zugangsdaten ändern."""
        return await self._async_url_form(
            "reconfigure", user_input, self._get_reconfigure_entry().data
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Die App nimmt die Zugangsdaten nicht mehr an."""
        self._url = entry_data[CONF_URL]
        return await self.async_step_login()

    async def async_step_login(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Benutzername und Passwort entgegennehmen."""
        errors: dict[str, str] = {}
        if user_input is not None:
            client = FinanceClient(
                async_get_clientsession(self.hass),
                self._url,
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
            )
            try:
                await client.async_login()
                await client.async_logout()
            except FinanceError as err:
                errors["base"] = _error(err)
            else:
                return self._finish({CONF_URL: self._url, **user_input})
        entry = self._existing_entry()
        username = (user_input or (entry.data if entry else {})).get(CONF_USERNAME)
        return self.async_show_form(
            step_id="login",
            data_schema=self.add_suggested_values_to_schema(
                LOGIN_SCHEMA, {CONF_USERNAME: username}
            ),
            description_placeholders={"url": self._url},
            errors=errors,
        )

    async def _async_url_form(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
        suggested: Mapping[str, Any],
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                self._url = normalize_url(user_input[CONF_URL])
                client = FinanceClient(async_get_clientsession(self.hass), self._url)
                login_required = await client.async_login_required()
            except ValueError:
                errors[CONF_URL] = "invalid_url"
            except FinanceError as err:
                errors["base"] = _error(err)
            else:
                if login_required:
                    return await self.async_step_login()
                return self._finish({CONF_URL: self._url})
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                URL_SCHEMA, user_input or suggested
            ),
            errors=errors,
        )

    def _existing_entry(self) -> ConfigEntry | None:
        if self.source == SOURCE_REAUTH:
            return self._get_reauth_entry()
        if self.source == SOURCE_RECONFIGURE:
            return self._get_reconfigure_entry()
        return None

    def _finish(self, data: dict[str, Any]) -> ConfigFlowResult:
        if entry := self._existing_entry():
            return self.async_update_reload_and_abort(entry, data=data)
        # Je Benutzer ein Eintrag: Jeder sieht die Daten seines Mandanten.
        self._async_abort_entries_match(
            {CONF_URL: data[CONF_URL], CONF_USERNAME: data[CONF_USERNAME]}
            if CONF_USERNAME in data
            else {CONF_URL: data[CONF_URL]}
        )
        return self.async_create_entry(title="HA Finance", data=data)
