"""OpenStreetMap Overpass API client: hospitals near a point (Travel Mode).

Data: © OpenStreetMap contributors, ODbL 1.0 (attribution required wherever shown).
Fair use (https://dev.overpass-api.de/overpass-doc/en/preface/commons.html): an
identifying User-Agent, at most 2 concurrent requests from this process, small
queries, and results cached for 30 days per grid cell (docs/caching.md).
"""

import asyncio
import logging
import math
import re
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.services.environment.errors import ProviderError, ProviderUnavailableError
from app.services.environment.http import ProviderHttpClient
from app.services.environment.models import Hospital, HospitalReport
from app.services.environment.open_meteo import parse_response

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
# Other public Overpass instances with WORLDWIDE data (https://wiki.openstreetmap.org/wiki/Overpass_API),
# tried in order, once each, only after the main server has failed. Regional instances
# (e.g. Switzerland-only) are left out; so are ones that no longer resolve (overpass.osm.jp)
# or were unreachable when checked (overpass.openstreetmap.ru, Dec 2026).
MIRROR_URLS: tuple[str, ...] = (
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)
MIRROR_HTTP_TIMEOUT = httpx.Timeout(15.0, connect=5.0)  # short: a fallback, not a second long wait
PROVIDER = "openstreetmap-overpass"
USER_AGENT = "EcoHealth/0.1 (climate-health awareness prototype; non-commercial student project)"

SEARCH_RADII_KM = (30.0, 60.0)  # 30 km first, widened to 60 km if nothing is found
QUERY_TIMEOUT_SECONDS = 25  # server-side [timeout:..]
HTTP_TIMEOUT = httpx.Timeout(35.0, connect=5.0)  # a busy public server answers in 20-40 s
MAX_ATTEMPTS = 2  # fair use: at most one retry
# A busy public server answers "502 ... at capacity" (or times out) within a second; retrying
# 0.5 s later only hits the same full queue, so the single retry waits a few seconds.
RETRY_DELAY_SECONDS = 5.0
MAX_STORED = 25  # nearest hospitals kept per cell (the plan shows up to 3 per stop)
MAX_CONCURRENT_REQUESTS = 2  # Overpass allows ~2 query slots per IP
NAME_MAX_LENGTH = 120
PHONE_MAX_LENGTH = 40
_PHONE_ALLOWED = re.compile(r"^[0-9+()\-. ]{5,40}$")

logger = logging.getLogger(__name__)


class _Center(BaseModel):
    lat: float
    lon: float


class _Element(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: str
    id: int
    lat: float | None = None
    lon: float | None = None
    center: _Center | None = None
    tags: dict[str, str] = Field(default_factory=dict)


class _OverpassResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    elements: list[_Element]
    remark: str | None = None


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance (haversine, mean Earth radius 6,371 km)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def build_query(latitude: float, longitude: float, radius_km: float) -> str:
    return (
        f"[out:json][timeout:{QUERY_TIMEOUT_SECONDS}];"
        f'nwr["amenity"="hospital"](around:{int(radius_km * 1000)},{latitude:.4f},{longitude:.4f});'
        "out center tags;"
    )


def _phone(tags: dict[str, str]) -> str | None:
    raw = tags.get("phone") or tags.get("contact:phone")
    if not raw:
        return None
    first = raw.split(";")[0].strip()[:PHONE_MAX_LENGTH]
    return first if _PHONE_ALLOWED.match(first) else None  # never pass on odd strings as a phone


def _hospital(element: _Element) -> Hospital | None:
    if element.lat is not None and element.lon is not None:
        lat, lon = element.lat, element.lon
    elif element.center is not None:
        lat, lon = element.center.lat, element.center.lon
    else:
        return None
    name = (element.tags.get("name") or element.tags.get("name:en") or "").strip()
    if not name or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None  # unnamed or broken entries are not useful in an emergency list
    return Hospital(
        name=name[:NAME_MAX_LENGTH], latitude=lat, longitude=lon, phone=_phone(element.tags),
        osm_id=f"{element.type}/{element.id}",
    )


def parse_hospitals(data: Any, latitude: float, longitude: float) -> list[Hospital]:
    resp = parse_response(PROVIDER, _OverpassResponse, data)
    if resp.remark and "error" in resp.remark.lower():
        # Overpass reports server-side timeouts/overload as HTTP 200 with a remark.
        raise ProviderUnavailableError(PROVIDER, "query failed on the server (runtime error)")
    found: dict[str, Hospital] = {}
    for hospital in (_hospital(e) for e in resp.elements):
        if hospital is not None:
            found.setdefault(hospital.osm_id, hospital)  # first occurrence wins
    return sorted(found.values(), key=lambda h: (distance_km(latitude, longitude, h.latitude, h.longitude), h.osm_id))


class OverpassHospitalsClient:
    """`http` talks to the main server (its own retries). `mirror_http` (optional, one attempt,
    short timeout) is used for MIRROR_URLS, in order, only when the main server fails.
    Without `mirror_http` the main server's error is raised unchanged."""

    def __init__(
        self, http: ProviderHttpClient, mirror_http: ProviderHttpClient | None = None,
        mirror_urls: tuple[str, ...] = MIRROR_URLS,
    ) -> None:
        self._http = http
        self._mirror_http = mirror_http
        self._mirror_urls = mirror_urls if mirror_http is not None else ()
        self._slots = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

    async def _ask(self, http: ProviderHttpClient, url: str, query: str, latitude: float, longitude: float) -> list[Hospital]:
        async with self._slots:
            data = await http.get_json(url, params={"data": query}, headers={"User-Agent": USER_AGENT})
        return parse_hospitals(data, latitude, longitude)  # a server-side error remark raises here

    async def _search(self, latitude: float, longitude: float, radius: float) -> list[Hospital]:
        query = build_query(latitude, longitude, radius)
        try:
            return await self._ask(self._http, OVERPASS_URL, query, latitude, longitude)
        except ProviderError as primary:
            if not self._mirror_urls:
                raise
            for url in self._mirror_urls:
                host = httpx.URL(url).host  # safe to log (no query, no coordinates)
                try:
                    hospitals = await self._ask(self._mirror_http, url, query, latitude, longitude)
                except ProviderError as exc:
                    logger.info("%s: mirror %s failed (%s)", PROVIDER, host, exc.reason)
                    continue
                logger.info("%s: main server failed (%s); answered by mirror %s", PROVIDER, primary.reason, host)
                return hospitals
            raise ProviderUnavailableError(
                PROVIDER, f"{primary.reason}; {len(self._mirror_urls)} mirror server(s) also failed"
            ) from None

    async def get_hospitals(self, latitude: float, longitude: float) -> HospitalReport:
        hospitals: list[Hospital] = []
        radius = SEARCH_RADII_KM[0]
        for radius in SEARCH_RADII_KM:
            hospitals = await self._search(latitude, longitude, radius)
            if hospitals:
                break
        return HospitalReport(hospitals=hospitals[:MAX_STORED], radius_km=radius)
