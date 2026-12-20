"""Deterministic alert wording: who is at which level, and why (no LLM).

Used by Home Mode alerts (app.services.proactive.rules) and the trip alert
(app.services.travel.alerts). The alert's own severity stays the worst level; this only
makes the text say which person is at that level and which people are lower, e.g.

    Very High risk for Nivaan (heart disease, heat) — High risk for Kanalpreet and Nisha

The people at the highest level get a short reason: their conditions (up to 2) and their
top risk factor. Everyone else is grouped by level, highest first.
"""

from dataclasses import dataclass, field

from app.services.risk import factors as fx

FACTOR_WORDS = {"air_quality": "air quality", "heat": "heat", "cold": "cold", "uv": "UV",
                "temperature_swing": "temperature swing", "altitude": "altitude"}
CONDITION_WORDS = {"copd": "COPD"}  # everything else: "heart_disease" -> "heart disease"
MAX_CONDITIONS_SHOWN = 2
SEPARATOR = " — "


@dataclass(frozen=True)
class PersonRisk:
    name: str
    level: str
    conditions: list[str] = field(default_factory=list)
    top_factors: list[str] = field(default_factory=list)


def join_names(items: list[str]) -> str:
    """'A', 'A and B', 'A, B and C'."""
    if not items:
        return ""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def condition_word(code: str) -> str:
    return CONDITION_WORDS.get(code, code.replace("_", " "))


def reason(person: PersonRisk) -> str:
    """'heart disease, heat' (conditions first, then the top factor); '' when nothing is known."""
    parts = [condition_word(c) for c in person.conditions if c and c != "none"][:MAX_CONDITIONS_SHOWN]
    if person.top_factors:
        parts.append(FACTOR_WORDS.get(person.top_factors[0], person.top_factors[0].replace("_", " ")))
    return ", ".join(dict.fromkeys(parts))  # no repeats, order kept


def level_breakdown(people: list[PersonRisk]) -> str:
    """'Very High risk for Nivaan (heart disease, heat) — High risk for Kanalpreet and Nisha'.

    Groups people by level, highest first (input order kept inside a group). Only the
    highest group gets reasons. Empty input -> ''.
    """
    by_level: dict[str, list[PersonRisk]] = {}
    for p in people:
        by_level.setdefault(p.level, []).append(p)
    groups = sorted(by_level.items(), key=lambda kv: fx.level_index(kv[0]), reverse=True)
    parts = []
    for i, (level, group) in enumerate(groups):
        if i == 0:
            labels = [f"{p.name} ({r})" if (r := reason(p)) else p.name for p in group]
        else:
            labels = [p.name for p in group]
        parts.append(f"{level} risk for {join_names(labels)}")
    return SEPARATOR.join(parts)


def highest_group(people: list[PersonRisk]) -> str:
    """Only the highest-level part, for when the full breakdown does not fit a title."""
    return level_breakdown(people).split(SEPARATOR)[0]
