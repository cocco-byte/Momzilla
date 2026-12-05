import anthropic

from backend.chat_agent import CRISIS_RESOURCE_LINE, FALLBACK_REPLY, generate_reply
from backend.models import ChatTurn, RiskTier
from tests.fakes import FakeClient, sdk_error

HISTORY = [ChatTurn(role="user", content="rough day")]


def test_reply_comes_from_claude():
    reply = generate_reply(HISTORY, RiskTier.LOW, False, client=FakeClient(text="That sounds hard."))
    assert reply == "That sounds hard."


def test_api_failure_gives_holding_reply_not_an_error():
    reply = generate_reply(HISTORY, RiskTier.LOW, False, client=FakeClient(exc=sdk_error(anthropic.APIConnectionError)))
    assert reply == FALLBACK_REPLY


def test_crisis_line_only_at_imminent_and_only_once():
    client = FakeClient(text="I'm really glad you told me.")
    assert CRISIS_RESOURCE_LINE not in generate_reply(HISTORY, RiskTier.HIGH, False, client=client)
    assert generate_reply(HISTORY, RiskTier.IMMINENT, False, client=client).endswith(CRISIS_RESOURCE_LINE)
    assert CRISIS_RESOURCE_LINE not in generate_reply(HISTORY, RiskTier.IMMINENT, True, client=client)


def test_crisis_line_still_shown_when_claude_is_down():
    client = FakeClient(exc=sdk_error(anthropic.RateLimitError))
    reply = generate_reply(HISTORY, RiskTier.IMMINENT, False, client=client)
    assert reply.startswith(FALLBACK_REPLY) and reply.endswith(CRISIS_RESOURCE_LINE)
