"""Deterministic checks on a chat answer draft, run BEFORE the LLM reviewer.

Each problem is a short, fixable instruction for the writer (one revision, then the safe
template reply). They catch wrong advice the LLM reviewer has let through:

1. condition-specific advice must match the conditions of the members the answer is about
   (inhaler / asthma / COPD tips only with asthma or COPD; heart tips only with heart disease);
2. every quoted number (AQI, PM, temperature, UV, altitude) must be in the tool results for
   the SAME location: trip questions use trip-stop data, never home readings;
3. packing / carry items must come from the trip plan's packing checklist or the passages.
"""

import re
from collections.abc import Iterable
from typing import Any

from app.ai.tools import ToolContext

RESPIRATORY = ("asthma", "copd")
HEART = ("heart_disease",)

_INHALER = re.compile(r"\b(inhalers?|reliever|bronchodilators?|puffers?|spacer)\b", re.IGNORECASE)
_RESPIRATORY_TIP = re.compile(r"\b(asthma\w*|copd|wheez\w*|bronch\w*)\b", re.IGNORECASE)
_HEART_TIP = re.compile(r"\b(heart|cardiac|cardio\w*|angina|chest pain|blood pressure)\b", re.IGNORECASE)

_NUM = r"(-?\d+(?:\.\d+)?)"
NUMBER_PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    ("temperature", re.compile(_NUM + r"\s*(?:°\s*C|℃|degrees?(?:\s*(?:C|Celsius))?\b)", re.IGNORECASE)),
    ("PM", re.compile(_NUM + r"\s*(?:µg|μg|ug|micrograms?)\b", re.IGNORECASE)),
    ("PM", re.compile(r"\bPM\s?(?:2\.5|10)\b[^0-9\n]{0,20}?" + _NUM, re.IGNORECASE)),
    ("AQI", re.compile(r"\bAQI\b[^0-9\n]{0,20}?" + _NUM, re.IGNORECASE)),
    ("UV", re.compile(r"\bUV(?:\s*index)?\b[^0-9\n]{0,15}?" + _NUM, re.IGNORECASE)),
    ("altitude", re.compile(r"(\d{1,2},\d{3}|\d{3,4})\s*(?:m|metres?|meters?)\b(?!\s*/)", re.IGNORECASE)),
)

_PACKING_QUESTION = re.compile(r"\b(carry|pack|packing|bring|take along|what to take|kit)\b", re.IGNORECASE)
# Items an answer may name -> words that must appear in the checklist or passages to allow it.
PACKING_ITEMS: dict[str, tuple[str, ...]] = {
    "jacket": ("jacket", "warm layer"), "gloves": ("glove",), "hat or cap": ("hat", "cap"),
    "layers": ("layer",), "mask": ("mask", "n95"), "water bottle": ("water",), "snacks": ("snack",),
    "backpack": ("backpack",), "stove": ("stove",), "sunscreen": ("sunscreen",), "sunglasses": ("sunglass",),
    "torch": ("torch", "flashlight"), "first-aid kit": ("first-aid", "first aid"), "oximeter": ("oximeter",),
    "ORS": ("ors", "oral rehydration"), "repellent": ("repellent",), "umbrella": ("umbrella",),
    "raincoat": ("raincoat",), "thermos": ("thermos", "flask"), "boots": ("boot",), "lip balm": ("lip balm",),
    "oxygen": ("oxygen",), "medicines": ("medicine", "prescription"), "inhaler": ("inhaler",),
    "blanket": ("blanket",), "power bank": ("power bank",), "cotton clothes": ("cotton",),
    "long sleeves": ("long-sleeve", "long sleeve"),
}
_ITEM_PATTERNS = {item: re.compile(r"\b(" + "|".join(re.escape(w) for w in words) + r")", re.IGNORECASE)
                  for item, words in PACKING_ITEMS.items()}


# ---- 1. conditions ----


def referenced_labels(ctx: ToolContext, question: str, answer: str) -> list[str]:
    """Members the answer is about: labels named in the question or answer, else everyone."""
    named = [lbl for lbl in ctx.members
             if re.search(rf"(?<!\w){re.escape(lbl)}(?!\w)", question + " " + answer, re.IGNORECASE)]
    return named or list(ctx.members)


def condition_problems(ctx: ToolContext, question: str, answer: str) -> list[str]:
    labels = referenced_labels(ctx, question, answer)
    conditions = {c for lbl in labels for c in ctx.members[lbl].conditions}
    who = ", ".join(labels)
    out = []
    respiratory = any(c in conditions for c in RESPIRATORY)
    if (m := _INHALER.search(answer)) and not respiratory:
        out.append(f"'{m.group(0)}' is only for people with asthma or COPD, and {who} has neither: remove it")
    elif (m := _RESPIRATORY_TIP.search(answer)) and not respiratory:
        out.append(f"no asthma/COPD tips ('{m.group(0)}'): {who} has neither condition")
    if (m := _HEART_TIP.search(answer)) and not any(c in conditions for c in HEART):
        out.append(f"no heart-disease tips ('{m.group(0)}'): {who} has no heart condition")
    return out


# ---- 2. numbers ----


def _numbers(data: Any) -> Iterable[float]:
    if isinstance(data, bool):
        return
    if isinstance(data, (int, float)):
        yield float(data)
    elif isinstance(data, dict):
        for v in data.values():
            yield from _numbers(v)
    elif isinstance(data, (list, tuple, set)):
        for v in data:
            yield from _numbers(v)


def trip_numbers(ctx: ToolContext) -> set[float]:
    out: set[float] = set()
    if ctx.plan is not None:
        for s in ctx.plan.stops:
            out.update(_numbers([s.elevation_m, s.altitude_gain_m, s.air_quality.max_aqi, s.weather.min_c,
                                 s.weather.max_c, s.weather.max_uv]))
        out.update(_numbers(ctx.plan.altitude.model_dump(mode="json")))
    for key, found in ctx.measurements.items():
        if key.startswith("stop:"):
            out.update(_numbers(found.get("values")))
    for key, points in ctx.forecasts.items():
        if key.startswith("stop:"):
            out.update(_numbers(points))
    return out


def home_numbers(ctx: ToolContext, baseline: dict) -> set[float]:
    out = set(_numbers(baseline))
    if "home" in ctx.measurements:
        out.update(_numbers(ctx.measurements["home"].get("values")))
    out.update(_numbers(ctx.forecasts.get("home", [])))
    for r in ctx.risk.values():
        out.update(_numbers(r.get("factor_values")))
    return out


def quoted_numbers(answer: str) -> list[tuple[str, str]]:
    found, seen = [], set()
    for kind, pattern in NUMBER_PATTERNS:
        for m in pattern.finditer(answer):
            key = (kind, m.start(1))
            if key not in seen:
                seen.add(key)
                found.append((kind, m.group(1)))
    return found


def _matches(text: str, allowed: set[float]) -> bool:
    value = float(text.replace(",", ""))
    decimals = len(text.split(".")[1]) if "." in text else 0
    return any(round(v, decimals) == value or abs(v - value) < 1e-6 for v in allowed)


def number_problems(answer: str, allowed: set[float], place: str) -> list[str]:
    bad = [(kind, text) for kind, text in quoted_numbers(answer) if not _matches(text, allowed)]
    return [f"the {kind} value {text} is not in the tool results for {place}: quote only numbers from "
            f"'measurements' for {place}, or none" for kind, text in bad[:3]]


# ---- 3. packing ----


def is_packing_question(question: str) -> bool:
    return bool(_PACKING_QUESTION.search(question))


def packing_problems(answer: str, checklist: list[str], passages: list[str]) -> list[str]:
    corpus = " ".join(checklist + passages).lower()
    bad = [item for item, pattern in _ITEM_PATTERNS.items()
           if pattern.search(answer) and not any(w in corpus for w in PACKING_ITEMS[item])]
    if not bad:
        return []
    return [f"carry items must come from 'packing_checklist' or the passages; remove: {', '.join(bad)}"]


# ---- all ----


def draft_problems(ctx: ToolContext, *, question: str, answer: str, trip: bool, baseline: dict) -> list[str]:
    out = condition_problems(ctx, question, answer)
    if trip:
        out += number_problems(answer, trip_numbers(ctx), "the trip stops")
    else:
        out += number_problems(answer, home_numbers(ctx, baseline), "home")
    if trip or is_packing_question(question):
        checklist = list(ctx.plan.packing_checklist) if ctx.plan is not None else []
        out += packing_problems(answer, checklist, [r.text for r in ctx.passages.values()])
    return out
