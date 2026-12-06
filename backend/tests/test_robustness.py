import pytest
from app.config import settings
from app.database import SessionLocal
from app.models.entities import Ticket, AdminNotification, AgentPolicyConfig
from app.services.llm.gemini import GeminiProvider
from app.services.llm.factory import set_llm_provider
from app.services.rate_limit import rate_limiter


@pytest.fixture(autouse=True)
def reset_rate_limiter_fixture():
    rate_limiter.reset()
    yield
    rate_limiter.reset()


def test_health_endpoint_no_secrets(client):
    """GET /api/health reports database, chromadb, llm, models without leaking secrets."""
    res = client.get("/api/health?probe=false")
    assert res.status_code == 200
    body = res.json()
    assert body["app"] == "DeskPilot"
    assert "models" in body
    assert "chatModel" in body["models"]
    assert "embedModel" in body["models"]
    assert "database" in body["checks"]
    assert body["checks"]["database"]["ok"] is True
    assert "chromadb" in body["checks"]
    assert body["checks"]["chromadb"]["ok"] is True
    assert "llm" in body["checks"]

    raw_text = res.text
    if settings.GEMINI_API_KEY and len(settings.GEMINI_API_KEY) > 8:
        assert settings.GEMINI_API_KEY not in raw_text
    assert settings.JWT_SECRET not in raw_text


def test_reset_demo_protection(client, customer_token, admin_token, monkeypatch):
    """POST /api/reset-demo is forbidden for customers and requires DEMO_MODE=true."""
    cust_res = client.post("/api/reset-demo", headers={"Authorization": f"Bearer {customer_token}"})
    assert cust_res.status_code == 403

    monkeypatch.setattr(settings, "DEMO_MODE", False)
    disabled_res = client.post("/api/reset-demo", headers={"Authorization": f"Bearer {admin_token}"})
    assert disabled_res.status_code == 403

    monkeypatch.setattr(settings, "DEMO_MODE", True)
    ok_res = client.post("/api/reset-demo", headers={"Authorization": f"Bearer {admin_token}"})
    assert ok_res.status_code == 200
    tickets = ok_res.json()["state"]["tickets"]
    assert len(tickets) >= 5
    # Verify Rohan has 2 orders in demo seed
    rohan_orders = [o for o in ok_res.json()["state"]["orders"] if o["customerId"] == "CUS-101"]
    assert len(rohan_orders) == 2


def test_bad_api_key_escalates_gracefully_with_holding_message(client, customer_token, monkeypatch):
    """Simulated bad API key must never crash: returns polite holding message and escalates to human."""
    db = SessionLocal()
    cfg = db.query(AgentPolicyConfig).first()
    if cfg:
        cfg.auto_deploy_enabled = True
        db.commit()
    db.close()

    bad_provider = GeminiProvider(api_key="BAD_INVALID_API_KEY_TEST")
    set_llm_provider(bad_provider)
    try:
        res = client.post(
            "/api/tickets",
            headers={"Authorization": f"Bearer {customer_token}"},
            json={
                "subject": "Bad key resilience test",
                "message": "Where is my order #VN-2841?",
                "orderId": "#VN-2841",
            },
        )
        assert res.status_code == 200
        ticket = res.json()["ticket"]
        assert ticket["status"] == "Human Requested"
        assert ticket["humanRequested"] is True
        assert ticket["aiPausedForHuman"] is True
        assert ticket["priority"] == "P1"
        msgs = ticket["messages"]
        assert len(msgs) >= 2
        assert msgs[-1]["role"] == "gemini_agent"
        assert "specialist" in msgs[-1]["body"].lower() or "delay" in msgs[-1]["body"].lower()
    finally:
        set_llm_provider(None)


def test_input_length_limit_enforced(client, customer_token):
    """Messages exceeding 4000 chars are rejected cleanly with 422."""
    res = client.post(
        "/api/tickets",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"subject": "Too long", "message": "x" * 4005},
    )
    assert res.status_code == 422


def test_login_rate_limiter_enforces_429(client):
    """Repeated failed login requests trigger 429 rate limit."""
    rate_limiter.reset()
    statuses = []
    for _ in range(26):
        r = client.post("/api/auth/login", json={"email": "priya.s@threadora.in", "password": "wrong"})
        statuses.append(r.status_code)
    assert 429 in statuses
    rate_limiter.reset()
