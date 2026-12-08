"""India place search for home locations and trip stops (GET /places/search).

Why the old trip search failed for Indian places (frontend/src/services/geocoding.js
called Open-Meteo directly from the browser):
1. Open-Meteo geocoding (GeoNames) only matches a place's main or listed alternate
   names: "Bangalore", "Pangong Tso", "Rohtang Pass" return NOTHING with countryCode=IN.
2. The frontend then ran a WORLDWIDE search, so "Bangalore" returned "Bangalore Town,
   Pakistan" and similar foreign places were offered as trip stops.
3. Lakes, passes and many hill-station spots are not in GeoNames at all.

Now (backend, India only):
1. Open-Meteo geocoding with countryCode=IN (free, no key); if nothing is found, again
   with a known alias (NAME_ALIASES: Bangalore -> Bengaluru) or without generic words
   (GENERIC_WORDS: "Rohtang Pass" -> "Rohtang", which finds "Rohtang La").
2. If that still finds nothing, Photon (photon.komoot.io, OpenStreetMap
   data, free, built for search-as-you-type; Nominatim's policy forbids autocomplete)
   with an India bounding box, keeping only results whose country code is IN.
3. A small curated list for well-known places both geocoders get wrong (PLACE_OVERRIDES).
Never worldwide. Results are cached in memory (CACHE_TTL_SECONDS) and Photon calls are
rate-limited per process; both send an identifying User-Agent. Only the typed text is
sent to the providers, never user data. Elevation for results without one comes from
the cached Open-Meteo elevation provider (CachedEnvironmentService.get_elevations).
"""

import asyncio
import logging
import time
from collections import OrderedDict
from collections.abc import Sequence
from typing import Any, Protocol

import httpx

from app.services.environment.errors import ProviderUnavailableError
from app.services.environment.ratelimit import SlidingWindowRateLimiter

logger = logging.getLogger(__name__)

OPEN_METEO_GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
PHOTON_URL = "https://photon.komoot.io/api/"
USER_AGENT = "EcoHealth/0.1 (climate-health awareness prototype; non-commercial student project)"
MAX_RESULTS = 10
MIN_QUERY_LENGTH = 2
MAX_QUERY_LENGTH = 100
HTTP_TIMEOUT = httpx.Timeout(6.0, connect=4.0)
PHOTON_TIMEOUT = httpx.Timeout(4.0, connect=3.0)  # last resort; the public server is often slow
# Old or common names GeoNames does not list -> the name Open-Meteo knows.
NAME_ALIASES: dict[str, str] = {
    "bangalore": "Bengaluru", "bombay": "Mumbai", "calcutta": "Kolkata", "madras": "Chennai",
    "gurgaon": "Gurugram", "poona": "Pune", "ooty": "Udhagamandalam", "trivandrum": "Thiruvananthapuram",
    "cochin": "Kochi", "baroda": "Vadodara", "mysore": "Mysuru", "benares": "Varanasi", "banaras": "Varanasi",
    "pondicherry": "Puducherry", "simla": "Shimla", "allahabad": "Prayagraj",
}
# Generic words dropped for a second Open-Meteo try ("Rohtang Pass" -> "Rohtang" -> "Rohtang La").
GENERIC_WORDS = {"pass", "lake", "tso", "hill", "hills", "station", "valley", "fort", "temple", "falls", "beach", "la"}
ELEVATION_TIMEOUT_SECONDS = 6.0
CACHE_TTL_SECONDS = 24 * 3600
DUPLICATE_DEGREES = 0.3
CACHE_MAX_ENTRIES = 1000
# India bounding box (min lon, min lat, max lon, max lat), for Photon.
INDIA_BBOX = (68.1, 6.5, 97.5, 37.1)
# Photon is a shared free service: stay well below its fair-use limits.
_photon_limiter = SlidingWindowRateLimiter("photon", [(30, 60.0), (1000, 3600.0)])

CITY_FEATURE_PREFIX = "PPL"  # GeoNames populated places (PPL, PPLA, PPLC, ...)
PHOTON_CITY_VALUES = {"city", "town", "village", "hamlet", "suburb", "neighbourhood", "quarter", "municipality"}
# OpenStreetMap kinds that are not useful as a home or trip place.
PHOTON_SKIP_KEYS = {
    "amenity", "shop", "office", "building", "highway", "craft", "healthcare", "railway", "aeroway",
    "landuse", "power", "man_made", "boundary", "emergency", "public_transport",
}

# Well-known places that both geocoders miss or put outside India. Coordinates are
# approximate (rounded to 2 decimals, like every stored point) and were checked on
# OpenStreetMap; elevation is filled from the elevation provider.
# Pangong Tso: OSM puts the lake's centre point in Tibet; this is the Indian shore near Lukung.
PLACE_OVERRIDES: tuple[dict[str, Any], ...] = (
    {"name": "Pangong Tso", "aliases": ("pangong", "pangong lake", "pangong tso"), "state": "Ladakh",
     "district": "Leh", "lat": 33.97, "lon": 78.45, "kind": "place"},
)


class ElevationSource(Protocol):
    async def get_elevations(self, points: Sequence[tuple[float, float]]) -> list[float | None]: ...


class _TtlCache:
    def __init__(self, ttl: float, max_entries: int) -> None:
        self.ttl, self.max_entries = ttl, max_entries
        self._items: OrderedDict[str, tuple[float, list[dict]]] = OrderedDict()

    def get(self, key: str) -> list[dict] | None:
        item = self._items.get(key)
        if item is None or item[0] < time.monotonic():
            self._items.pop(key, None)
            return None
        self._items.move_to_end(key)
        return item[1]

    def put(self, key: str, value: list[dict]) -> None:
        self._items[key] = (time.monotonic() + self.ttl, value)
        self._items.move_to_end(key)
        while len(self._items) > self.max_entries:
            self._items.popitem(last=False)


_cache = _TtlCache(CACHE_TTL_SECONDS, CACHE_MAX_ENTRIES)


def normalise_query(q: str) -> str:
    return " ".join(q.split())[:MAX_QUERY_LENGTH]


def _round(value: float) -> float:
    return round(float(value), 5)


def _retries(q: str) -> list[str]:
    """Other spellings to try on Open-Meteo when the typed text finds nothing."""
    out: list[str] = []
    alias = NAME_ALIASES.get(q.lower())
    if alias:
        out.append(alias)
    words = [w for w in q.split() if w.lower() not in GENERIC_WORDS]
    if words and len(" ".join(words)) >= MIN_QUERY_LENGTH + 1 and " ".join(words).lower() != q.lower():
        out.append(" ".join(words))
    return out


def _overrides(q: str) -> list[dict]:
    key = q.lower()
    if len(key) < 3:
        return []
    out = []
    for o in PLACE_OVERRIDES:
        if any(alias.startswith(key) or key.startswith(alias) for alias in o["aliases"]):
            out.append({k: o[k] for k in ("name", "state", "district", "lat", "lon", "kind")} | {"elevation_m": None})
    return out


async def _open_meteo(client: httpx.AsyncClient, q: str) -> list[dict]:
    params = {"name": q, "count": MAX_RESULTS, "language": "en", "format": "json", "countryCode": "IN"}
    resp = await client.get(OPEN_METEO_GEOCODING_URL, params=params)
    resp.raise_for_status()
    out = []
    for r in resp.json().get("results") or []:
        if r.get("country_code") != "IN" or r.get("latitude") is None or r.get("longitude") is None:
            continue
        elevation = r.get("elevation")
        out.append({
            "name": r.get("name") or q,
            "state": r.get("admin1"),
            "district": r.get("admin2"),
            "lat": _round(r["latitude"]),
            "lon": _round(r["longitude"]),
            "elevation_m": float(elevation) if isinstance(elevation, (int, float)) else None,
            "kind": "city" if str(r.get("feature_code") or "").startswith(CITY_FEATURE_PREFIX) else "place",
        })
    return out


async def _photon(client: httpx.AsyncClient, q: str) -> list[dict]:
    try:
        _photon_limiter.acquire()
    except ProviderUnavailableError:
        logger.info("Photon place search skipped: local rate limit")
        return []
    params = {"q": q, "limit": MAX_RESULTS * 2, "lang": "en", "bbox": ",".join(str(v) for v in INDIA_BBOX)}
    resp = await client.get(PHOTON_URL, params=params, timeout=PHOTON_TIMEOUT)
    resp.raise_for_status()
    out = []
    for f in resp.json().get("features") or []:
        props, geometry = f.get("properties") or {}, f.get("geometry") or {}
        coords = geometry.get("coordinates") or []
        if props.get("countrycode") != "IN" or len(coords) != 2 or not props.get("name"):
            continue  # India only: never a foreign place
        if props.get("osm_key") in PHOTON_SKIP_KEYS:
            continue
        city = props.get("osm_key") == "place" and props.get("osm_value") in PHOTON_CITY_VALUES
        out.append({
            "name": props["name"],
            "state": props.get("state"),
            "district": props.get("county") or props.get("district") or props.get("city"),
            "lat": _round(coords[1]),
            "lon": _round(coords[0]),
            "elevation_m": None,
            "kind": "city" if city else "place",
        })
    return out


def _merge(*groups: list[dict]) -> list[dict]:
    """Keep order; drop near-duplicates (same name within ~30 km: the two providers often
    place a city's point a few km apart)."""
    out: list[dict] = []
    for group in groups:
        for p in group:
            if any(
                o["name"].lower() == p["name"].lower() and abs(o["lat"] - p["lat"]) < DUPLICATE_DEGREES and abs(o["lon"] - p["lon"]) < DUPLICATE_DEGREES
                for o in out
            ):
                continue
            out.append(p)
    return out[:MAX_RESULTS]


async def _fill_elevations(results: list[dict], elevation: ElevationSource | None) -> None:
    missing = [p for p in results if p["elevation_m"] is None]
    if not missing or elevation is None:
        return
    try:
        values = await asyncio.wait_for(
            elevation.get_elevations([(p["lat"], p["lon"]) for p in missing]), timeout=ELEVATION_TIMEOUT_SECONDS
        )
    except Exception as exc:  # noqa: BLE001 - elevation is optional
        logger.info("Place search: elevation lookup failed (%s)", type(exc).__name__)
        return
    for p, value in zip(missing, values, strict=False):
        p["elevation_m"] = round(value) if value is not None else None


async def search_places(q: str, elevation: ElevationSource | None = None) -> list[dict]:
    """Up to 10 places in India for the typed text. Provider failures give fewer results, never an error."""
    query = normalise_query(q)
    key = query.lower()
    cached = _cache.get(key)
    if cached is not None:
        return [dict(p) for p in cached]

    primary: list[dict] = []
    secondary: list[dict] = []
    failures = 0
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, headers={"User-Agent": USER_AGENT}) as client:
        try:
            primary = await _open_meteo(client, query)
        except (httpx.HTTPError, ValueError) as exc:
            failures += 1
            logger.warning("Open-Meteo place search failed: %s", type(exc).__name__)
        for retry in _retries(query):
            if primary:
                break
            try:
                primary = await _open_meteo(client, retry)
            except (httpx.HTTPError, ValueError):
                break
        if not primary and not _overrides(query):
            try:
                secondary = await _photon(client, query)
            except (httpx.HTTPError, ValueError) as exc:
                failures += 1
                logger.warning("Photon place search failed: %s", type(exc).__name__)

    results = _merge(_overrides(query), primary, secondary)
    await _fill_elevations(results, elevation)
    if failures == 0:  # never cache a result that is incomplete because a provider failed
        _cache.put(key, [dict(p) for p in results])
    return results
