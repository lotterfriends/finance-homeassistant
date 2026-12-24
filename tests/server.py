"""Nachgebaute API von HA Finance mit erfundenen Daten."""

from copy import deepcopy
from datetime import date, timedelta
from typing import Any

from aiohttp import web

USERNAME = "homeassistant"
PASSWORD = "geheim-genug"


def sample(today: date) -> dict[str, Any]:
    """Antworten je Pfad, gekürzt auf die Felder der echten API."""
    in_days = lambda days: (today + timedelta(days=days)).isoformat()  # noqa: E731
    account = {"archived": False, "showOnDashboard": True, "currency": "EUR"}
    return {
        "accounts": [
            account
            | {
                "id": 1,
                "name": "Girokonto",
                "currentBalance": 1234.5,
                "bankConnectionId": 7,
            },
            account
            | {
                "id": 2,
                "name": "Sparbuch",
                "currentBalance": 5000,
                "bankConnectionId": None,
                "showOnDashboard": False,
            },
            account
            | {
                "id": 3,
                "name": "Alt",
                "currentBalance": 0,
                "bankConnectionId": None,
                "archived": True,
            },
        ],
        "dashboard/overview": {
            "totalBalance": 6234.5,
            "totalMonthChange": -120.25,
            "balancesByAccount": [{"id": 1, "lastSyncAt": "2026-12-24T04:30:00.000Z"}],
        },
        "dashboard/current-month": {
            "month": today.strftime("%Y-%m"),
            "income": 3000,
            "totalExpenses": 1800.75,
            "expenseForecast": {"fixedTotal": 1500.1, "variableTotal": 700.2},
            "pending": {"income": 0, "expenses": 85},
            "budgets": [
                {
                    "id": 4,
                    "name": "Lebensmittel",
                    "budget": 500,
                    "spent": 520.5,
                    "remaining": -20.5,
                }
            ],
        },
        "dashboard/upcoming-contracts": {
            "upcomingContracts": [
                {
                    "date": in_days(-1),
                    "contractName": "Überfällig",
                    "amount": -5,
                    "booked": False,
                },
                {
                    "date": in_days(1),
                    "contractName": "Gebucht",
                    "amount": -9,
                    "booked": True,
                },
                {
                    "date": in_days(2),
                    "contractName": "Strom",
                    "amount": -85,
                    "booked": False,
                },
            ]
        },
        "dashboard/insights": {
            "alerts": [{"type": "uncategorized", "message": "1 Ausgabe"}],
            "loans": [
                {"id": 9, "name": "Autokredit", "remaining": 8000, "progress": 55.5}
            ],
        },
        "depot": {
            "depots": [{"id": 1}],
            "totals": {"valueEur": 1500, "gainEur": 100, "cashEur": 25},
        },
    }


class FakeServer:
    """Mit `auth` verlangt sie eine Anmeldung wie im Standalone-Betrieb."""

    def __init__(self, today: date, *, auth: bool = False) -> None:
        self.auth = auth
        self.data = deepcopy(sample(today))
        self.role = "user"
        self.two_factor = False
        self.password = PASSWORD
        self.sessions: set[str] = set()
        self.logins = 0
        self.down = False
        self.url = ""
        self.app = web.Application()
        self.app.router.add_route("*", "/api/{path:.*}", self._handle)

    async def _handle(self, request: web.Request) -> web.Response:
        path = request.match_info["path"]
        # Wie Fastify: andere Inhaltstypen lehnt die App ab.
        if request.method == "POST" and request.content_type != "application/json":
            return web.json_response({"error": "Inhaltstyp"}, status=415)
        if self.down:
            return web.json_response({"error": "kaputt"}, status=500)
        if path == "auth/state":
            return web.json_response({"authRequired": self.auth})
        if path == "auth/login":
            return await self._login(request)
        session = request.cookies.get("finance_session")
        if path == "auth/logout":
            self.sessions.discard(session)
            response = web.Response(status=204)
            response.del_cookie("finance_session")
            return response
        if self.auth and session not in self.sessions:
            return web.json_response({"error": "Nicht angemeldet"}, status=401)
        if path not in self.data:
            return web.json_response({"error": "Nicht gefunden"}, status=404)
        return web.json_response(self.data[path])

    async def _login(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.logins += 1
        if body != {"username": USERNAME, "password": self.password}:
            return web.json_response({"error": "falsch"}, status=401)
        if self.two_factor:
            return web.json_response({"twoFactorRequired": True, "ticket": "x"})
        session = f"sitzung-{self.logins}"
        self.sessions.add(session)
        response = web.json_response({"user": {"role": self.role}})
        response.set_cookie("finance_session", session)
        return response
