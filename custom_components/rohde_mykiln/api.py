"""Small async client for the ROHDE myKiln web app (www.mykiln.eu).

The web app is a Django site with session-cookie authentication. There is no
official API, so this client uses the same JSON endpoints the browser version
polls. It is read-only by design: ROHDE does not support remote control of a
kiln, and this client never calls any endpoint that changes data.

This module deliberately has no Home Assistant imports, so it can be tested
on its own.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
import logging
import re
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

BASE_URL = "https://www.mykiln.eu"
LOGIN_PATH = "/login/"
OVERVIEW_PATH = "/overview/"
STATUS_PATH = "/kilns_get_status/"
ENTRIES_PATH = "/firing_get_entries/{firing_id}/"

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)
USER_AGENT = "HomeAssistant-RohdeMyKiln/1.0"

_CSRF_INPUT_RE = re.compile(r"<input[^>]*name=[\"']csrfmiddlewaretoken[\"'][^>]*>", re.I)
_VALUE_RE = re.compile(r"value=[\"']([^\"']+)[\"']", re.I)
_KILN_TAB_RE = re.compile(r'id="kiln-tab-(\d+)"[^>]*>\s*([^<]+?)\s*</a>', re.S)
_NUMBER_RE = re.compile(r"-?\d+(?:[.,]\d+)?")
_FIRING_URL_RE = re.compile(r"/firing_edit/(\d+)/")


class MyKilnError(Exception):
    """Base error."""


class MyKilnAuthError(MyKilnError):
    """Login failed or the session could not be restored."""


class MyKilnConnectionError(MyKilnError):
    """The server could not be reached or answered unexpectedly."""


# --------------------------------------------------------------------------- #
# Parsing helpers
# --------------------------------------------------------------------------- #


def parse_number(value: Any) -> float | None:
    """Pull the first number out of a value like '315°C', '45%' or 12."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = _NUMBER_RE.search(str(value))
    if not match:
        return None
    return float(match.group(0).replace(",", "."))


def parse_temperature(value: Any) -> tuple[float | None, str | None]:
    """Parse '315°C' / '-°C' / '600°F' into (value, unit)."""
    if value is None:
        return None, None
    text = str(value)
    unit = "°F" if "F" in text else "°C" if "C" in text else None
    return parse_number(text), unit


def parse_firing_start(name: str | None, tz: tzinfo | None) -> datetime | None:
    """Parse a past-firing label like '07/11/2026 07:16' (dd/mm/yyyy hh:mm)."""
    if not name:
        return None
    for fmt in ("%d/%m/%Y %H:%M", "%d.%m.%Y %H:%M", "%m/%d/%Y %H:%M"):
        try:
            parsed = datetime.strptime(name.strip(), fmt)
        except ValueError:
            continue
        return parsed.replace(tzinfo=tz) if tz else parsed
    return None


def _clean(value: Any) -> Any:
    """Turn the web app's placeholder values ('-', '') into None."""
    if isinstance(value, str) and value.strip() in ("", "-"):
        return None
    return value


@dataclass
class KilnStatus:
    """Parsed status of one kiln."""

    id: int
    name: str
    raw: dict[str, Any] = field(repr=False)
    is_configured: bool = False
    zones: int = 1
    control_method: str | None = None
    status_summary: str | None = None
    is_communicating: bool = False
    is_cooling: bool = False
    is_firing: bool = False
    is_delayed_start: bool = False
    start_time_remaining: str | None = None
    temperatures: list[float | None] = field(default_factory=lambda: [None, None, None])
    unit: str = "°C"
    program_title: str | None = None
    firing_status: str | None = None
    firing_duration: str | None = None
    firing_progress: float | None = None
    firing_id: int | None = None
    last_firing_id: int | None = None
    last_firing_start: datetime | None = None
    comms_status: str | None = None
    wifi_bars: int | None = None
    # Filled from the live firing curve while a firing runs.
    setpoint: float | None = None
    segment: int | None = None
    phase: str | None = None
    segment_count: int | None = None

    @property
    def state(self) -> str:
        """Overall state, independent of the account language."""
        if not self.is_communicating:
            return "offline"
        if self.is_delayed_start:
            return "delayed_start"
        # At the end of a program myKiln reports is_firing and is_cooling
        # together (the firing record stays open while the kiln cools), so
        # cooling wins.
        if self.is_cooling:
            return "cooling"
        if self.is_firing:
            return "firing"
        return "idle"

    @property
    def is_heating(self) -> bool:
        """Firing and not yet in the cooling part at the end of the program."""
        return self.is_firing and not self.is_cooling


def parse_kiln(raw: dict[str, Any], name: str | None = None, tz: tzinfo | None = None) -> KilnStatus:
    """Turn one item of /kilns_get_status/ into a KilnStatus."""
    kiln_id = int(raw["id"])
    temps: list[float | None] = []
    unit = "°C"
    for idx in (1, 2, 3):
        value, temp_unit = parse_temperature(raw.get(f"temperature_{idx}"))
        temps.append(value)
        if temp_unit and idx == 1:
            unit = temp_unit

    past = raw.get("past_firings") or []
    last_firing_id = None
    last_start = None
    if past:
        url_match = _FIRING_URL_RE.search(past[0].get("url") or "")
        last_firing_id = int(url_match.group(1)) if url_match else None
        last_start = parse_firing_start(past[0].get("name"), tz)

    firing_id = raw.get("firing_id")
    wifi = raw.get("wifi_bars")

    return KilnStatus(
        id=kiln_id,
        name=name or f"Kiln {kiln_id}",
        raw=raw,
        is_configured=bool(raw.get("is_configured")),
        zones=int(raw.get("zones") or 1),
        control_method=_clean(raw.get("control_method")),
        status_summary=_clean(raw.get("kiln_status_summary")),
        is_communicating=bool(raw.get("is_communicating")),
        is_cooling=bool(raw.get("is_cooling")),
        is_firing=bool(raw.get("is_firing")),
        is_delayed_start=bool(raw.get("is_delayed_start")),
        start_time_remaining=_clean(raw.get("start_time_remaining")),
        temperatures=temps,
        unit=unit,
        program_title=_clean(raw.get("program_title")),
        firing_status=_clean(raw.get("firing_status")),
        firing_duration=_clean(raw.get("firing_duration")),
        firing_progress=parse_number(_clean(raw.get("firing_percentage"))),
        firing_id=int(firing_id) if isinstance(firing_id, (int, str)) and str(firing_id).isdigit() and int(firing_id) > 0 else None,
        last_firing_id=last_firing_id,
        last_firing_start=last_start,
        comms_status=_clean(raw.get("comms_status")),
        wifi_bars=int(wifi) if isinstance(wifi, (int, float)) else None,
    )


def apply_firing_entries(kiln: KilnStatus, entries: dict[str, Any]) -> None:
    """Add the latest point of the live firing curve to a KilnStatus."""

    def last(key: str) -> Any:
        values = entries.get(key) or []
        return values[-1] if values else None

    setpoint = last("temperature_setpoint")
    segment = last("segment_number")
    kiln.setpoint = parse_number(setpoint)
    kiln.segment = int(segment) if isinstance(segment, (int, float)) else None
    kiln.phase = last("status")
    segments = entries.get("program_segments")
    kiln.segment_count = len(segments) if isinstance(segments, list) and segments else None


def parse_kiln_names(html: str) -> dict[int, str]:
    """Read kiln names from the overview page tabs."""
    return {int(kid): name.strip() for kid, name in _KILN_TAB_RE.findall(html)}


# --------------------------------------------------------------------------- #
# Client
# --------------------------------------------------------------------------- #


class MyKilnClient:
    """Read-only client for www.mykiln.eu.

    The aiohttp session must have its own cookie jar (unsafe=False is fine);
    the Django session cookie lives there.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        email: str,
        password: str,
        base_url: str = BASE_URL,
    ) -> None:
        self._session = session
        self._email = email
        self._password = password
        self._base = base_url.rstrip("/")
        self._lock = asyncio.Lock()
        self._logged_in = False

    @property
    def session(self) -> aiohttp.ClientSession:
        """The underlying HTTP session."""
        return self._session

    def _url(self, path: str) -> str:
        return f"{self._base}{path}"

    async def login(self) -> None:
        """Log in (or log in again)."""
        async with self._lock:
            await self._login()

    async def _login(self) -> None:
        self._logged_in = False
        headers = {"User-Agent": USER_AGENT}
        try:
            async with self._session.get(
                self._url(LOGIN_PATH), headers=headers, timeout=REQUEST_TIMEOUT
            ) as resp:
                html = await resp.text()
                if resp.status >= 500:
                    raise MyKilnConnectionError(f"Login page answered {resp.status}")

            token = None
            if (tag := _CSRF_INPUT_RE.search(html)) and (val := _VALUE_RE.search(tag.group(0))):
                token = val.group(1)
            if token is None:
                cookie = self._session.cookie_jar.filter_cookies(self._url(LOGIN_PATH)).get("csrftoken")
                token = cookie.value if cookie else None
            if token is None:
                raise MyKilnConnectionError("No CSRF token on the login page")

            data = {
                "csrfmiddlewaretoken": token,
                "email": self._email,
                "password": self._password,
            }
            post_headers = {
                **headers,
                "Referer": self._url(LOGIN_PATH),
                "Origin": self._base,
            }
            async with self._session.post(
                self._url(LOGIN_PATH),
                data=data,
                headers=post_headers,
                allow_redirects=True,
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                await resp.read()
                final_url = str(resp.url)
                status = resp.status
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise MyKilnConnectionError(f"Cannot reach myKiln: {err}") from err

        if status >= 500:
            raise MyKilnConnectionError(f"Login answered {status}")
        if "/login" in final_url or status in (401, 403):
            raise MyKilnAuthError("Login refused, check e-mail and password")
        self._logged_in = True
        _LOGGER.debug("Logged in to myKiln")

    async def _request(self, path: str, *, want_json: bool = True) -> Any:
        """GET a page, logging in again once if the session has expired."""
        for attempt in (1, 2):
            if not self._logged_in:
                async with self._lock:
                    if not self._logged_in:
                        await self._login()
            headers = {
                "User-Agent": USER_AGENT,
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json" if want_json else "text/html",
            }
            try:
                async with self._session.get(
                    self._url(path),
                    headers=headers,
                    allow_redirects=False,
                    timeout=REQUEST_TIMEOUT,
                ) as resp:
                    location = resp.headers.get("Location", "")
                    ctype = resp.headers.get("Content-Type", "")
                    status = resp.status
                    expired = (
                        status in (401, 403)
                        or (status in (301, 302, 303, 307, 308) and "login" in location)
                        or (want_json and status == 200 and "json" not in ctype)
                    )
                    if expired:
                        self._logged_in = False
                        if attempt == 1:
                            _LOGGER.debug("myKiln session expired, logging in again")
                            continue
                        raise MyKilnAuthError("Session could not be restored")
                    if status >= 400:
                        raise MyKilnConnectionError(f"{path} answered {status}")
                    if want_json:
                        return await resp.json(content_type=None)
                    return await resp.text()
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
                raise MyKilnConnectionError(f"Request to {path} failed: {err}") from err
        raise MyKilnAuthError("Session could not be restored")

    async def get_kiln_names(self) -> dict[int, str]:
        """Kiln id -> name, as shown in the web app."""
        try:
            html = await self._request(OVERVIEW_PATH, want_json=False)
        except MyKilnConnectionError:
            return {}
        return parse_kiln_names(html)

    async def get_status(self) -> list[dict[str, Any]]:
        """Raw status for all kilns on the account."""
        data = await self._request(STATUS_PATH)
        if not isinstance(data, list):
            raise MyKilnConnectionError("Unexpected status payload")
        return data

    async def get_firing_entries(self, firing_id: int) -> dict[str, Any]:
        """The full curve of one firing (live while it runs)."""
        data = await self._request(ENTRIES_PATH.format(firing_id=firing_id))
        if not isinstance(data, dict) or not data.get("success"):
            raise MyKilnConnectionError(f"No curve for firing {firing_id}")
        return data
