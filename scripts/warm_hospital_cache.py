"""Warm the 30-day hospital cache (env_cache, provider "hospitals") before a live demo.

Run from the repository root (uses the backend virtual environment):

    backend\\.venv\\Scripts\\python.exe scripts\\warm_hospital_cache.py
    backend\\.venv\\Scripts\\python.exe scripts\\warm_hospital_cache.py --only Goa Leh   # some places

For each place it asks the same cached lookup the app uses (CachedEnvironmentService
.get_hospitals): a place already in the cache is answered from it (no network); otherwise
the OpenStreetMap Overpass servers are asked (main server, then the public mirrors) and a
result is stored for 30 days. Results are cached per 0.05-degree grid cell (about 5 km), so
a demo home or trip stop must be close to these coordinates to benefit.

Fair use: one place at a time with a pause in between. Safe to run again: cached places
are skipped quickly, failed ones are tried again. Prints no secrets.
"""

import argparse
import asyncio
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.core.database import get_engine  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.services.environment import CachedEnvironmentService  # noqa: E402
from app.services.travel.hospitals import nearest  # noqa: E402

# (name, latitude, longitude): city centres, 2 decimals.
PLACES: list[tuple[str, float, float]] = [
    ("Delhi", 28.61, 77.21),
    ("Mumbai", 19.08, 72.88),
    ("Bengaluru", 12.97, 77.59),
    ("Chennai", 13.08, 80.27),
    ("Kolkata", 22.57, 88.36),
    ("Hyderabad", 17.39, 78.49),
    ("Pune", 18.52, 73.86),
    ("Ahmedabad", 23.02, 72.57),
    ("Jaipur", 26.91, 75.79),
    ("Lucknow", 26.85, 80.95),
    ("Chandigarh", 30.73, 76.78),
    ("Amritsar", 31.63, 74.87),
    ("Shimla", 31.10, 77.17),
    ("Manali", 32.24, 77.19),
    ("Dehradun", 30.32, 78.03),
    ("Varanasi", 25.32, 82.97),
    ("Bhopal", 23.26, 77.41),
    ("Kochi", 9.93, 76.27),
    ("Guwahati", 26.14, 91.74),
    ("Srinagar", 34.08, 74.80),
    ("Thiruvananthapuram", 8.52, 76.94),
    # demo places
    ("Kapurthala", 31.38, 75.38),
    ("Leh", 34.15, 77.58),
    ("Goa (Candolim)", 15.52, 73.76),
    ("Goa (Panaji)", 15.49, 73.83),
]
PAUSE_SECONDS = 3.0  # between live lookups (Overpass fair use)


async def warm(places: list[tuple[str, float, float]], pause: float) -> int:
    results: list[tuple[str, str, str]] = []
    async with CachedEnvironmentService.create() as service:
        for i, (name, lat, lon) in enumerate(places, 1):
            started = time.perf_counter()
            cached = await service.get_hospitals(lat, lon)
            took = time.perf_counter() - started
            source = cached.source.source if cached.source is not None else None
            if cached.value is not None:
                found = nearest(cached.value, lat, lon)
                status = "already cached" if source == "cache" else f"cached now ({source})"
                detail = (f"{len(cached.value.hospitals)} stored, nearest {found[0].distance_km} km"
                          if found else "lookup worked, but no hospital recorded within 60 km")
            else:
                status = "FAILED"
                detail = cached.failure.reason if cached.failure is not None else "no result"
            results.append((name, status, detail))
            print(f"[{i:2d}/{len(places)}] {name:20s} {status:22s} {took:5.1f}s  {detail}", flush=True)
            if source != "cache" and i < len(places):
                await asyncio.sleep(pause)  # only after a network lookup

    ok = [r for r in results if r[1] != "FAILED"]
    failed = [r for r in results if r[1] == "FAILED"]
    print(f"\nCached: {len(ok)}/{len(results)}")
    if failed:
        print("Failed (run the script again later): " + ", ".join(r[0] for r in failed))
    return 0 if not failed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Warm the hospital cache for demo places.")
    parser.add_argument("--only", nargs="+", metavar="NAME", help="only places whose name contains one of these words")
    parser.add_argument("--pause", type=float, default=PAUSE_SECONDS, help="seconds between live lookups")
    args = parser.parse_args()
    places = PLACES
    if args.only:
        words = [w.lower() for w in args.only]
        places = [p for p in PLACES if any(w in p[0].lower() for w in words)]
        if not places:
            print("No place matches --only.")
            return 2
    configure_logging()
    try:
        return asyncio.run(warm(places, args.pause))
    finally:
        get_engine().dispose()


if __name__ == "__main__":
    sys.exit(main())
