"""Zugriff auf die API von HA Finance (nur lesend)."""

import asyncio
from dataclasses import dataclass
from datetime import date, datetime
from http import HTTPStatus
from typing import Any

import aiohttp
from yarl import URL

SESSION_COOKIE = "finance_session"
REQUEST_TIMEOUT_S = 30
UPCOMING_MONTHS = 3


class FinanceError(Exception):
    """Die App ist nicht erreichbar oder antwortet unerwartet."""


class RedirectError(FinanceError):
    """Die Adresse leitet auf eine andere um."""


class LoginRequiredError(FinanceError):
    """Benutzername oder Passwort fehlt, ist falsch oder gilt nicht mehr."""


class TwoFactorError(LoginRequiredError):
    """Der Benutzer meldet sich mit Einmalcode an, das kann die Integration nicht."""


class NoFinanceUserError(LoginRequiredError):
    """Der System-Administrator hat keinen Zugriff auf Finanzdaten."""


@dataclass(frozen=True, slots=True)
class Account:
    """Ein Konto, das nicht archiviert ist."""

    id: int
    name: str
    currency: str
    balance: float
    on_dashboard: bool
    connected: bool
    last_sync: datetime | None


@dataclass(frozen=True, slots=True)
class Budget:
    """Monatsbudget einer Kategorie."""

    category_id: int
    name: str
    budget: float
    spent: float
    remaining: float


@dataclass(frozen=True, slots=True)
class Loan:
    """Ein laufender Kredit."""

    id: int
    name: str
    remaining: float
    progress: float | None


@dataclass(frozen=True, slots=True)
class Booking:
    """Eine geplante Buchung aus Vertrag oder Eingang."""

    date: date
    name: str
    amount: float


@dataclass(frozen=True, slots=True)
class Depot:
    """Alle Depots zusammen."""

    value: float
    gain: float
    cash: float


@dataclass(frozen=True, slots=True)
class FinanceData:
    """Stand der App für die Entitäten."""

    accounts: dict[int, Account]
    budgets: dict[int, Budget]
    loans: dict[int, Loan]
    depot: Depot | None
    total_balance: float
    month_change: float
    month_start: date
    income: float
    expenses: float
    expense_forecast: float
    pending_income: float
    pending_expenses: float
    next_booking: Booking | None
    sync_problems: list[str]


def normalize_url(value: str) -> str:
    """Adresse der App ohne Schrägstrich am Ende; ValueError, wenn ungültig."""
    value = value.strip().rstrip("/")
    if "://" not in value:
        value = f"http://{value}"
    url = URL(value)
    if url.scheme not in ("http", "https") or not url.host or url.user or url.query:
        raise ValueError("invalid url")
    return str(url).rstrip("/")


class FinanceClient:
    """Fragt die App ab und meldet sich an, wenn sie das verlangt."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        url: str,
        username: str | None = None,
        password: str | None = None,
    ) -> None:
        """Ohne Benutzername arbeitet der Zugriff ohne Anmeldung."""
        self._session = session
        self._url = url
        self._username = username
        self._password = password
        self._cookie: str | None = None

    async def async_login_required(self) -> bool:
        """Prüfen, ob unter der Adresse HA Finance läuft und eine Anmeldung verlangt."""
        state = await self._request("GET", "auth/state")
        if not isinstance(state, dict) or "authRequired" not in state:
            raise FinanceError("Unter der Adresse läuft kein HA Finance")
        return bool(state["authRequired"])

    async def async_login(self) -> None:
        """Mit Benutzername und Passwort anmelden."""
        if not self._username or not self._password:
            raise LoginRequiredError("Die App verlangt eine Anmeldung")
        self._cookie = None
        result = await self._request(
            "POST",
            "auth/login",
            json={"username": self._username, "password": self._password},
        )
        if result.get("twoFactorRequired"):
            raise TwoFactorError("Der Benutzer meldet sich mit Einmalcode an")
        if result["user"]["role"] == "root":
            await self.async_logout()
            raise NoFinanceUserError("Der System-Administrator sieht keine Finanzdaten")

    async def async_logout(self) -> None:
        """Sitzung beenden, damit keine ungenutzten zurückbleiben."""
        if self._cookie:
            await self._request("POST", "auth/logout", json={})
            self._cookie = None

    async def async_fetch(self, today: date) -> FinanceData:
        """Aktuellen Stand laden."""
        day = today.isoformat()
        # Die erste Abfrage erneuert bei Bedarf die Anmeldung für alle weiteren.
        accounts = await self._get("accounts")
        overview, month, upcoming, insights, depot = await asyncio.gather(
            self._get("dashboard/overview", startDate=day, endDate=day),
            self._get("dashboard/current-month"),
            self._get("dashboard/upcoming-contracts", months=str(UPCOMING_MONTHS)),
            self._get("dashboard/insights"),
            self._get("depot", optional=True),
        )
        try:
            return _parse(today, accounts, overview, month, upcoming, insights, depot)
        except (KeyError, TypeError, ValueError) as err:
            raise FinanceError(f"Unerwartete Antwort der App: {err!r}") from err

    async def _get(self, path: str, *, optional: bool = False, **params: str) -> Any:
        """Daten laden; nach einer abgelaufenen Sitzung einmal neu anmelden."""
        if self._username and not self._cookie:
            await self.async_login()
        try:
            return await self._request("GET", path, params=params, optional=optional)
        except LoginRequiredError:
            await self.async_login()
            return await self._request("GET", path, params=params, optional=optional)

    async def _request(
        self, method: str, path: str, *, optional: bool = False, **kwargs: Any
    ) -> Any:
        # Der Cookie wird selbst verwaltet: Der Cookie-Speicher von aiohttp gilt für
        # ganz Home Assistant und nimmt von IP-Adressen keine an.
        headers = {"Cookie": f"{SESSION_COOKIE}={self._cookie}"} if self._cookie else {}
        try:
            async with self._session.request(
                method,
                f"{self._url}/api/{path}",
                headers=headers,
                # Sonst ginge das Passwort womöglich an eine andere Adresse.
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_S),
                **kwargs,
            ) as response:
                if 300 <= response.status < 400:
                    raise RedirectError("Die Adresse leitet um")
                if response.status == HTTPStatus.UNAUTHORIZED:
                    raise LoginRequiredError("Die App verlangt eine Anmeldung")
                if response.status == HTTPStatus.NOT_FOUND and optional:
                    return None
                if response.status >= 400:
                    raise FinanceError(f"{path}: HTTP {response.status}")
                if cookie := response.cookies.get(SESSION_COOKIE):
                    self._cookie = cookie.value or None
                if response.status == HTTPStatus.NO_CONTENT:
                    return None
                return await response.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise FinanceError(f"{path}: {err!r}") from err


def _parse(
    today: date,
    accounts: list[dict[str, Any]],
    overview: dict[str, Any],
    month: dict[str, Any],
    upcoming: dict[str, Any],
    insights: dict[str, Any],
    depot: dict[str, Any] | None,
) -> FinanceData:
    last_sync = {row["id"]: row["lastSyncAt"] for row in overview["balancesByAccount"]}
    forecast = month["expenseForecast"]
    pending = month["pending"] or {"income": 0, "expenses": 0}
    bookings = [
        Booking(date.fromisoformat(row["date"]), row["contractName"], row["amount"])
        for row in upcoming["upcomingContracts"]
        if not row["booked"] and row["date"] >= today.isoformat()
    ]
    return FinanceData(
        accounts={
            row["id"]: Account(
                id=row["id"],
                name=row["name"],
                currency=row["currency"],
                balance=row["currentBalance"],
                on_dashboard=row["showOnDashboard"],
                connected=row["bankConnectionId"] is not None,
                last_sync=_timestamp(last_sync.get(row["id"])),
            )
            for row in accounts
            if not row["archived"]
        },
        budgets={
            row["id"]: Budget(
                row["id"], row["name"], row["budget"], row["spent"], row["remaining"]
            )
            for row in month["budgets"]
        },
        loans={
            row["id"]: Loan(row["id"], row["name"], row["remaining"], row["progress"])
            for row in insights["loans"]
        },
        depot=(
            Depot(
                depot["totals"]["valueEur"],
                depot["totals"]["gainEur"],
                depot["totals"]["cashEur"],
            )
            if depot and depot["depots"]
            else None
        ),
        total_balance=overview["totalBalance"],
        month_change=overview["totalMonthChange"],
        month_start=date.fromisoformat(f"{month['month']}-01"),
        income=month["income"],
        expenses=month["totalExpenses"],
        expense_forecast=round(forecast["fixedTotal"] + forecast["variableTotal"], 2),
        pending_income=pending["income"],
        pending_expenses=pending["expenses"],
        next_booking=min(bookings, key=lambda booking: booking.date, default=None),
        sync_problems=[
            row["message"] for row in insights["alerts"] if row["type"] == "bank_sync"
        ],
    )


def _timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError(f"Zeitangabe ohne Zeitzone: {value}")
    return parsed
