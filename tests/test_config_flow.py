"""Einrichtung über die Oberfläche."""

from unittest.mock import patch

from aiohttp import web
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ha_finance.api import normalize_url
from custom_components.ha_finance.config_flow import find_app_url
from custom_components.ha_finance.const import DOMAIN

from .server import PASSWORD, USERNAME

LOGIN = {"username": USERNAME, "password": PASSWORD}


async def start(hass: HomeAssistant, url: str):
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert flow["type"] is FlowResultType.FORM
    return await answer(hass, flow, {"url": url})


async def answer(hass: HomeAssistant, flow, data: dict[str, str]):
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], data)
    await hass.async_block_till_done()
    return result


async def test_without_login(hass: HomeAssistant, start_server) -> None:
    server = await start_server()
    result = await start(hass, f" {server.url}/ ")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"url": server.url}

    result = await start(hass, server.url)
    assert result["reason"] == "already_configured"


async def test_login(hass: HomeAssistant, start_server) -> None:
    server = await start_server(auth=True)
    result = await start(hass, server.url)
    assert result["step_id"] == "login"
    result = await answer(hass, result, LOGIN | {"password": "falsch"})
    assert result["errors"] == {"base": "invalid_auth"}
    server.two_factor = True
    result = await answer(hass, result, LOGIN)
    assert result["errors"] == {"base": "two_factor"}
    server.two_factor = False
    server.role = "root"
    result = await answer(hass, result, LOGIN)
    assert result["errors"] == {"base": "root_user"}
    assert not server.sessions
    server.role = "user"
    result = await answer(hass, result, LOGIN)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"url": server.url, **LOGIN}


async def test_url_errors(hass: HomeAssistant, start_server, aiohttp_server) -> None:
    result = await start(hass, "ftp://example.com")
    assert result["errors"] == {"url": "invalid_url"}
    server = await start_server()
    server.down = True
    result = await answer(hass, result, {"url": server.url})
    assert result["errors"] == {"base": "cannot_connect"}

    async def redirect(_request: web.Request) -> web.Response:
        raise web.HTTPMovedPermanently("https://example.com")

    app = web.Application()
    app.router.add_get("/api/auth/state", redirect)
    other = str((await aiohttp_server(app)).make_url(""))
    result = await answer(hass, result, {"url": other})
    assert result["errors"] == {"base": "redirect"}


async def test_reauth_and_reconfigure(hass: HomeAssistant, start_server) -> None:
    server = await start_server(auth=True)
    entry = MockConfigEntry(
        domain=DOMAIN, data={"url": server.url, **LOGIN, "password": "alt"}
    )
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)
    result = await answer(hass, result, LOGIN)
    assert result["reason"] == "reauth_successful"
    assert entry.data["password"] == PASSWORD

    other = await start_server()
    result = await entry.start_reconfigure_flow(hass)
    result = await answer(hass, result, {"url": other.url})
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {"url": other.url}


def test_find_app(hass: HomeAssistant) -> None:
    module = "custom_components.ha_finance.config_flow"
    assert find_app_url(hass) is None
    apps = [{"slug": "core_mosquitto"}, {"slug": "abcd1234_ha_finance"}]
    with (
        patch(f"{module}.is_hassio", return_value=True),
        patch("homeassistant.components.hassio.get_apps_list", return_value=apps),
    ):
        assert find_app_url(hass) == "http://abcd1234-ha-finance:8099"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("finanzen.example.com", "http://finanzen.example.com"),
        ("https://example.com/finanzen/", "https://example.com/finanzen"),
    ],
)
def test_normalize_url(value: str, expected: str) -> None:
    assert normalize_url(value) == expected
