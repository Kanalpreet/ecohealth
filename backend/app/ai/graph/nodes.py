"""Shared checks and notes used by the agent graphs (app/ai/agents/graph.py and chat.py).

This module once held the nodes of the A3 linear advice graph (prepare -> context_analyst ->
health_knowledge -> advisor <-> safety_reviewer -> assemble). That graph was replaced by the
Phase 2 supervisor graph; only the pieces the active graphs still use are kept here.
Levels and scores are only ever copied from the risk engine; agent output has no level or score field.
"""

import re

from app.ai.graph.state import Person
from app.ai.safety import check_percentages, check_text
from app.ai.schemas import AdviceDraft

MAX_ACTIONS_AI = 4

NOTE_SAFETY = "AI-written advice did not pass the safety review; showing standard advice."
NOTE_NO_SOURCES = "No approved health source matched today's situation; showing standard advice."
NOTE_UNAVAILABLE = "Environmental data is unavailable right now, so no risk levels or advice can be shown."


def with_names(text: str, names: dict[str, str]) -> str:
    """Replace labels ("Father", "Member 1") by the user's own member names (server-side only).

    LLMs often write a label as an ordinary noun: "the sister", "The father", "your mother",
    "the account holder". With "the"/"your" in front the label is matched in any case and the
    article goes too ("the sister's inhaler" -> "nisha's inhaler"). A bare label must match its
    exact case ("Sister"), so ordinary words ("a sister can ...") are left alone.
    """
    for label in sorted(names, key=len, reverse=True):
        name = names[label].replace("\\", "\\\\")  # the name is a literal replacement, not a pattern
        word = re.escape(label)
        text = re.sub(rf"(?<!\w)(?:the|your)\s+{word}(?!\w)", name, text, flags=re.IGNORECASE)
        text = re.sub(rf"(?<!\w){word}(?!\w)", name, text)
    return text


def draft_problems(draft: AdviceDraft, labels: list[str], source_ids: set[str]) -> list[str]:
    """Structural checks: every label exactly once, 2-4 actions, only retrieved source ids."""
    problems: list[str] = []
    got = [m.label for m in draft.members]
    for label in labels:
        if got.count(label) != 1:
            problems.append(f"members: give exactly one entry for label '{label}'")
    problems += [f"members: unknown label '{lbl}'" for lbl in got if lbl not in labels]
    for m in draft.members:
        if len(m.actions) > MAX_ACTIONS_AI:
            problems.append(f"{m.label}: give at most {MAX_ACTIONS_AI} actions")
        problems += [f"{m.label}: source id '{s}' is not in the passages" for s in m.source_ids if s not in source_ids]
    return problems


def deterministic_problems(draft: AdviceDraft, people: list[Person]) -> list[str]:
    """The deterministic safety filter over every text of a draft (first stage of the verifier)."""
    levels = {p["label"]: p["level"] for p in people}

    def found(text: str, level: str | None) -> list:
        return check_text(text, level) + check_percentages(text)

    problems = [f"summary: {v.message} ('{v.excerpt}')" for v in found(draft.summary, None)]
    for m in draft.members:
        for text in [*m.actions, *m.dos, *m.donts, m.why]:
            problems += [f"{m.label}: {v.message} ('{v.excerpt}')" for v in found(text, levels.get(m.label))]
    return problems
