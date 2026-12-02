import json
import time
import threading
from types import SimpleNamespace
import pytest
from starlette.websockets import WebSocketDisconnect

from app.database import SessionLocal
from app.models.entities import Ticket, Message, TicketEvent, AgentPolicyConfig, AdminNotification
from app.services.llm.base import LLMProvider
from app.services.llm.factory import set_llm_provider
from app.services.triage import TriageLLMOutput
from app.services.copilot import CopilotSuggestionOutput


class FakeLLMProvider(LLMProvider):
    """Deterministic fake LLM provider for Loop 5 unit/integration tests (never calls real Gemini)."""

    def __init__(self, fail_copilot: bool = False, agent_delay_hook=None, agent_reply: str = "Hi! DeskPilot AI verified your order status and everything is on track."):
        self.fail_copilot = fail_copilot
        self.agent_delay_hook = agent_delay_hook
        self.agent_reply = agent_reply
        self.agent_calls = 0
        self.copilot_calls = 0
        self.triage_calls = 0

    def generate_chat(self, messages, system_instruction=None) -> str:
        self.agent_calls += 1
        return "Fake agent chat reply."

    def generate_structured(self, prompt: str, response_schema=None, system_instruction=None):
        schema_name = getattr(response_schema, "__name__", "")
        if schema_name == "CopilotSuggestionOutput" or "Copilot" in (system_instruction or ""):
            self.copilot_calls += 1
            if self.fail_copilot:
                raise RuntimeError("Simulated Copilot LLM outage")
            return CopilotSuggestionOutput(
                suggestedReply="Hi Rohan, your order #VN-2841 is packed and ready to ship today per [Threadora_Shipping_and_Delivery_Policy.pdf, p. 1].",
                confidence=93,
                groundedSourcesUsed=2,
            )
        self.triage_calls += 1
        return TriageLLMOutput(
            topic="Order status",
            priority="P3",
            sentimentScore=62,
            sentimentLabel="Neutral",
            sentimentReason="Routine order status inquiry.",
            triageSummary="Customer inquiring about order status."
        )

    def embed_text(self, text: str):
        return [0.1] * 16

    def embed_batch(self, texts):
        return [[0.1] * 16 for _ in texts]

    async def stream_chat(self, messages, system_instruction=None):
        yield "Fake stream"

    def generate_agent_content(self, contents, config):
        self.agent_calls += 1
        if self.agent_delay_hook:
            self.agent_delay_hook()
        return SimpleNamespace(
            candidates=[SimpleNamespace(content=None)],
            function_calls=None,
            text=self.agent_reply
        )


@pytest.fixture
def fake_llm():
    provider = FakeLLMProvider()
    set_llm_provider(provider)
    yield provider
    set_llm_provider(None)


@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()


@pytest.fixture
def agent_token(client):
    res = client.post("/api/auth/login", json={
        "email": "aakash.v@threadora.in",
        "password": "agent123"
    })
    assert res.status_code == 200
    return res.json()["token"]


@pytest.fixture
def second_customer_token(client):
    res = client.post("/api/auth/login", json={
        "email": "ava.k@example.com",
        "password": "customer123"
    })
    assert res.status_code == 200
    return res.json()["token"]


def _ensure_auto_deploy(db, enabled: bool):
    cfg = db.query(AgentPolicyConfig).first()
    if cfg:
        cfg.auto_deploy_enabled = enabled
        db.commit()


def test_takeover_silences_ai_and_generates_copilot_suggestion(client, customer_token, agent_token, fake_llm, db):
    """Takeover pauses AI (zero agent model calls on customer replies) and drafts copilot suggestion instead."""
    _ensure_auto_deploy(db, True)

    create_res = client.post(
        "/api/tickets",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"subject": "Order status check", "message": "Where is my order #VN-2841?", "orderId": "#VN-2841"}
    )
    assert create_res.status_code == 200
    tid = create_res.json()["ticket"]["id"]
    initial_agent_calls = fake_llm.agent_calls
    assert initial_agent_calls >= 1

    # Agent (Aakash Verma) takes over
    patch_res = client.patch(
        f"/api/tickets/{tid}",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"aiPausedForHuman": True}
    )
    assert patch_res.status_code == 200
    t_data = patch_res.json()["ticket"]
    assert t_data["aiPausedForHuman"] is True
    assert t_data["assignedTo"] == "Aakash Verma"

    evts = db.query(TicketEvent).filter(TicketEvent.ticket_id == tid, TicketEvent.event_type == "takeover").all()
    assert len(evts) == 1
    assert evts[0].actor == "Aakash Verma"

    # Customer sends follow-up message -> ZERO agent calls, copilot suggestion generated and NOT auto-sent
    msg_count_before = len(t_data["messages"])
    fake_llm.agent_calls = 0
    fake_llm.copilot_calls = 0

    reply_res = client.post(
        f"/api/tickets/{tid}/reply",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"body": "Please reply quickly, I need tracking details."}
    )
    assert reply_res.status_code == 200
    updated = reply_res.json()["ticket"]

    assert fake_llm.agent_calls == 0  # ZERO autonomous agent calls while paused!
    assert fake_llm.copilot_calls >= 1
    assert updated["aiSuggestedReply"] is not None
    assert "VN-2841" in updated["aiSuggestedReply"]
    # Only the customer's new message was appended; suggestion was NOT auto-sent
    assert len(updated["messages"]) == msg_count_before + 1
    assert updated["messages"][-1]["role"] == "customer"


def test_handback_resumes_ai_and_preserves_assignment(client, customer_token, agent_token, fake_llm, db):
    """Handback re-enables AI on the next customer message, preserves assigned agent, and logs handback event."""
    _ensure_auto_deploy(db, True)

    create_res = client.post(
        "/api/tickets",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"subject": "Tracking question", "message": "Checking order #VN-2841"}
    )
    tid = create_res.json()["ticket"]["id"]

    # Takeover by Aakash Verma
    client.patch(
        f"/api/tickets/{tid}",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"aiPausedForHuman": True}
    )

    # Handback by Aakash Verma
    hb_res = client.patch(
        f"/api/tickets/{tid}",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"aiPausedForHuman": False}
    )
    assert hb_res.status_code == 200
    hb_ticket = hb_res.json()["ticket"]
    assert hb_ticket["aiPausedForHuman"] is False
    assert hb_ticket["assignedTo"] == "Aakash Verma"  # Preserved!

    evts = db.query(TicketEvent).filter(TicketEvent.ticket_id == tid, TicketEvent.event_type == "handback").all()
    assert len(evts) == 1

    # Next customer message is answered by AI again
    fake_llm.agent_calls = 0
    reply_res = client.post(
        f"/api/tickets/{tid}/reply",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"body": "Has it shipped yet?"}
    )
    assert reply_res.status_code == 200
    after = reply_res.json()["ticket"]
    assert fake_llm.agent_calls >= 1
    assert after["messages"][-1]["role"] == "gemini_agent"


def test_in_flight_race_takeover_discards_ai_reply(client, customer_token, admin_token, db):
    """If an agent takes over while the AI is mid-run, the in-flight AI reply must be discarded."""
    _ensure_auto_deploy(db, True)

    # First create ticket normally with fast fake
    fast_llm = FakeLLMProvider()
    set_llm_provider(fast_llm)
    create_res = client.post(
        "/api/tickets",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"subject": "Race test ticket", "message": "Initial message"}
    )
    assert create_res.status_code == 200
    tid = create_res.json()["ticket"]["id"]
    baseline_msgs = len(create_res.json()["ticket"]["messages"])

    started_evt = threading.Event()
    proceed_evt = threading.Event()

    def slow_hook():
        started_evt.set()
        proceed_evt.wait(timeout=5.0)

    slow_llm = FakeLLMProvider(
        agent_delay_hook=slow_hook,
        agent_reply="SLOW_IN_FLIGHT_AI_REPLY_MUST_BE_DISCARDED"
    )
    set_llm_provider(slow_llm)

    reply_result = {}

    def run_customer_reply():
        reply_result["res"] = client.post(
            f"/api/tickets/{tid}/reply",
            headers={"Authorization": f"Bearer {customer_token}"},
            json={"body": "Customer message starting slow AI run"}
        )

    t = threading.Thread(target=run_customer_reply)
    t.start()

    # Wait until AI is actively mid-run inside generate_agent_content
    assert started_evt.wait(timeout=5.0)

    # Human agent takes over mid-run!
    patch_res = client.patch(
        f"/api/tickets/{tid}",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"aiPausedForHuman": True}
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["ticket"]["aiPausedForHuman"] is True

    # Release the slow LLM call
    proceed_evt.set()
    t.join(timeout=5.0)
    set_llm_provider(None)

    assert reply_result["res"].status_code == 200
    # Re-fetch ticket from DB: ONLY the customer message should exist; the AI reply MUST be discarded!
    get_res = client.get(f"/api/tickets/{tid}", headers={"Authorization": f"Bearer {admin_token}"})
    msgs = get_res.json()["ticket"]["messages"]
    assert len(msgs) == baseline_msgs + 1
    assert msgs[-1]["role"] == "customer"
    assert not any("SLOW_IN_FLIGHT_AI_REPLY_MUST_BE_DISCARDED" in m["body"] for m in msgs)


def test_approve_suggested_edited_body_author_and_permissions(client, admin_token, agent_token, customer_token, fake_llm, db):
    """approve-suggested sends edited text as admin with real agent name, clears suggestion, rejects empty, blocks customers."""
    _ensure_auto_deploy(db, False)  # Review mode

    create_res = client.post(
        "/api/tickets",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"subject": "Review mode ticket", "message": "When will #VN-2841 arrive?"}
    )
    assert create_res.status_code == 200
    t_data = create_res.json()["ticket"]
    tid = t_data["id"]

    # Suggestion is saved and NEVER auto-sent
    assert t_data["aiSuggestedReply"] is not None
    assert len(t_data["messages"]) == 1

    # Customer cannot call approve-suggested (403)
    cust_res = client.post(
        f"/api/tickets/{tid}/approve-suggested",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"editedBody": "Hacked reply"}
    )
    assert cust_res.status_code == 403

    # Empty / whitespace editedBody rejected (400) even when suggestion exists
    empty_res = client.post(
        f"/api/tickets/{tid}/approve-suggested",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"editedBody": "   "}
    )
    assert empty_res.status_code == 400

    # Agent (Aakash Verma) approves with edits
    ok_res = client.post(
        f"/api/tickets/{tid}/approve-suggested",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"editedBody": "Hi Rohan, Aakash here — your order ships this evening!"}
    )
    assert ok_res.status_code == 200
    final_ticket = ok_res.json()["ticket"]
    assert final_ticket["aiSuggestedReply"] is None
    assert final_ticket["aiSuggestedConfidence"] is None
    assert final_ticket["aiGroundedSources"] == 0
    assert final_ticket["messages"][-1]["role"] == "admin"
    assert final_ticket["messages"][-1]["authorName"] == "Aakash Verma"
    assert "Aakash here" in final_ticket["messages"][-1]["body"]

    _ensure_auto_deploy(db, True)


def test_copilot_failure_non_blocking_and_suggestion_cleared_on_reply(client, customer_token, admin_token, db):
    """Copilot LLM failures never block requests; admin reply and newer customer message clear stale suggestions."""
    _ensure_auto_deploy(db, False)
    failing_llm = FakeLLMProvider(fail_copilot=True)
    set_llm_provider(failing_llm)

    # Ticket creation succeeds even when copilot fails
    res = client.post(
        "/api/tickets",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"subject": "Outage test", "message": "Checking order"}
    )
    assert res.status_code == 200
    tid = res.json()["ticket"]["id"]
    assert res.json()["ticket"]["aiSuggestedReply"] is None

    # Now switch to working provider and regenerate draft
    working_llm = FakeLLMProvider(fail_copilot=False)
    set_llm_provider(working_llm)
    draft_res = client.post(
        f"/api/tickets/{tid}/run-ai",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"mode": "draft"}
    )
    assert draft_res.status_code == 200
    assert draft_res.json()["ticket"]["aiSuggestedReply"] is not None

    # If a newer customer message arrives while copilot is failing, stale suggestion MUST be cleared
    set_llm_provider(failing_llm)
    cust_reply = client.post(
        f"/api/tickets/{tid}/reply",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"body": "Any update?"}
    )
    assert cust_reply.status_code == 200
    assert cust_reply.json()["ticket"]["aiSuggestedReply"] is None

    set_llm_provider(None)
    _ensure_auto_deploy(db, True)


def test_websocket_rejects_bad_tokens(client):
    """WebSocket must reject missing or invalid JWT tokens."""
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws"):
            pass

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws?token=invalid.jwt.token"):
            pass


def test_websocket_audience_scoping(client, admin_token, customer_token, second_customer_token, fake_llm, db):
    """Customer only receives events for their own tickets; never another customer's events or admin notifications."""
    _ensure_auto_deploy(db, True)

    with client.websocket_connect(f"/ws?token={customer_token}") as rohan_ws, \
         client.websocket_connect(f"/ws?token={second_customer_token}") as ava_ws, \
         client.websocket_connect(f"/ws?token={admin_token}") as admin_ws:

        # Ava (second customer) creates a ticket and escalates it
        create_res = client.post(
            "/api/tickets",
            headers={"Authorization": f"Bearer {second_customer_token}"},
            json={"subject": "Ava private issue", "message": "Need help with #VN-2845"}
        )
        assert create_res.status_code == 200
        ava_tid = create_res.json()["ticket"]["id"]

        esc_res = client.post(
            f"/api/tickets/{ava_tid}/request-human",
            headers={"Authorization": f"Bearer {second_customer_token}"},
            json={"reason": "Ava wants human help"}
        )
        assert esc_res.status_code == 200

        # Ping Rohan WS and drain queued messages before pong -> Rohan must see ZERO events for Ava's ticket!
        rohan_ws.send_text("ping")
        rohan_events = []
        while True:
            txt = rohan_ws.receive_text()
            if txt == "pong":
                break
            rohan_events.append(json.loads(txt))
        assert len(rohan_events) == 0, f"Customer leaked foreign events: {rohan_events}"

        # Ava WS sees her ticket's message.created/ticket.updated/ai_typing, NEVER notification.urgent or ai_suggested
        ava_ws.send_text("ping")
        ava_events = []
        while True:
            txt = ava_ws.receive_text()
            if txt == "pong":
                break
            ava_events.append(json.loads(txt))
        ava_types = {e["event"] for e in ava_events}
        assert "message.created" in ava_types
        assert "ticket.updated" in ava_types
        assert "notification.urgent" not in ava_types
        assert "ticket.ai_suggested" not in ava_types

        # Admin WS sees ALL event types including notification.urgent and ticket.ai_suggested
        admin_ws.send_text("ping")
        admin_events = []
        while True:
            txt = admin_ws.receive_text()
            if txt == "pong":
                break
            admin_events.append(json.loads(txt))
        admin_types = {e["event"] for e in admin_events}
        assert "message.created" in admin_types
        assert "ticket.updated" in admin_types
        assert "ticket.ai_typing" in admin_types
        assert "notification.urgent" in admin_types
        assert "ticket.ai_suggested" in admin_types


def test_notification_bell_read_and_read_all(client, admin_token, customer_token, fake_llm):
    """Notification endpoints mark single and all notifications read accurately."""
    esc = client.post(
        "/api/tickets",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"subject": "Bell check", "message": "Help!"}
    )
    tid = esc.json()["ticket"]["id"]
    client.post(
        f"/api/tickets/{tid}/request-human",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"reason": "Need urgent review"}
    )

    state_res = client.get("/api/state", headers={"Authorization": f"Bearer {admin_token}"})
    notifs = state_res.json()["state"]["notifications"]
    unread = [n for n in notifs if not n["read"]]
    assert len(unread) >= 1

    # Single read
    r1 = client.post(f"/api/notifications/{unread[0]['id']}/read", headers={"Authorization": f"Bearer {admin_token}"})
    assert r1.status_code == 200
    after_one = [n for n in r1.json()["state"]["notifications"] if not n["read"]]
    assert len(after_one) == len(unread) - 1

    # Mark all read
    r_all = client.post("/api/notifications/read-all", headers={"Authorization": f"Bearer {admin_token}"})
    assert r_all.status_code == 200
    after_all = [n for n in r_all.json()["state"]["notifications"] if not n["read"]]
    assert len(after_all) == 0


def test_utc_iso_serialization_includes_timezone(client, customer_token, fake_llm):
    """Serialized ticket timestamps include UTC offset so browsers compute SLA countdowns accurately."""
    res = client.post(
        "/api/tickets",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"subject": "TZ check", "message": "Checking order #VN-2841"}
    )
    assert res.status_code == 200
    t = res.json()["ticket"]
    assert t["slaDueAt"].endswith("+00:00") or t["slaDueAt"].endswith("Z")
    assert t["createdAt"].endswith("+00:00") or t["createdAt"].endswith("Z")

