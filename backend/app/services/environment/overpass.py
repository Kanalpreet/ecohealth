"""OpenStreetMap Overpass API client: hospitals near a point (Travel Mode).

Data: © OpenStreetMap contributors, ODbL 1.0 (attribution required wherever shown).
Fair use (https://dev.overpass-api.de/overpass-doc/en/preface/commons.html): an
identifying User-Agent, at most 2 concurrent requests from this process, small
queries, and results cached for 30 days per grid cell (docs/caching.md).
"""

import asyncio
import math
import re
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.services.environment.errors import ProviderUnavailableError
from app.services.environment.http import ProviderHttpClient
from app.services.environment.models import Hospital, HospitalReport
from app.services.environment.open_meteo import parse_response

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
PROVIDER = "openstreetmap-overpass"
USER_AGENT = "EcoHealth/0.1 (climate-health awareness prototype; non-commercial student project)"

SEARCH_RADII_KM = (30.0, 60.0)  # 30 km first, widened to 60 km if nothing is found
QUERY_TIMEOUT_SECONDS = 25  # server-side [timeout:..]
HTTP_TIMEOUT = httpx.Timeout(35.0, connect=5.0)  # a busy public server answers in 20-40 s
MAX_ATTEMPTS = 2  # fair use: at most one retry
MAX_STORED = 25  # nearest hospitals kept per cell (the plan shows up to 3 per stop)
MAX_CONCURRENT_REQUESTS = 2  # Overpass allows ~2 query slots per IP
NAME_MAX_LENGTH = 120
PHONE_MAX_LENGTH = 40
_PHONE_ALLOWED = re.compile(r"^[0-9+()\-. ]{5,40}$")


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
    def __init__(self, http: ProviderHttpClient) -> None:
        self._http = http
        self._slots = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

    async def get_hospitals(self, latitude: float, longitude: float) -> HospitalReport:
        hospitals: list[Hospital] = []
        radius = SEARCH_RADII_KM[0]
        for radius in SEARCH_RADII_KM:
            async with self._slots:
                data = await self._http.get_json(
                    OVERPASS_URL,
                    params={"data": build_query(latitude, longitude, radius)},
                    headers={"User-Agent": USER_AGENT},
                )
            hospitals = parse_hospitals(data, latitude, longitude)
            if hospitals:
                break
        return HospitalReport(hospitals=hospitals[:MAX_STORED], radius_km=radius)
