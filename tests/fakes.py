"""Fake Claude client: records the request, returns a canned response or raises."""


class _Resp:
    def __init__(self, parsed=None, text="", stop_reason="end_turn"):
        self.parsed_output = parsed
        self.stop_reason = stop_reason
        self.content = [type("Block", (), {"type": "text", "text": text})()] if text else []


class _Messages:
    def __init__(self, resp=None, exc=None):
        self.resp, self.exc, self.calls = resp, exc, []

    def _go(self, kwargs):
        self.calls.append(kwargs)
        if self.exc is not None:
            raise self.exc
        return self.resp

    def parse(self, **kwargs):
        return self._go(kwargs)

    def create(self, **kwargs):
        return self._go(kwargs)


class FakeClient:
    def __init__(self, parsed=None, text="", stop_reason="end_turn", exc=None):
        self.beta = type("Beta", (), {})()
        self.beta.messages = _Messages(_Resp(parsed, text, stop_reason), exc)

    @property
    def calls(self):
        return self.beta.messages.calls


def sdk_error(cls):
    """An instance of an anthropic exception class without building an HTTP response."""
    return cls.__new__(cls)
