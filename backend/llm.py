"""One place that builds the Claude client and makes structured calls.

Every call:
  - uses structured output (a Pydantic model), so the result is validated, not parsed from prose;
  - opts in to server-side refusal fallback, so a false-positive decline is retried on another
    model inside the same request instead of failing;
  - never raises to the caller: it returns (parsed, error) and the caller decides the safe default.
"""
from __future__ import annotations

from functools import lru_cache

from backend.config import MODEL_ID

FALLBACK_BETA = "server-side-fallback-2026-07-01"


@lru_cache(maxsize=1)
def get_client():
    """Zero-arg client: picks up `ant auth login` or ANTHROPIC_API_KEY. Built lazily so importing
    the app (tests, scripts) never needs credentials."""
    import anthropic
    return anthropic.Anthropic()


def structured_call(output_format, system: str, messages: list[dict], *, max_tokens: int,
                    effort: str = "low", client=None):
    """Returns (parsed_output | None, error_reason | None). error_reason is content-free."""
    import anthropic
    try:
        client = client or get_client()
        resp = client.beta.messages.parse(
            model=MODEL_ID,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
            output_format=output_format,
            output_config={"effort": effort},
            betas=[FALLBACK_BETA],
            fallbacks="default",
        )
    except TypeError as e:                       # SDK could not find any credentials
        if "authentication" in str(e).lower():
            return None, "no_credentials"
        raise
    except anthropic.AuthenticationError:
        return None, "auth_error"
    except anthropic.RateLimitError:
        return None, "rate_limited"
    except anthropic.APIStatusError as e:
        return None, f"api_status_{getattr(e, 'status_code', 'unknown')}"
    except anthropic.APIConnectionError:
        return None, "connection_error"
    except anthropic.APIError:
        return None, "api_error"

    if resp.stop_reason == "refusal":
        return None, "refusal"
    if resp.stop_reason == "max_tokens":
        return None, "max_tokens"
    if resp.parsed_output is None:
        return None, "unparseable"
    return resp.parsed_output, None


def text_call(system: str, messages: list[dict], *, max_tokens: int, effort: str = "medium", client=None):
    """Plain-text reply with the same fallback and error handling. Returns (text | None, error | None)."""
    import anthropic
    try:
        client = client or get_client()
        resp = client.beta.messages.create(
            model=MODEL_ID,
            max_tokens=max_tokens,
            system=system,
            messages=messages,
            output_config={"effort": effort},
            betas=[FALLBACK_BETA],
            fallbacks="default",
        )
    except TypeError as e:
        if "authentication" in str(e).lower():
            return None, "no_credentials"
        raise
    except anthropic.AuthenticationError:
        return None, "auth_error"
    except anthropic.RateLimitError:
        return None, "rate_limited"
    except anthropic.APIStatusError as e:
        return None, f"api_status_{getattr(e, 'status_code', 'unknown')}"
    except anthropic.APIConnectionError:
        return None, "connection_error"
    except anthropic.APIError:
        return None, "api_error"

    if resp.stop_reason == "refusal":
        return None, "refusal"
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return (text, None) if text else (None, "empty")
