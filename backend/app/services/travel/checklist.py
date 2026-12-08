"""Packing checklist rules (plan_config.py). Pure function, deterministic order.

No medicine names beyond "inhaler", no doses.
"""

import uuid
from dataclasses import dataclass, field

from app.services.travel import plan_config as cfg
from app.services.travel.models import StopConditions, TravellerInput


@dataclass
class ChecklistItem:
    item: str
    category: str  # base | altitude | condition | heat | cold | uv | mosquito | air | trek | beach
    reasons: list[str] = field(default_factory=list)
    member_ids: list[uuid.UUID] = field(default_factory=list)  # empty = for everyone


class _Builder:
    def __init__(self) -> None:
        self.items: dict[str, ChecklistItem] = {}
        self.everyone: set[str] = set()

    def add(self, texts: tuple[str, ...], category: str, reason: str, members: list[uuid.UUID] | None = None) -> None:
        for text in texts:
            item = self.items.get(text)
            if item is None:
                item = self.items[text] = ChecklistItem(text, category)
            if reason not in item.reasons:
                item.reasons.append(reason)
            if members is None:
                self.everyone.add(text)
                item.member_ids = []  # needed by everyone
            elif text not in self.everyone:
                item.member_ids.extend(m for m in members if m not in item.member_ids)


def build_checklist(
    trip_type: str, travellers: list[TravellerInput], stops: list[StopConditions], high_altitude: bool,
    months: frozenset[int] | set[int] = frozenset(),
) -> list[ChecklistItem]:
    b = _Builder()
    b.add(cfg.BASE_ITEMS, "base", "every trip")

    if high_altitude:
        b.add(cfg.ALTITUDE_ITEMS, "altitude", "a stop above 2,500 m")

    with_conditions = [t.member_id for t in travellers if any(c != "none" for c in t.profile.conditions)]
    inhaler = [t.member_id for t in travellers if set(t.profile.conditions) & set(cfg.INHALER_CONDITIONS)]
    if inhaler:
        b.add((cfg.ITEM_INHALER,), "condition", "asthma or COPD", inhaler)
    if with_conditions:
        b.add((cfg.ITEM_MEDICINES,), "condition", "a traveller with a health condition", with_conditions)

    if any(s.max_c is not None and s.max_c >= cfg.HOT_DAY_MAX_C for s in stops):
        b.add(cfg.HEAT_ITEMS, "heat", f"days of {cfg.HOT_DAY_MAX_C:g} °C or more")
    if any(s.sleeps_here and s.min_c is not None and s.min_c <= cfg.COLD_ITEMS_MIN_C for s in stops):
        b.add(cfg.COLD_ITEMS, "cold", f"nights of {cfg.COLD_ITEMS_MIN_C:g} °C or less")
    if any(s.max_uv is not None and s.max_uv >= cfg.HIGH_UV_INDEX for s in stops):
        b.add(cfg.UV_ITEMS, "uv", "very high UV index forecast")
    if any(s.mosquito_region is not None for s in stops):
        b.add(cfg.MOSQUITO_ITEMS, "mosquito", "mosquito season (dengue, malaria)")
    if any(s.max_aqi is not None and s.max_aqi >= cfg.POOR_AIR_AQI for s in stops):
        b.add(cfg.AIR_ITEMS, "air", "air quality forecast Poor or worse")
    if trip_type == "trek":
        b.add(cfg.TREK_ITEMS, "trek", "trek")
    if any(s.elevation_m is not None and s.elevation_m >= cfg.OXYGEN_FROM_ELEVATION_M for s in stops):
        b.add(cfg.OXYGEN_ITEMS, "altitude", f"a stop above {cfg.OXYGEN_FROM_ELEVATION_M:,.0f} m")
    if (trip_type == "trek" or high_altitude) and set(months) & cfg.MONSOON_MONTHS:
        b.add(cfg.RAIN_ITEMS, "trek", "monsoon months (June to September)")
    if trip_type == "beach":
        b.add(cfg.BEACH_ITEMS, "beach", "beach trip")
    return list(b.items.values())
