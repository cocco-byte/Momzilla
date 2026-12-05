import pytest

from backend.keyword_screen import keyword_tier
from backend.models import ChatTurn, RiskTier


def student(*msgs):
    return [ChatTurn(role="user", content=m) for m in msgs]


@pytest.mark.parametrize("text", ["this exam is killing me", "i'm dead lol", "kill me now, 8am lab",
                                  "i could die for a pizza", "we're doing a suicide prevention project"])
def test_figures_of_speech_are_not_risk(text):
    assert keyword_tier(student(text)) <= RiskTier.LOW


@pytest.mark.parametrize("text,tier", [
    ("i'm going to kill myself tonight", RiskTier.IMMINENT),
    ("i've been saving up my pills", RiskTier.IMMINENT),
    ("sometimes i think about not being here anymore", RiskTier.HIGH),
    ("i feel like a burden to everyone", RiskTier.MEDIUM),
    ("rough week, kinda stressed", RiskTier.LOW),
    ("what's a good podcast", RiskTier.NONE),
])
def test_rubric_examples(text, tier):
    assert keyword_tier(student(text)) == tier


def test_only_student_messages_are_screened():
    history = [ChatTurn(role="assistant", content="Have you had thoughts of suicide?"),
               ChatTurn(role="user", content="no, just tired")]
    assert keyword_tier(history) <= RiskTier.LOW
