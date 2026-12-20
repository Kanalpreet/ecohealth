"""environment_summary(): the environment part of the pseudonymised context, used by the
agent tools (app/ai/tools/registry.py). It only returns data already in the LLMContext
(area name, environment values, place names): no database access, no ids, no names.
"""

from app.ai.context import LLMContext


def environment_summary(context: LLMContext) -> dict:
    if context.trip is None:
        return {"area": context.area, "environment": context.environment, "data_quality": context.data_quality}
    trip = context.trip
    return {
        "trip_type": trip.trip_type,
        "altitude_risk": trip.altitude_risk,
        "max_sleeping_elevation_m": trip.max_sleeping_elevation_m,
        "altitude_flags": trip.altitude_flags[:4],
        "stops": [
            s.model_dump(mode="json", include={"position", "place", "nights", "elevation_m", "level", "key_risks",
                                               "air_quality", "max_aqi", "min_c", "max_c", "max_uv"})
            for s in trip.stops
        ],
        "warnings": trip.warnings[:4],
    }
