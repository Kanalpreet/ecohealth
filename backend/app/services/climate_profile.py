"""Member climate profile (GET /members/{id}/climate-profile) and the conditions list
(GET /conditions). Deterministic: everything comes from conditions_config.py.

Strength = the condition's strength for a factor, moved one step up (max "high") for
heat, cold and air quality when the member is a young child, child or older adult.
NEEDS MEDICAL REVIEW (see conditions_config.py).
"""

from typing import Any

from app.ai.context import age_group
from app.services.risk import conditions_config as cfg

DISCLAIMER = (
    "This profile shows which weather and air conditions can matter for the listed health "
    "conditions, based on general guidance that is pending review by a doctor. It is not a "
    "diagnosis or medical advice; ask a qualified healthcare professional about your own health."
)


def conditions_catalog() -> list[dict]:
    return [
        {"code": spec.code, "label": spec.label, "climate_factors": list(spec.factors)}
        for spec in cfg.CONDITIONS.values()
    ]


def _bump(strength: cfg.Strength) -> cfg.Strength:
    order = cfg.STRENGTH_ORDER
    return order[min(order.index(strength) + 1, len(order) - 1)]


def climate_profile(member: Any) -> dict:
    group = age_group(member.age)
    bump = group in cfg.AGE_BUMP_GROUPS
    conditions: list[dict] = []
    not_related: list[str] = []
    for code in member.conditions or []:
        spec = cfg.CONDITIONS.get(code)
        if spec is None:
            if code != "none":
                not_related.append(cfg.label_for(code))
            continue
        factors = []
        for factor in cfg.CLIMATE_FACTORS:  # fixed order
            strength = spec.factors.get(factor)
            if strength is None:
                continue
            if bump and factor in cfg.AGE_BUMP_FACTORS:
                strength = _bump(strength)
            factors.append({"factor": factor, "strength": strength, "note": cfg.FACTOR_NOTES[factor]})
        conditions.append({"code": code, "label": spec.label, "factors": factors})
    return {
        "member_id": member.id,
        "age_group": group,
        "conditions": conditions,
        "not_climate_related": not_related,
        "disclaimer": DISCLAIMER,
    }
