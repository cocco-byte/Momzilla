"""Full /chat request against Postgres, with Claude replaced by fakes."""
import uuid

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from backend.auth import hash_password
from backend.chat_agent import CRISIS_RESOURCE_LINE
from backend.models import RiskTier
from backend.risk_classifier import Classification

pytestmark = pytest.mark.usefixtures("db")
client = TestClient(main.app)


def _setup(monkeypatch, tier: RiskTier):
    from backend import db
    db.create_counselor(id=str(uuid.uuid4()), name="C", contact_email="c@example.edu", username="c",
                        password_hash=hash_password("correct-horse-battery-staple"))
    monkeypatch.setattr(main, "classify_risk", lambda history: Classification(tier, "claude"))
    monkeypatch.setattr("backend.chat_agent.text_call", lambda *a, **k: ("I hear you.", None))


def _alerts():
    token = client.post("/auth/login", json={"username": "c", "password": "correct-horse-battery-staple"}
                        ).json()["access_token"]
    return client.get("/counselor/alerts", headers={"Authorization": f"Bearer {token}"}).json()


def test_imminent_message_alerts_counselor_without_content_and_shows_crisis_line(monkeypatch):
    _setup(monkeypatch, RiskTier.IMMINENT)
    secret = "a very private sentence"
    resp = client.post("/chat", json={"student_id": "s1", "message": secret}).json()
    assert resp["reply"].endswith(CRISIS_RESOURCE_LINE)

    alerts = _alerts()
    assert len(alerts) == 1 and alerts[0]["tier"] == "imminent"
    assert secret not in str(alerts)

    # a second imminent message in the same session: no duplicate alert, no repeated crisis line
    again = client.post("/chat", json={"student_id": "s1", "session_id": resp["session_id"],
                                       "message": "still here"}).json()
    assert CRISIS_RESOURCE_LINE not in again["reply"]
    assert len(_alerts()) == 1


def test_low_risk_message_never_reaches_counselor(monkeypatch):
    _setup(monkeypatch, RiskTier.LOW)
    client.post("/chat", json={"student_id": "s2", "message": "rough day"})
    assert _alerts() == []
