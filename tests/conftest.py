"""Gemeinsame Fixtures."""

from collections.abc import Awaitable, Callable

from homeassistant.util import dt as dt_util
import pytest

from .server import FakeServer

type StartServer = Callable[..., Awaitable[FakeServer]]


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Integration aus custom_components laden."""


@pytest.fixture
def start_server(aiohttp_server, socket_enabled) -> StartServer:
    async def start(*, auth: bool = False) -> FakeServer:
        server = FakeServer(dt_util.now().date(), auth=auth)
        server.url = str((await aiohttp_server(server.app)).make_url("")).rstrip("/")
        return server

    return start
