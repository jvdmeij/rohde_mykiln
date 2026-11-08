"""Sensors for ROHDE myKiln."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import KilnStatus
from .const import KILN_STATES
from .coordinator import MyKilnConfigEntry
from .entity import MyKilnEntity


@dataclass(frozen=True, kw_only=True)
class MyKilnSensorDescription(SensorEntityDescription):
    """Describes a myKiln sensor."""

    value_fn: Callable[[KilnStatus], Any]
    exists_fn: Callable[[KilnStatus], bool] = lambda _: True
    attrs_fn: Callable[[KilnStatus], dict[str, Any]] | None = None
    is_temperature: bool = False
    live: bool = True


def _temp(zone: int) -> Callable[[KilnStatus], float | None]:
    return lambda k: k.temperatures[zone - 1]


SENSORS: tuple[MyKilnSensorDescription, ...] = (
    MyKilnSensorDescription(
        key="temperature",
        translation_key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        is_temperature=True,
        value_fn=_temp(1),
    ),
    MyKilnSensorDescription(
        key="temperature_zone_2",
        translation_key="temperature_zone_2",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        is_temperature=True,
        value_fn=_temp(2),
        exists_fn=lambda k: k.zones >= 2,
    ),
    MyKilnSensorDescription(
        key="temperature_zone_3",
        translation_key="temperature_zone_3",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        is_temperature=True,
        value_fn=_temp(3),
        exists_fn=lambda k: k.zones >= 3,
    ),
    MyKilnSensorDescription(
        key="setpoint",
        translation_key="setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        is_temperature=True,
        value_fn=lambda k: k.setpoint if k.is_firing else None,
    ),
    MyKilnSensorDescription(
        key="state",
        live=False,
        translation_key="state",
        device_class=SensorDeviceClass.ENUM,
        options=KILN_STATES,
        value_fn=lambda k: k.state,
        attrs_fn=lambda k: {"status_text": k.status_summary},
    ),
    MyKilnSensorDescription(
        key="program",
        translation_key="program",
        value_fn=lambda k: k.program_title if k.is_firing or k.is_delayed_start else None,
    ),
    MyKilnSensorDescription(
        key="firing_progress",
        translation_key="firing_progress",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda k: k.firing_progress if k.is_firing else None,
    ),
    MyKilnSensorDescription(
        key="firing_duration",
        translation_key="firing_duration",
        value_fn=lambda k: k.firing_duration if k.is_firing else None,
    ),
    MyKilnSensorDescription(
        key="segment",
        translation_key="segment",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda k: k.segment if k.is_firing else None,
        attrs_fn=lambda k: {"segment_count": k.segment_count},
    ),
    MyKilnSensorDescription(
        key="phase",
        translation_key="phase",
        value_fn=lambda k: k.phase if k.is_firing else None,
        attrs_fn=lambda k: {"firing_status": k.firing_status},
    ),
    MyKilnSensorDescription(
        key="start_time_remaining",
        translation_key="start_time_remaining",
        value_fn=lambda k: k.start_time_remaining if k.is_delayed_start else None,
    ),
    MyKilnSensorDescription(
        key="last_firing_start",
        live=False,
        translation_key="last_firing_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda k: k.last_firing_start,
        attrs_fn=lambda k: {
            "firing_url": f"https://www.mykiln.eu/firing_edit/{k.last_firing_id}/"
            if k.last_firing_id
            else None
        },
    ),
    MyKilnSensorDescription(
        key="wifi_signal",
        translation_key="wifi_signal",
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda k: k.wifi_bars,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MyKilnConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        MyKilnSensor(coordinator, kiln_id, description)
        for kiln_id, kiln in coordinator.data.items()
        for description in SENSORS
        if description.exists_fn(kiln)
    )


class MyKilnSensor(MyKilnEntity, SensorEntity):
    """A myKiln sensor."""

    entity_description: MyKilnSensorDescription

    def __init__(self, coordinator, kiln_id: int, description: MyKilnSensorDescription) -> None:
        super().__init__(coordinator, kiln_id, description.key)
        self.entity_description = description
        self._live = description.live

    @property
    def native_value(self) -> Any:
        kiln = self.kiln
        return self.entity_description.value_fn(kiln) if kiln else None

    @property
    def native_unit_of_measurement(self) -> str | None:
        if self.entity_description.is_temperature:
            kiln = self.kiln
            return (
                UnitOfTemperature.FAHRENHEIT
                if kiln and kiln.unit == "°F"
                else UnitOfTemperature.CELSIUS
            )
        return self.entity_description.native_unit_of_measurement

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        kiln = self.kiln
        if kiln and self.entity_description.attrs_fn:
            return self.entity_description.attrs_fn(kiln)
        return None
