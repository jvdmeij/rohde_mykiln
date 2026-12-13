"""Home Assistant tests: config flow, setup, entities, re-auth."""
from unittest.mock import patch
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.rohde_mykiln.const import DOMAIN
from custom_components.rohde_mykiln import api as kiln_api
from .test_api import STATUS_COOLING, STATUS_FIRING, STATUS_FIRING_COOLING, ENTRIES

P = "custom_components.rohde_mykiln.api.MyKilnClient"


def mock_client(status, names=None, login_exc=None):
    async def login(self):
        if login_exc: raise login_exc
    async def get_status(self): return status
    async def get_names(self): return names or {7126: "Ecotop60"}
    async def entries(self, fid): return ENTRIES
    return [patch(f"{P}.login", login), patch(f"{P}.get_status", get_status),
            patch(f"{P}.get_kiln_names", get_names), patch(f"{P}.get_firing_entries", entries)]


class many:
    def __init__(self, ps): self.ps = ps
    def __enter__(self): [p.start() for p in self.ps]
    def __exit__(self, *a): [p.stop() for p in self.ps]


async def test_flow_ok(hass):
    with many(mock_client(STATUS_COOLING)):
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        assert r["type"] is FlowResultType.FORM
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"email": "Bibi@Example.com ", "password": "x"})
        await hass.async_block_till_done()
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["data"]["email"] == "bibi@example.com"


async def test_flow_bad_auth(hass):
    with many(mock_client(STATUS_COOLING, login_exc=kiln_api.MyKilnAuthError())):
        r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"email": "a@b.nl", "password": "x"})
    assert r["errors"] == {"base": "invalid_auth"}


async def setup(hass, status):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="a@b.nl", data={"email": "a@b.nl", "password": "x"})
    entry.add_to_hass(hass)
    with many(mock_client(status)):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry


async def test_entities_cooling(hass):
    await setup(hass, STATUS_COOLING)
    assert hass.states.get("sensor.rohde_ecotop60_temperature").state == "315.0"
    assert hass.states.get("sensor.rohde_ecotop60_status").state == "cooling"
    assert hass.states.get("binary_sensor.rohde_ecotop60_cooling").state == "on"
    assert hass.states.get("binary_sensor.rohde_ecotop60_firing").state == "off"
    assert hass.states.get("sensor.rohde_ecotop60_setpoint").state == "unknown"
    assert hass.states.get("sensor.rohde_ecotop60_temperature_zone_2") is None
    print(sorted(hass.states.async_entity_ids()))


async def test_entities_firing(hass):
    await setup(hass, STATUS_FIRING)
    assert hass.states.get("sensor.rohde_ecotop60_setpoint").state == "850.4"
    assert hass.states.get("sensor.rohde_ecotop60_firing_progress").state == "63.0"
    assert hass.states.get("sensor.rohde_ecotop60_segment").state == "2"
    assert hass.states.get("sensor.rohde_ecotop60_program").state == "Glazuur 1220"


async def test_entities_end_of_program(hass):
    """Firing record still open while cooling: status cooling, live data stays."""
    await setup(hass, STATUS_FIRING_COOLING)
    assert hass.states.get("sensor.rohde_ecotop60_status").state == "cooling"
    assert hass.states.get("binary_sensor.rohde_ecotop60_cooling").state == "on"
    assert hass.states.get("binary_sensor.rohde_ecotop60_firing").state == "off"
    assert hass.states.get("sensor.rohde_ecotop60_temperature").state == "1199.0"
    assert hass.states.get("sensor.rohde_ecotop60_program").state == "Glazuur 1220"


async def test_reauth_on_expired_password(hass):
    entry = MockConfigEntry(domain=DOMAIN, unique_id="a@b.nl", data={"email": "a@b.nl", "password": "x"})
    entry.add_to_hass(hass)
    with many(mock_client(STATUS_COOLING, login_exc=kiln_api.MyKilnAuthError())):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.SETUP_ERROR
    assert any(f["context"]["source"] == "reauth" for f in hass.config_entries.flow.async_progress())


async def test_options(hass):
    entry = await setup(hass, STATUS_COOLING)
    with many(mock_client(STATUS_COOLING)):
        r = await hass.config_entries.options.async_init(entry.entry_id)
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"scan_interval": 60})
        await hass.async_block_till_done()
    assert entry.options["scan_interval"] == 60


from datetime import timedelta
from .test_api import STATUS_OFFLINE
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from homeassistant.util import dt as dt_util


async def test_controller_off_for_days(hass):
    """Stale live values must not show; status, connectivity and history stay."""
    entry = await setup(hass, STATUS_OFFLINE)
    # Stale 315 °C is hidden, so a "below 100 °C" automation can't fire on it.
    assert hass.states.get("sensor.rohde_ecotop60_temperature").state == "unavailable"
    assert hass.states.get("binary_sensor.rohde_ecotop60_cooling").state == "unavailable"
    assert hass.states.get("binary_sensor.rohde_ecotop60_firing").state == "unavailable"
    assert hass.states.get("sensor.rohde_ecotop60_status").state == "offline"
    assert hass.states.get("binary_sensor.rohde_ecotop60_connected").state == "off"
    assert hass.states.get("sensor.rohde_ecotop60_last_firing").state not in ("unavailable", "unknown")
    # Slow polling while nothing is online.
    coordinator = entry.runtime_data
    assert coordinator.update_interval == timedelta(seconds=120)


async def test_controller_comes_back(hass):
    entry = await setup(hass, STATUS_OFFLINE)
    coordinator = entry.runtime_data
    with many(mock_client(STATUS_COOLING)):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=130))
        await hass.async_block_till_done()
    assert hass.states.get("sensor.rohde_ecotop60_temperature").state == "315.0"
    assert hass.states.get("sensor.rohde_ecotop60_status").state == "cooling"
    assert coordinator.update_interval == timedelta(seconds=30)
