"""Konstanten der Integration."""

from datetime import timedelta
from logging import Logger, getLogger
from typing import Final

DOMAIN: Final = "ha_finance"
LOGGER: Logger = getLogger(__package__)

APP_SLUG_SUFFIX: Final = "_ha_finance"
APP_PORT: Final = 8099

SCAN_INTERVAL: Final = timedelta(minutes=10)
EURO: Final = "EUR"
