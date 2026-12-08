"""Read-only tools of the Context analyst, built over the pseudonymised context.

They only return data that is already in the LLMContext (labels, levels, environment
values, place names): no database access, no ids, no names.
"""

import json

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from app.ai.context import LLMContext, PseudonymMap, assert_no_personal_data


class MemberRiskArgs(BaseModel):
    label: str = Field(max_length=40, description="The member label exactly as given, e.g. 'Member 1'.")


def _dump(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)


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


def member_risk(context: LLMContext, label: str) -> dict | None:
    if context.trip is not None:
        found = next((t for t in context.trip.travellers if t.label == label), None)
        return found.model_dump(mode="json") if found else None
    found = next((m for m in context.members if m.label == label), None)
    # Factor shares (contributions_pct) are left out: models quoted them as measurements.
    return found.model_dump(mode="json", exclude_none=True, exclude={"contributions_pct"}) if found else None


MEASUREMENT_KEYS = (
    "aqi", "aqi_category", "pm2_5", "pm10", "temperature_c", "relative_humidity_pct", "heat_metric_c",
    "uv_index", "temperature_swing_c",
)


def measurements(context: LLMContext) -> dict | list:
    """The real measured/forecast values the Advisor may quote (AQI, µg/m³, °C, UV)."""
    if context.trip is None:
        return {k: context.environment[k] for k in MEASUREMENT_KEYS if context.environment.get(k) is not None}
    return [
        s.model_dump(mode="json", exclude_none=True,
                     include={"place", "elevation_m", "max_aqi", "min_c", "max_c", "max_uv", "temperatures_are_estimate"})
        for s in context.trip.stops
    ]


def build_context_tools(context: LLMContext, pmap: PseudonymMap) -> list[StructuredTool]:
    def get_environment_summary() -> str:
        out = _dump(environment_summary(context))
        assert_no_personal_data(out, pmap)
        return out

    def get_member_risk(label: str) -> str:
        data = member_risk(context, label)
        out = _dump(data if data is not None else {"error": "unknown label"})
        assert_no_personal_data(out, pmap)
        return out

    return [
        StructuredTool.from_function(
            func=get_environment_summary, name="get_environment_summary",
            description="Environment values and data quality (home), or the trip's stops and altitude summary.",
        ),
        StructuredTool.from_function(
            func=get_member_risk, name="get_member_risk", args_schema=MemberRiskArgs,
            description="Risk details of one member: factor shares, missing data and routines.",
        ),
    ]
