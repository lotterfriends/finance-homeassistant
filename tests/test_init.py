"""Einrichtung, Entitäten und Aktualisierung."""

from datetime import timedelta
import os

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ha_finance.api import FinanceClient
from custom_components.ha_finance.const import DOMAIN

from .server import PASSWORD, USERNAME, FakeServer

LOGIN = {"username": USERNAME, "password": PASSWORD}


async def setup(hass: HomeAssistant, server: FakeServer, **data: str):
    entry = MockConfigEntry(domain=DOMAIN, data={"url": server.url, **data})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def refresh(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


def state(hass: HomeAssistant, name: str) -> str | None:
    found = hass.states.get(f"sensor.ha_finance_{name}")
    return found and found.state


async def test_values(hass: HomeAssistant, start_server) -> None:
    server = await start_server()
    entry = await setup(hass, server)
    assert entry.state is ConfigEntryState.LOADED

    assert state(hass, "balance_girokonto") == "1234.5"
    assert state(hass, "last_sync_girokonto") == "2026-12-24T04:30:00+00:00"
    assert state(hass, "total_balance") == "6234.5"
    assert state(hass, "change_since_start_of_month") == "-120.25"
    assert state(hass, "income_this_month") == "3000"
    assert state(hass, "expenses_this_month") == "1800.75"
    assert state(hass, "expense_forecast") == "2200.3"
    assert state(hass, "expected_debits") == "85"
    assert state(hass, "loan_autokredit_remaining") == "8000"
    assert state(hass, "depot_value") == "1500"
    today = dt_util.now().date()
    booking = hass.states.get("sensor.ha_finance_next_planned_booking")
    assert booking.state == (today + timedelta(days=2)).isoformat()
    assert booking.attributes["booking"] == "Strom"
    budget = hass.states.get("sensor.ha_finance_budget_lebensmittel_remaining")
    assert budget.state == "-20.5"
    assert budget.attributes["spent"] == 520.5
    expenses = hass.states.get("sensor.ha_finance_expenses_this_month")
    assert expenses.attributes["last_reset"].startswith(today.strftime("%Y-%m-01"))
    assert hass.states.get("binary_sensor.ha_finance_bank_sync").state == "off"


async def test_hidden_and_archived_accounts(hass: HomeAssistant, start_server) -> None:
    entry = await setup(hass, await start_server())
    registry = er.async_get(hass)
    hidden = registry.async_get("sensor.ha_finance_balance_sparbuch")
    assert hidden.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    ids = {
        e.unique_id for e in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert f"{entry.entry_id}_account_3_balance" not in ids
    # Ohne Bankverbindung gibt es keinen Zeitpunkt des letzten Abrufs.
    assert f"{entry.entry_id}_account_2_last_sync" not in ids


async def test_changes(hass: HomeAssistant, start_server) -> None:
    server = await start_server()
    entry = await setup(hass, server)

    account, *_ = server.data["accounts"]
    server.data["accounts"] = [
        account | {"currentBalance": -3},
        account | {"id": 5, "name": "Urlaub", "currentBalance": 10},
    ]
    server.data["dashboard/current-month"]["budgets"] = []
    server.data["dashboard/insights"]["alerts"] = [
        {"type": "bank_sync", "message": "wartet auf eine TAN"}
    ]
    await refresh(hass, entry)
    assert state(hass, "balance_girokonto") == "-3"
    assert state(hass, "balance_urlaub") == "10"
    assert state(hass, "budget_lebensmittel_remaining") is None
    problem = hass.states.get("binary_sensor.ha_finance_bank_sync")
    assert problem.state == "on"
    assert problem.attributes["messages"] == ["wartet auf eine TAN"]

    # Ausfall: Entitäten bleiben erhalten und sind nicht verfügbar.
    server.down = True
    await refresh(hass, entry)
    assert state(hass, "balance_girokonto") == "unavailable"
    server.down = False
    await refresh(hass, entry)
    assert state(hass, "balance_girokonto") == "-3"


async def test_rename_keeps_entity(hass: HomeAssistant, start_server) -> None:
    server = await start_server()
    entry = await setup(hass, server)
    server.data["accounts"][0]["name"] = "Hauptkonto"
    await refresh(hass, entry)
    renamed = hass.states.get("sensor.ha_finance_balance_girokonto")
    assert renamed.attributes["friendly_name"] == "HA Finance Balance Hauptkonto"


async def test_without_depot(hass: HomeAssistant, start_server) -> None:
    server = await start_server()
    del server.data["depot"]
    await setup(hass, server)
    assert state(hass, "total_balance") == "6234.5"
    assert state(hass, "depot_value") is None


@pytest.mark.parametrize("change", ["down", "broken"])
async def test_retry(hass: HomeAssistant, start_server, change: str) -> None:
    server = await start_server()
    if change == "down":
        server.down = True
    else:
        server.data["dashboard/overview"] = {}
    entry = await setup(hass, server)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_login_and_expired_session(hass: HomeAssistant, start_server) -> None:
    server = await start_server(auth=True)
    entry = await setup(hass, server, **LOGIN)
    assert state(hass, "total_balance") == "6234.5"
    await refresh(hass, entry)
    assert server.logins == 1

    server.sessions.clear()
    await refresh(hass, entry)
    assert server.logins == 2
    assert state(hass, "total_balance") == "6234.5"

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert not server.sessions


async def test_reauth_started(hass: HomeAssistant, start_server) -> None:
    server = await start_server(auth=True)
    entry = await setup(hass, server, **LOGIN)
    server.sessions.clear()
    server.password = "neues-passwort"
    await refresh(hass, entry)
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == SOURCE_REAUTH
    assert flow["step_id"] == "login"


@pytest.mark.skipif("FINANCE_URL" not in os.environ, reason="FINANCE_URL nicht gesetzt")
async def test_real_app(socket_enabled) -> None:
    """Gegen eine laufende App, bei Bedarf mit FINANCE_USERNAME/FINANCE_PASSWORD."""
    import aiohttp

    async with aiohttp.ClientSession() as session:
        client = FinanceClient(
            session,
            os.environ["FINANCE_URL"],
            os.environ.get("FINANCE_USERNAME"),
            os.environ.get("FINANCE_PASSWORD"),
        )
        assert await client.async_login_required() == ("FINANCE_USERNAME" in os.environ)
        data = await client.async_fetch(dt_util.now().date())
        await client.async_logout()
    print(data)
    assert data.month_start.day == 1
