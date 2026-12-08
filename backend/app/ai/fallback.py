"""Deterministic template advice (no LLM), in the same shape as the AI advice.

Used when AI_ENABLED=false, a usage limit is reached, or every provider failed.
Everything comes from the risk engine's result and the texts in fallback_config.py.
"""

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from app.ai import fallback_config as cfg
from app.ai.context import APPROVED_CONDITIONS, PseudonymMap, age_group, build_pseudonyms
from app.ai.schemas import (
    MAX_ACTIONS, MAX_DONTS, MAX_DOS, MIN_ACTIONS, FamilyAdvice, MemberAdviceCard, SourceRef, TripAdvice,
)
from app.services.risk.conditions_config import CONDITIONS
from app.services.risk import RiskAssessment
from app.services.risk.risk_config import LEVEL_ORDER

MAX_FACTORS_WITH_ACTIONS = 2
# Age groups whose age modifier is raised in the risk engine (risk_config.AGE_MODIFIERS: <12, 65+).
VULNERABLE_AGE_GROUPS = ("young child", "child", "older adult")


def _at_least(level: str | None, minimum: str) -> bool:
    return level is not None and LEVEL_ORDER.index(level) >= LEVEL_ORDER.index(minimum)


def _add(actions: list[str], sources: list[str], text: str, source: str | None) -> None:
    if text not in actions:
        actions.append(text)
    if source and source not in sources:
        sources.append(source)


def member_actions(
    level: str | None, top_factors: Sequence[str], conditions: Sequence[str], age: int | None
) -> tuple[list[str], list[str]]:
    """(2-5 actions, source ids) for one member."""
    if level is None:
        return list(cfg.GENERAL_ACTIONS), []
    tiers = cfg.LEVEL_TIERS[level]
    factors = list(top_factors)[:MAX_FACTORS_WITH_ACTIONS]
    # Priority: the main text per factor, then personal texts (condition, age), then the
    # remaining factor texts; the "feel unwell" line is kept last at High and above.
    primary: list[tuple[str, str | None]] = []
    secondary: list[tuple[str, str | None]] = []
    for factor in factors:
        texts = [item for tier in tiers for item in cfg.FACTOR_ACTIONS.get(factor, {}).get(tier, ())]
        primary += texts[:1]
        secondary += texts[1:]
    personal: list[tuple[str, str | None]] = [
        (text, source)
        for code, condition_factors, min_level, text, source in cfg.CONDITION_ACTIONS
        if code in conditions and _at_least(level, min_level) and any(f in factors for f in condition_factors)
    ]
    if age is not None and "heat" in factors and _at_least(level, "Moderate") and age_group(age) in VULNERABLE_AGE_GROUPS:
        personal.append(cfg.VULNERABLE_AGE_HEAT_TEXT)
    closing = cfg.GENERAL_ACTIONS[1] if _at_least(level, "High") else None
    room = MAX_ACTIONS - (1 if closing else 0)

    actions: list[str] = []
    sources: list[str] = []
    for text, source in primary + personal + secondary:
        if len(actions) >= room:
            break
        if text not in actions:
            _add(actions, sources, text, source)
    if closing:
        _add(actions, sources, closing, None)
    for text in cfg.LOW_ACTIONS if level == "Low" else cfg.GENERAL_ACTIONS:
        if len(actions) >= MIN_ACTIONS:
            break
        _add(actions, sources, text, None)
    return actions, sources


def member_dos_donts(
    level: str | None, top_factors: Sequence[str], actions: Sequence[str]
) -> tuple[list[str], list[str], list[str]]:
    """(2-4 dos, 1-3 donts, source ids). Dos are the member's first actions; donts come
    from the top factors (Moderate or above), always ending with the general line."""
    dos = list(actions)[:MAX_DOS]
    for text in cfg.GENERAL_ACTIONS:
        if len(dos) >= 2:
            break
        if text not in dos:
            dos.append(text)
    donts: list[str] = []
    sources: list[str] = []
    if _at_least(level, "Moderate"):
        for factor in list(top_factors)[:MAX_DONTS - 1]:
            item = cfg.FACTOR_DONTS.get(factor)
            if item and item[0] not in donts:
                donts.append(item[0])
                if item[1] and item[1] not in sources:
                    sources.append(item[1])
    donts.append(cfg.GENERAL_DONT)
    return dos, donts[:MAX_DONTS], sources


def condition_reason(code: str) -> str | None:
    """Template reason for an approved code (catalog-based for codes added in Phase 1)."""
    if code in cfg.CONDITION_REASONS:
        return cfg.CONDITION_REASONS[code]
    spec = CONDITIONS.get(code)
    if spec is None:
        return None
    factors = [cfg.FACTOR_LABELS.get(f, f) if f != "humidity" else "humidity" for f, s in spec.factors.items() if s != "low"]
    return f"{spec.label.lower()} can be affected by {_join(factors)}" if factors else None


def _factor_detail(factor: str, inputs: Mapping[str, Any]) -> str:
    label = cfg.FACTOR_LABELS.get(factor, factor)
    if factor == "air_quality" and inputs.get("aqi") is not None:
        category = f", {inputs['aqi_category']}" if inputs.get("aqi_category") else ""
        return f"{label} (AQI {round(inputs['aqi'])}{category})"
    if factor == "heat" and inputs.get("heat_metric_c") is not None:
        return f"{label} (feels like {round(inputs['heat_metric_c'])} °C)"
    if factor == "cold" and inputs.get("temperature_c") is not None:
        return f"{label} ({round(inputs['temperature_c'])} °C)"
    if factor == "uv" and inputs.get("uv_index") is not None:
        return f"{label} (UV index {round(inputs['uv_index'])})"
    if factor == "temperature_swing" and inputs.get("temperature_swing_c") is not None:
        return f"{label} ({round(inputs['temperature_swing_c'])} °C)"
    if factor == "altitude" and inputs.get("elevation_m") is not None:
        return f"{label} ({round(inputs['elevation_m'])} m)"
    return label


def _join(parts: Sequence[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def member_why(
    level: str | None, score: int | None, top_factors: Sequence[str], inputs: Mapping[str, Any],
    conditions: Sequence[str], age: int | None, missing: Sequence[str] = (),
) -> str:
    if level is None:
        return "No level could be calculated because the environmental data is unavailable right now."
    parts = [f"Level {level} (score {score})."]
    if top_factors:
        parts.append(f"Main factors: {_join([_factor_detail(f, inputs) for f in top_factors])}.")
    reasons = [r for r in (condition_reason(c) for c in conditions) if r]
    if age is not None and age_group(age) in VULNERABLE_AGE_GROUPS:
        reasons.append(f"age group ({age_group(age)}) increases sensitivity")
    if reasons:
        sentence = _join(reasons)
        parts.append(sentence[0].upper() + sentence[1:] + ".")
    if missing:
        parts.append(f"No data for: {_join([cfg.FACTOR_LABELS.get(m, m) for m in missing])} (not counted).")
    return " ".join(parts)


def _sources(ids: Sequence[str]) -> list[SourceRef]:
    return [cfg.SOURCES[i] for i in ids if i in cfg.SOURCES]


def _summary(levels: Sequence[str | None], top: Sequence[Sequence[str]]) -> str:
    known = [lvl for lvl in levels if lvl is not None]
    if not known:
        return "Environmental data is unavailable right now, so no risk levels can be shown."
    worst = max(known, key=LEVEL_ORDER.index)
    factor_counts: dict[str, int] = {}
    for factors in top:
        for f in factors[:1]:
            factor_counts[f] = factor_counts.get(f, 0) + 1
    main = max(factor_counts, key=factor_counts.get) if factor_counts else None
    high = sum(1 for lvl in known if _at_least(lvl, "High"))
    text = f"Highest level in the family today: {worst}"
    text += f", mainly from {cfg.FACTOR_LABELS.get(main, main)}." if main else "."
    if high:
        text += f" {high} of {len(levels)} members are at High or above."
    return text


def family_template_advice(
    members: Sequence[Any],
    assessments: Mapping[uuid.UUID, RiskAssessment],
    *,
    generated_at: datetime,
    pseudonyms: PseudonymMap | None = None,
    engine_version: str = "",
    notes: Sequence[str] = (cfg.TEMPLATE_NOTE,),
) -> FamilyAdvice:
    """Home Mode template advice. `members` need .id, .age, .conditions (ORM works)."""
    pmap = pseudonyms or build_pseudonyms(members)
    cards: list[MemberAdviceCard] = []
    for m in members:
        a = assessments.get(m.id)
        conditions = [c for c in (m.conditions or []) if c in APPROVED_CONDITIONS]
        level, score, top = (a.level, a.score, list(a.top_factors)) if a else (None, None, [])
        actions, source_ids = member_actions(level, top, conditions, m.age)
        dos, donts, dont_sources = member_dos_donts(level, top, actions)
        source_ids += [s for s in dont_sources if s not in source_ids]
        cards.append(MemberAdviceCard(
            member_id=m.id, relation=pmap.label(m.id) or "Member", level=level, score=score, top_factors=top,
            actions=actions, dos=dos, donts=donts,
            why=member_why(level, score, top, a.inputs if a else {}, conditions, m.age, [x.factor for x in a.missing_factors] if a else []),
            sources=_sources(source_ids),
        ))
    first = next(iter(assessments.values()), None)
    return FamilyAdvice(
        status="ready",
        source="template",
        summary=_summary([c.level for c in cards], [c.top_factors for c in cards]),
        members=cards,
        generated_at=generated_at,
        valid_until=generated_at + timedelta(hours=cfg.ADVICE_VALID_HOURS),
        disclaimer=cfg.DISCLAIMER,
        prompt_version=None,
        engine_version=engine_version or (first.engine_version if first else ""),
        template_version=cfg.TEMPLATE_VERSION,
        notes=list(notes),
    )


def trip_template_advice(
    plan: Any,
    members: Sequence[Any],
    *,
    generated_at: datetime,
    pseudonyms: PseudonymMap | None = None,
    notes: Sequence[str] = (cfg.TEMPLATE_NOTE,),
) -> TripAdvice:
    """Travel Mode template advice built on a TripPlan (app.schemas.trip_plan)."""
    pmap = pseudonyms or build_pseudonyms(members)
    by_id = {m.id: m for m in members}
    places = {s.position: s.place for s in plan.stops}
    cards: list[MemberAdviceCard] = []
    for t in plan.travellers:
        m = by_id.get(t.member_id)
        conditions = [c for c in ((m.conditions or []) if m else []) if c in APPROVED_CONDITIONS]
        age = m.age if m else None
        actions, source_ids = member_actions(t.level, list(t.top_factors), conditions, age)
        if plan.altitude.risk_category in ("moderate", "high"):
            for text, source in cfg.FACTOR_ACTIONS["altitude"]["high"]:
                _add(actions, source_ids, text, source)
        packing = [c.item for c in plan.checklist_details if not c.member_ids or t.member_id in c.member_ids]
        for item in packing:
            if len(actions) >= 5:
                break
            _add(actions, source_ids, f"Pack: {item}.", None)
        actions = actions[:5]
        if t.level is None:
            why = "No level could be calculated for this trip yet (data unavailable)."
        else:
            where = f" at {places[t.worst_stop_position]}" if t.worst_stop_position in places else ""
            factors = _join([cfg.FACTOR_LABELS.get(f, f) for f in t.top_factors]) if t.top_factors else None
            why = f"Highest level on this trip: {t.level} (score {t.score}){where}" + (f", mainly from {factors}." if factors else ".")
            reasons = [r for r in (condition_reason(c) for c in conditions) if r]
            if reasons:
                sentence = _join(reasons)
                why += " " + sentence[0].upper() + sentence[1:] + "."
        dos, donts, dont_sources = member_dos_donts(t.level, list(t.top_factors), actions)
        source_ids += [s for s in dont_sources if s not in source_ids]
        cards.append(MemberAdviceCard(
            member_id=t.member_id, relation=pmap.label(t.member_id) or "Traveller", level=t.level, score=t.score,
            top_factors=list(t.top_factors), actions=actions, dos=dos, donts=donts, why=why,
            sources=_sources(source_ids),
        ))
    summary = _summary([c.level for c in cards], [c.top_factors for c in cards]).replace("in the family today", "on this trip")
    if plan.altitude.risk_category in ("moderate", "high"):
        summary += f" Altitude risk for the trip: {plan.altitude.risk_category}."
    return TripAdvice(
        trip_id=plan.trip_id,
        status="ready",
        source="template",
        summary=summary,
        members=cards,
        generated_at=generated_at,
        valid_until=generated_at + timedelta(hours=cfg.ADVICE_VALID_HOURS),
        disclaimer=cfg.DISCLAIMER,
        prompt_version=None,
        engine_version=plan.engine_version,
        plan_version=plan.plan_version,
        template_version=cfg.TEMPLATE_VERSION,
        notes=list(notes),
    )
