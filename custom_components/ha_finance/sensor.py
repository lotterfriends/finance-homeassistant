"""Sensoren: Kontostände, laufender Monat, Budgets, Kredite und Depot."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from functools import partial
from typing import Any

from homeassistant.components.sensor import (
    DOMAIN as PLATFORM,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import FinanceData
from .const import EURO
from .coordinator import FinanceConfigEntry, FinanceCoordinator
from .entity import FinanceEntity, sync_entities

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class FinanceSensorDescription(SensorEntityDescription):
    """Sensor mit der Berechnung seines Werts."""

    value: Callable[[FinanceData], float | date | datetime | None]
    attributes: Callable[[FinanceData], dict[str, Any] | None] = lambda _: None
    exists: Callable[[FinanceData], bool] = lambda _: True
    placeholders: Mapping[str, str] | None = None
    # Der Wert zählt ab Monatsbeginn; die Langzeitstatistik beginnt dann neu.
    monthly: bool = False


def _money(
    key: str,
    value: Callable[[FinanceData], float | None],
    *,
    statistics: bool = True,
    currency: str = EURO,
    **kwargs: Any,
) -> FinanceSensorDescription:
    return FinanceSensorDescription(
        key=key,
        translation_key=kwargs.pop("translation_key", key),
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=currency,
        state_class=SensorStateClass.TOTAL if statistics else None,
        suggested_display_precision=2,
        value=value,
        **kwargs,
    )


def _next_booking_attributes(data: FinanceData) -> dict[str, Any] | None:
    booking = data.next_booking
    return {"booking": booking.name, "amount": booking.amount} if booking else None


SENSORS = (
    _money("total_balance", lambda data: data.total_balance),
    _money("month_change", lambda data: data.month_change, statistics=False),
    _money("income", lambda data: data.income, monthly=True),
    _money("expenses", lambda data: data.expenses, monthly=True),
    _money("expense_forecast", lambda data: data.expense_forecast, statistics=False),
    _money("pending_income", lambda data: data.pending_income, statistics=False),
    _money("pending_expenses", lambda data: data.pending_expenses, statistics=False),
    FinanceSensorDescription(
        key="next_booking",
        translation_key="next_booking",
        device_class=SensorDeviceClass.DATE,
        value=lambda data: data.next_booking.date if data.next_booking else None,
        attributes=_next_booking_attributes,
    ),
    _money(
        "depot_value",
        lambda data: data.depot.value if data.depot else None,
        exists=lambda data: data.depot is not None,
        attributes=lambda data: (
            {"gain": data.depot.gain, "cash": data.depot.cash} if data.depot else None
        ),
    ),
)


def _account_sensors(data: FinanceData, key: int) -> list[FinanceSensorDescription]:
    account = data.accounts[key]
    placeholders = {"account": account.name}
    return [
        _money(
            f"account_{key}_balance",
            lambda data: data.accounts[key].balance,
            translation_key="account_balance",
            currency=account.currency,
            placeholders=placeholders,
            exists=lambda data: key in data.accounts,
            entity_registry_enabled_default=account.on_dashboard,
        ),
        FinanceSensorDescription(
            key=f"account_{key}_last_sync",
            translation_key="account_last_sync",
            device_class=SensorDeviceClass.TIMESTAMP,
            entity_category=EntityCategory.DIAGNOSTIC,
            value=lambda data: data.accounts[key].last_sync,
            placeholders=placeholders,
            exists=lambda data: key in data.accounts and data.accounts[key].connected,
            entity_registry_enabled_default=account.on_dashboard,
        ),
    ]


def _budget_sensor(data: FinanceData, key: int) -> FinanceSensorDescription:
    return _money(
        f"budget_{key}_remaining",
        lambda data: data.budgets[key].remaining,
        translation_key="budget_remaining",
        statistics=False,
        placeholders={"category": data.budgets[key].name},
        exists=lambda data: key in data.budgets,
        attributes=lambda data: {
            "budget": data.budgets[key].budget,
            "spent": data.budgets[key].spent,
        },
    )


def _loan_sensor(data: FinanceData, key: int) -> FinanceSensorDescription:
    return _money(
        f"loan_{key}_remaining",
        lambda data: data.loans[key].remaining,
        translation_key="loan_remaining",
        placeholders={"loan": data.loans[key].name},
        exists=lambda data: key in data.loans,
        attributes=lambda data: {"progress": data.loans[key].progress},
    )


def _descriptions(data: FinanceData) -> list[FinanceSensorDescription]:
    """Alle Sensoren, die es beim aktuellen Stand gibt."""
    descriptions = [
        *SENSORS,
        *(sensor for key in data.accounts for sensor in _account_sensors(data, key)),
        *(_budget_sensor(data, key) for key in data.budgets),
        *(_loan_sensor(data, key) for key in data.loans),
    ]
    return [description for description in descriptions if description.exists(data)]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FinanceConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sensoren anlegen."""
    coordinator = entry.runtime_data

    def build(data: FinanceData) -> dict[str, Callable[[], Entity]]:
        return {
            description.key: partial(FinanceSensor, coordinator, description)
            for description in _descriptions(data)
        }

    sync_entities(coordinator, async_add_entities, PLATFORM, build)


class FinanceSensor(FinanceEntity, SensorEntity):
    """Ein Wert aus der App."""

    entity_description: FinanceSensorDescription

    def __init__(
        self, coordinator: FinanceCoordinator, description: FinanceSensorDescription
    ) -> None:
        """Beschreibung übernehmen."""
        super().__init__(coordinator, description.key)
        self.entity_description = description
        if description.placeholders:
            self._attr_translation_placeholders = dict(description.placeholders)

    @property
    def available(self) -> bool:
        """Nicht verfügbar, wenn die App nicht antwortet oder der Eintrag entfiel."""
        return super().available and self.entity_description.exists(
            self.coordinator.data
        )

    @property
    def native_value(self) -> float | date | datetime | None:
        """Aktueller Wert."""
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Ergänzende Angaben."""
        return self.entity_description.attributes(self.coordinator.data)

    @property
    def last_reset(self) -> datetime | None:
        """Monatsbeginn bei Werten des laufenden Monats."""
        if not self.entity_description.monthly:
            return None
        return dt_util.start_of_local_day(self.coordinator.data.month_start)
