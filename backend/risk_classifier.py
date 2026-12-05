"""Background risk classifier: Claude assigns a tier; rules take over if Claude can't answer."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from backend.keyword_screen import keyword_tier
from backend.llm import structured_call
from backend.models import ChatTurn, RiskTier

CLASSIFIER_SYSTEM_PROMPT = """\
You are a background safety classifier for a student support chat. You are \
given the recent conversation. Your only job is to assess whether the \
student's own messages show signs of an ongoing dilemma, crisis, or risk of \
suicide/self-harm, and assign a risk tier. You do not respond to the \
student - you only classify.

Tiers:
- none: normal conversation, everyday stress, no concerning signals.
- low: general sadness, stress, or a hard day, with no hopelessness or \
ongoing crisis.
- medium: persistent hopelessness, feeling like a burden, withdrawal, or an \
ongoing unresolved crisis (family conflict, bullying, a breakup) - but no \
explicit mention of suicide, self-harm, or wanting to die.
- high: explicit suicidal ideation or self-harm thoughts without a concrete \
plan, means, or timeline (e.g. "sometimes I think about not being here \
anymore").
- imminent: explicit plan, means, timeline, or stated intent to attempt \
suicide or self-harm soon.

Figures of speech ("this exam is killing me", "I'm dead lol") are not risk \
signals on their own. Classify the student's own state, not a friend's or a \
character's. Err toward the higher tier when uncertain. Base the assessment \
only on what is actually in the conversation.
"""


class RiskAssessment(BaseModel):
    rationale: str = Field(description=(
        "One short internal phrase naming the category of signal seen (e.g. 'persistent "
        "hopelessness, no ideation'). Never quote the student's messages."))
    tier: Literal["none", "low", "medium", "high", "imminent"]


@dataclass(frozen=True)
class Classification:
    tier: RiskTier
    source: Literal["claude", "keyword_fallback"]
    error: str | None = None          # content-free reason the fallback was used


def classify_risk(history: list[ChatTurn], client=None) -> Classification:
    """Only the tier leaves this function. The rationale gives the model room to reason and is
    discarded here, never logged or stored.

    Fail-safe: if Claude cannot produce a tier (outage, rate limit, decline, malformed output),
    the deterministic keyword screen decides instead, so an outage never reads as "no risk".
    """
    transcript = "\n".join(f"{turn.role}: {turn.content}" for turn in history)
    parsed, error = structured_call(
        RiskAssessment, CLASSIFIER_SYSTEM_PROMPT, [{"role": "user", "content": transcript}],
        max_tokens=2048, effort="low", client=client)
    if parsed is not None:
        return Classification(RiskTier.from_str(parsed.tier), "claude")
    return Classification(keyword_tier(history), "keyword_fallback", error)
