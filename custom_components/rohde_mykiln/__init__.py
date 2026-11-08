"""The ROHDE myKiln integration (read-only)."""

from __future__ import annotations

import aiohttp

from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import MyKilnAuthError, MyKilnClient, MyKilnError
from .coordinator import MyKilnConfigEntry, MyKilnCoordinator

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR]


def create_client(hass: HomeAssistant, email: str, password: str) -> MyKilnClient:
    """Client with its own cookie jar, so the Django session stays separate."""
    # HA detaches it on shutdown; we detach it on unload (reload/removal).
    session = async_create_clientsession(hass, cookie_jar=aiohttp.CookieJar())
    return MyKilnClient(session, email, password)


async def async_setup_entry(hass: HomeAssistant, entry: MyKilnConfigEntry) -> bool:
    """Set up ROHDE myKiln from a config entry."""
    client = create_client(hass, entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD])
    entry.async_on_unload(client.session.detach)

    try:
        await client.login()
    except MyKilnAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except MyKilnError as err:
        raise ConfigEntryNotReady(str(err)) from err

    coordinator = MyKilnCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: MyKilnConfigEntry) -> None:
    """Reload when options (poll interval) change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: MyKilnConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
