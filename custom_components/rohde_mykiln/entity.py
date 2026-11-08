"""Base entity for ROHDE myKiln."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import KilnStatus
from .const import DOMAIN, MANUFACTURER
from .coordinator import MyKilnCoordinator


class MyKilnEntity(CoordinatorEntity[MyKilnCoordinator]):
    """One entity of one kiln."""

    _attr_has_entity_name = True
    # Live values (temperature, firing state…) are only meaningful while the
    # controller talks to the cloud; otherwise the server keeps showing the
    # last value it received, possibly days old.
    _live = False

    def __init__(self, coordinator: MyKilnCoordinator, kiln_id: int, key: str) -> None:
        super().__init__(coordinator)
        self._kiln_id = kiln_id
        self._attr_unique_id = f"{kiln_id}_{key}"
        kiln = coordinator.data[kiln_id]
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, str(kiln_id))},
            manufacturer=MANUFACTURER,
            model=kiln.name,
            name=f"{MANUFACTURER} {kiln.name}",
            configuration_url="https://www.mykiln.eu/overview/",
        )

    @property
    def kiln(self) -> KilnStatus | None:
        return self.coordinator.data.get(self._kiln_id) if self.coordinator.data else None

    @property
    def available(self) -> bool:
        kiln = self.kiln
        if not super().available or kiln is None:
            return False
        return kiln.is_communicating or not self._live
