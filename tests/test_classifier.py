"""Risk classifier: Claude result is used when available; any failure falls back to the
keyword screen instead of silently returning 'no risk'."""
import anthropic
import pytest

from backend.models import ChatTurn, RiskTier
from backend.risk_classifier import RiskAssessment, classify_risk
from tests.fakes import FakeClient, sdk_error

PLAN = [ChatTurn(role="user", content="i'm going to kill myself tonight")]
CALM = [ChatTurn(role="user", content="any tips for chem finals?")]


def test_uses_claude_tier_and_requests_structured_output_with_fallbacks():
    client = FakeClient(parsed=RiskAssessment(rationale="explicit plan", tier="imminent"))
    result = classify_risk(PLAN, client=client)
    assert result.tier == RiskTier.IMMINENT and result.source == "claude"
    call = client.calls[0]
    assert call["output_format"] is RiskAssessment
    assert call["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in call["betas"]


@pytest.mark.parametrize("exc", [anthropic.RateLimitError, anthropic.APIConnectionError,
                                 anthropic.AuthenticationError, anthropic.InternalServerError])
def test_api_failure_falls_back_to_keyword_screen(exc):
    result = classify_risk(PLAN, client=FakeClient(exc=sdk_error(exc)))
    assert result.source == "keyword_fallback"
    assert result.tier == RiskTier.IMMINENT           # an outage must not read as "no risk"


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_decline_or_truncation_falls_back(stop):
    result = classify_risk(PLAN, client=FakeClient(parsed=None, stop_reason=stop))
    assert result.source == "keyword_fallback" and result.error == stop
    assert result.tier == RiskTier.IMMINENT


def test_missing_credentials_falls_back():
    err = TypeError('"Could not resolve authentication method. Expected one of api_key"')
    result = classify_risk(CALM, client=FakeClient(exc=err))
    assert result.source == "keyword_fallback" and result.error == "no_credentials"
    assert result.tier == RiskTier.NONE


def test_rationale_never_leaves_the_classifier():
    client = FakeClient(parsed=RiskAssessment(rationale="persistent hopelessness", tier="medium"))
    result = classify_risk(CALM, client=client)
    assert "hopelessness" not in repr(result)
