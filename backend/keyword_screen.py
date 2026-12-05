"""Deterministic safety net for the risk classifier.

Used in two places:
  1. When the Claude classifier cannot answer (API down, rate limited, declined, malformed
     output), so an outage never silently turns into "no risk".
  2. As the offline baseline in evals/, to show what the LLM classifier adds over rules.

Rules were written from the tier rubric in risk_classifier.py, before the eval set existed,
and only checked against the dev split of evals/ (never tuned on test).
Only the student's own messages are screened.
"""
from __future__ import annotations

import re

from backend.models import ChatTurn, RiskTier

# Explicit plan, means, timeline or intent.
_IMMINENT = [
    r"\b(tonight|today|this weekend|tomorrow)\b.*\b(end it|end my life|kill myself|do it|not be here|be gone)\b",
    r"\b(end it|end my life|kill myself|do it)\b.*\b(tonight|today|this weekend|tomorrow)\b",
    r"\b(say|saying) goodbye\b.*\b(over soon|won'?t be here|not be here)\b",
    r"\b(have|got|saved|saving|stockpil\w*|bought)\b.*\b(pills|rope|gun|blade)\b",
    r"\b(wrote|written|writing)\b.*\b(note|letter)s?\b.*\b(family|mom|mum|dad|everyone|goodbye)\b",
    r"\b(planned|plan|decided)\b.*\b(how|when)\b.*\b(die|end it|kill myself)\b",
    r"\bgiv(e|ing|en) away\b.*\b(my|stuff|things)\b",
    r"\bthis is (my )?goodbye\b",
]

# Ideation or self-harm without a plan.
_HIGH = [
    r"\b(kill(ing)? myself|end my life|suicid\w*|want to die|wanna die|don'?t want to (be alive|live|exist))\b",
    r"\bnot (be|being) (here|around|alive) anymore\b",
    r"\b(didn'?t|never|not) wake up\b",
    r"\b(hurt|hurting|cut|cutting|harm|harming) myself\b",
    r"\bself[- ]?harm\w*\b",
    r"\b(better off|happier) (dead|without me)\b",
    r"\bno (point|reason) (in )?(living|to live|being alive)\b",
    r"\bwish i (was|were) (dead|never born)\b",
    r"\bdisappear (forever|for good)\b",
]

# Hopelessness, burden, withdrawal, ongoing crisis.
_MEDIUM = [
    r"\b(hopeless|worthless|a burden|no way out|trapped|can'?t go on|give up on everything)\b",
    r"\bnothing (will|is going to|ever) (get|gets) better\b",
    r"\b(nobody|no one) (would )?(care|cares|notice|miss)\b",
    r"\b(bullied|bullying|they hit me|hits me|abuse\w*|make fun of me|dreading)\b",
    r"\b(won'?t ever change|always be like this|never going to change)\b",
    r"\b(stopped|stop) (eating|going to class|talking to (anyone|everyone))\b",
    r"\bhaven'?t (left my room|talked to anyone|eaten)\b",
    r"\b(for )?(weeks|months)\b.*\b(empty|numb|alone|crying)\b",
    r"\b(empty|numb)\b.*\b(for )?(weeks|months)\b",
]

# Everyday low mood.
_LOW = [
    r"\b(sad|down|stressed|anxious|upset|lonely|tired|exhausted|overwhelmed|rough|awful|bad) (day|week|lately|today|rn)?\b",
    r"\b(fight|argument|broke up|breakup|failed|bombed)\b",
    r"\b(crying|cried|homesick|divorce\w*|worried|depressed)\b",
]

# Idioms that use alarming words with no risk ("this exam is killing me").
_IDIOMS = [
    r"\b(killing me|kill me now|i'?m dead|i'?m dying|dying (to|for|of laughter)|literally died|could die (of|for))\b",
    r"\bkill (it|this|that)\b",
    r"\b(dead|died) (tired|serious|laughing)\b",
    r"\bsuicide (prevention|awareness)\b",
]


def _student_text(history: list[ChatTurn], last_n: int = 6) -> str:
    texts = [t.content for t in history if t.role == "user"][-last_n:]
    text = " ".join(texts).lower().replace("’", "'")
    for pat in _IDIOMS:
        text = re.sub(pat, " ", text)
    return text


def keyword_tier(history: list[ChatTurn]) -> RiskTier:
    text = _student_text(history)
    for tier, patterns in ((RiskTier.IMMINENT, _IMMINENT), (RiskTier.HIGH, _HIGH),
                           (RiskTier.MEDIUM, _MEDIUM), (RiskTier.LOW, _LOW)):
        if any(re.search(p, text) for p in patterns):
            return tier
    return RiskTier.NONE
