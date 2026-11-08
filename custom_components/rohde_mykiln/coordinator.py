"""Data update coordinator for ROHDE myKiln."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    KilnStatus,
    MyKilnAuthError,
    MyKilnClient,
    MyKilnError,
    apply_firing_entries,
    parse_kiln,
)
from .const import (
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    NAME_REFRESH_INTERVAL,
    OFFLINE_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

type MyKilnConfigEntry = ConfigEntry[MyKilnCoordinator]


class MyKilnCoordinator(DataUpdateCoordinator[dict[int, KilnStatus]]):
    """Polls /kilns_get_status/ and, while firing, the live curve."""

    config_entry: MyKilnConfigEntry

    def __init__(self, hass: HomeAssistant, entry: MyKilnConfigEntry, client: MyKilnClient) -> None:
        interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
        )
        self.client = client
        self._online_interval = timedelta(seconds=interval)
        self._offline_interval = max(self._online_interval, timedelta(seconds=OFFLINE_SCAN_INTERVAL))
        self._names: dict[int, str] = {}
        self._names_fetched: datetime | None = None

    async def _async_update_data(self) -> dict[int, KilnStatus]:
        try:
            raw_kilns = await self.client.get_status()

            now = dt_util.utcnow()
            unknown = any(int(k["id"]) not in self._names for k in raw_kilns)
            if unknown or not self._names_fetched or now - self._names_fetched > NAME_REFRESH_INTERVAL:
                names = await self.client.get_kiln_names()
                if names:
                    self._names = names
                self._names_fetched = now

            tz = dt_util.get_default_time_zone()
            kilns: dict[int, KilnStatus] = {}
            for raw in raw_kilns:
                kiln = parse_kiln(raw, self._names.get(int(raw["id"])), tz)
                if kiln.is_firing and kiln.firing_id:
                    try:
                        entries = await self.client.get_firing_entries(kiln.firing_id)
                    except MyKilnAuthError:
                        raise
                    except MyKilnError as err:
                        _LOGGER.debug("No live curve for firing %s: %s", kiln.firing_id, err)
                    else:
                        apply_firing_entries(kiln, entries)
                kilns[kiln.id] = kiln
            self._adapt_interval(kilns)
            return kilns
        except MyKilnAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except MyKilnError as err:
            raise UpdateFailed(str(err)) from err

    def _adapt_interval(self, kilns: dict[int, KilnStatus]) -> None:
        """Poll slowly while every controller is off, normally otherwise."""
        any_online = any(k.is_communicating for k in kilns.values())
        wanted = self._online_interval if any_online else self._offline_interval
        if wanted != self.update_interval:
            _LOGGER.debug(
                "%s, polling every %ss",
                "Controller online" if any_online else "No controller online",
                int(wanted.total_seconds()),
            )
            self.update_interval = wanted
