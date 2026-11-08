"""Diagnostics for ROHDE myKiln."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant

from .coordinator import MyKilnConfigEntry

TO_REDACT = {CONF_EMAIL, CONF_PASSWORD, "unique_id", "title"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: MyKilnConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "kilns": {
            kiln_id: {
                "name": kiln.name,
                "state": kiln.state,
                "setpoint": kiln.setpoint,
                "segment": kiln.segment,
                "phase": kiln.phase,
                "raw": kiln.raw,
            }
            for kiln_id, kiln in (coordinator.data or {}).items()
        },
    }
