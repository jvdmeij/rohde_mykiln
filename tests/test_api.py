"""Tests for the myKiln client against a fake Django-like server."""
import importlib.util, pathlib, sys
from datetime import timezone
import aiohttp
from aiohttp import web
import pytest

_spec = importlib.util.spec_from_file_location(
    "mykiln_api", pathlib.Path(__file__).parents[1] / "custom_components/rohde_mykiln/api.py")
api = importlib.util.module_from_spec(_spec); sys.modules["mykiln_api"] = api; _spec.loader.exec_module(api)

# Captured from www.mykiln.eu on 2026-11-08 (cooling after a firing)
STATUS_COOLING = [{"id": 7126, "is_configured": True, "zones": 1, "control_method": "automatic",
  "kiln_status_summary": "Afkoelen", "is_communicating": True, "is_cooling": True, "is_delayed_start": False,
  "start_time_remaining": "", "temperature_1": "315°C", "temperature_2": "-°C", "temperature_3": "-°C",
  "program_title": "-", "firing_status": "-", "is_firing": False, "firing_duration": "-", "firing_percentage": "",
  "past_firings": [{"name": "07/11/2026 07:16", "url": "/firing_edit/256006/"}],
  "comms_status": "Laatst bijgewerkt: 5 seconden geleden", "wifi_bars": 4}]
STATUS_FIRING = [dict(STATUS_COOLING[0], is_cooling=False, is_firing=True, temperature_1="842°C",
  program_title="Glazuur 1220", firing_percentage="63%", firing_duration="6:12 h", firing_id=256006)]
ENTRIES = {"success": True, "firing_id": 256006, "temperature_setpoint": [5.2, 850.4],
  "segment_number": [1, 2], "status": ["ramp_heating", "ramp_heating"],
  "program_segments": [{}, {}, {}]}
# End of the program (seen 2026-12-13): the firing record is still open
# (is_firing) while the kiln already cools (is_cooling); the curve says cooling.
STATUS_FIRING_COOLING = [dict(STATUS_FIRING[0], is_cooling=True, temperature_1="1199°C",
  kiln_status_summary="Actief", firing_status="Afkoelen", firing_percentage="100%")]
ENTRIES_COOLING = dict(ENTRIES, status=["ramp_heating", "cooling"])
LOGIN_HTML = """<form method="post" action=""><input type="hidden"
  name="csrfmiddlewaretoken" value="tok123"><input name="email"><input name="password" type="password"></form>"""
OVERVIEW_HTML = '<a class="nav-link" id="kiln-tab-7126" data-toggle="tab"\n href="#kiln-7126"\n aria-controls="home">Ecotop60</a>'


def test_parse_cooling():
    k = api.parse_kiln(STATUS_COOLING[0], "Ecotop60", timezone.utc)
    assert k.temperatures == [315.0, None, None] and k.unit == "°C"
    assert k.state == "cooling" and not k.is_firing
    assert k.program_title is None and k.firing_progress is None and k.firing_id is None
    assert k.last_firing_id == 256006 and k.last_firing_start.isoformat() == "2026-11-07T07:16:00+00:00"
    assert k.wifi_bars == 4


def test_parse_firing_with_entries():
    k = api.parse_kiln(STATUS_FIRING[0])
    api.apply_firing_entries(k, ENTRIES)
    assert k.state == "firing" and k.firing_progress == 63 and k.firing_id == 256006
    assert k.setpoint == 850.4 and k.segment == 2 and k.segment_count == 3 and k.phase == "ramp_heating"


def test_cooling_wins_over_firing_at_end_of_program():
    k = api.parse_kiln(STATUS_FIRING_COOLING[0])
    api.apply_firing_entries(k, ENTRIES_COOLING)
    assert k.state == "cooling" and k.is_firing and not k.is_heating
    assert k.phase == "cooling" and k.firing_progress == 100


def test_heating_while_firing():
    assert api.parse_kiln(STATUS_FIRING[0]).is_heating


def test_offline_wins():
    assert api.parse_kiln(dict(STATUS_FIRING[0], is_communicating=False)).state == "offline"


def test_names():
    assert api.parse_kiln_names(OVERVIEW_HTML) == {7126: "Ecotop60"}


def make_app(state):
    async def login(request):
        if request.method == "GET":
            resp = web.Response(text=LOGIN_HTML, content_type="text/html")
            resp.set_cookie("csrftoken", "tok123")
            return resp
        form = await request.post()
        assert form["csrfmiddlewaretoken"] == "tok123"
        assert request.headers.get("Referer", "").endswith("/login/")
        state["logins"] += 1
        if form["password"] != "good":
            return web.Response(text=LOGIN_HTML, content_type="text/html")
        resp = web.HTTPFound("/overview/")
        resp.set_cookie("sessionid", f"s{state['logins']}")
        raise resp

    def authed(request):
        return request.cookies.get("sessionid") == state["valid"] or (
            state["valid"] is None and "sessionid" in request.cookies)

    async def overview(request):
        if not authed(request):
            raise web.HTTPFound("/login/?next=/overview/")
        return web.Response(text=OVERVIEW_HTML, content_type="text/html")

    async def status(request):
        if not authed(request):
            raise web.HTTPFound("/login/?next=/kilns_get_status/")
        return web.json_response(STATUS_FIRING)

    async def entries(request):
        return web.json_response(ENTRIES)

    app = web.Application()
    app.router.add_route("*", "/login/", login)
    app.router.add_get("/overview/", overview)
    app.router.add_get("/kilns_get_status/", status)
    app.router.add_get("/firing_get_entries/{fid}/", entries)
    return app


async def test_login_poll_and_relogin(socket_enabled, aiohttp_server):
    state = {"logins": 0, "valid": None}
    server = await aiohttp_server(make_app(state))
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        c = api.MyKilnClient(s, "a@b.nl", "good", base_url=str(server.make_url("")))
        await c.login()
        assert state["logins"] == 1
        assert (await c.get_status())[0]["id"] == 7126
        assert await c.get_kiln_names() == {7126: "Ecotop60"}
        assert (await c.get_firing_entries(256006))["success"]
        # Server forgets the session -> client logs in again transparently.
        state["valid"] = "something-else"
        state["logins_before"] = state["logins"]
        with pytest.raises(api.MyKilnAuthError):
            # new cookie s2 won't match 'something-else' either -> gives up after one retry
            await c.get_status()
        state["valid"] = None
        assert (await c.get_status())[0]["id"] == 7126
        assert state["logins"] >= 2


async def test_bad_password(socket_enabled, aiohttp_server):
    server = await aiohttp_server(make_app({"logins": 0, "valid": None}))
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as s:
        c = api.MyKilnClient(s, "a@b.nl", "wrong", base_url=str(server.make_url("")))
        with pytest.raises(api.MyKilnAuthError):
            await c.login()


# What myKiln returns for a controller that has been off for a while: the
# server still has the last values it received.
STATUS_OFFLINE = [dict(STATUS_COOLING[0], is_communicating=False, is_cooling=True,
  kiln_status_summary="De regelaar communiceert niet", wifi_bars=0,
  comms_status="Laatst bijgewerkt: 3 dagen geleden")]
