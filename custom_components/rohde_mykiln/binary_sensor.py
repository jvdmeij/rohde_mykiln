"""Binary sensors for ROHDE myKiln."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import KilnStatus
from .coordinator import MyKilnConfigEntry
from .entity import MyKilnEntity


@dataclass(frozen=True, kw_only=True)
class MyKilnBinaryDescription(BinarySensorEntityDescription):
    """Describes a myKiln binary sensor."""

    value_fn: Callable[[KilnStatus], bool]
    live: bool = True


BINARY_SENSORS: tuple[MyKilnBinaryDescription, ...] = (
    MyKilnBinaryDescription(
        key="firing",
        translation_key="firing",
        device_class=BinarySensorDeviceClass.RUNNING,
        value_fn=lambda k: k.is_heating,
    ),
    MyKilnBinaryDescription(
        key="cooling",
        translation_key="cooling",
        value_fn=lambda k: k.is_cooling,
    ),
    MyKilnBinaryDescription(
        key="delayed_start",
        translation_key="delayed_start",
        value_fn=lambda k: k.is_delayed_start,
    ),
    MyKilnBinaryDescription(
        key="connected",
        live=False,
        translation_key="connected",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda k: k.is_communicating,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MyKilnConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        MyKilnBinarySensor(coordinator, kiln_id, description)
        for kiln_id in coordinator.data
        for description in BINARY_SENSORS
    )


class MyKilnBinarySensor(MyKilnEntity, BinarySensorEntity):
    """A myKiln binary sensor."""

    entity_description: MyKilnBinaryDescription

    def __init__(self, coordinator, kiln_id: int, description: MyKilnBinaryDescription) -> None:
        super().__init__(coordinator, kiln_id, description.key)
        self.entity_description = description
        self._live = description.live

    @property
    def is_on(self) -> bool | None:
        kiln = self.kiln
        return self.entity_description.value_fn(kiln) if kiln else None
