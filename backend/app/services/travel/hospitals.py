"""Nearest hospitals per stop, from the cached OpenStreetMap result for the stop's grid cell.

Distances are measured from the stop's own (2-decimal) coordinates; the provider was
queried at the grid-cell centre (up to ~3.9 km away), see docs/travel.md.
"""

from dataclasses import dataclass

from app.services.environment.models import HospitalReport
from app.services.environment.overpass import SEARCH_RADII_KM, distance_km

MAX_PER_STOP = 3
HOSPITALS_UNAVAILABLE = "Hospital information is temporarily unavailable for {place}. Please try again later."
NO_HOSPITALS_FOUND = "No hospital is recorded in OpenStreetMap within 60 km of {place}."


@dataclass(frozen=True)
class NearbyHospital:
    name: str
    distance_km: float
    lat: float
    lon: float
    phone: str | None


def nearest(report: HospitalReport, lat: float, lon: float, limit: int = MAX_PER_STOP) -> list[NearbyHospital]:
    """Up to `limit` hospitals within 30 km of the stop, widening to 60 km if none."""
    scored = sorted(
        ((distance_km(lat, lon, h.latitude, h.longitude), h) for h in report.hospitals),
        key=lambda pair: (pair[0], pair[1].osm_id),
    )
    for radius in SEARCH_RADII_KM:
        within = [(d, h) for d, h in scored if d <= radius]
        if within:
            return [
                NearbyHospital(name=h.name, distance_km=round(d, 1), lat=round(h.latitude, 5),
                               lon=round(h.longitude, 5), phone=h.phone)
                for d, h in within[:limit]
            ]
    return []
