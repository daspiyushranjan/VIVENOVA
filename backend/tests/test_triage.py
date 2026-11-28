import json
import pytest
from datetime import datetime, timezone, timedelta
from app.database import SessionLocal
from app.models.entities import Ticket, Customer, AdminNotification, TicketEvent, User, utc_now
from app.services.sla import (
    calculate_sla_due_at, recalculate_ticket_sla, get_ticket_sla_progress,
    get_sla_duration, BASE_SLA_DURATIONS
)
from app.services.state_service import compute_sla_label, serialize_ticket
from app.services.triage import (
    deterministic_keyword_triage, apply_hybrid_guardrails, score_to_sentiment_label,
    evaluate_and_triage_ticket
)
from app.services.routing import select_best_agent, route_ticket_to_human, get_agent_load
from app.services.sla_monitor import check_and_update_sla_breaches

@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()

# ================= PART 1: PRIORITY FLOORS & SENTIMENT BANDS =================

def test_sentiment_bands():
    assert score_to_sentiment_label(15) == "Critical"
    assert score_to_sentiment_label(29) == "Critical"
    assert score_to_sentiment_label(35) == "Frustrated"
    assert score_to_sentiment_label(49) == "Frustrated"
    assert score_to_sentiment_label(55) == "Neutral"
    assert score_to_sentiment_label(74) == "Neutral"
    assert score_to_sentiment_label(85) == "Satisfied"
    assert score_to_sentiment_label(100) == "Satisfied"

def test_floor_payment_deducted_bumps_to_p2(db):
    """Payment deducted or duplicate charge must bump priority to at least P2."""
    ticket = Ticket(
        id="TKT-TEST-PAY",
        subject="Payment deducted but no order",
        topic="General",
        customer_id="CUS-101",
        customer_name="Rohan",
        customer_email="rohan@example.com",
        priority="P3",
        status="Open",
        sla_due_at=utc_now()
    )
    llm_proposal = {
        "topic": "Billing & Refunds",
        "priority": "P3",
        "sentimentScore": 35,
        "sentimentLabel": "Frustrated",
        "sentimentReason": "Payment deducted inquiry",
        "triageSummary": "Payment deducted check"
    }
    guarded, rules = apply_hybrid_guardrails(ticket, None, llm_proposal, "Subject: Payment deducted but no order\nPaise kat gaye")
    assert guarded["priority"] == "P2"
    assert "floor_p2_payment_deducted" in rules

def test_floor_critical_sentiment_bumps_to_p1(db):
    """Sentiment score below 20 must enforce P1 priority."""
    ticket = Ticket(
        id="TKT-TEST-CRIT",
        subject="Worst experience ever",
        topic="General",
        customer_id="CUS-101",
        customer_name="Rohan",
        customer_email="rohan@example.com",
        priority="P3",
        status="Open",
        sla_due_at=utc_now()
    )
    llm_proposal = {
        "topic": "General",
        "priority": "P2",
        "sentimentScore": 14,
        "sentimentLabel": "Critical",
        "sentimentReason": "Extreme anger",
        "triageSummary": "Furious customer"
    }
    guarded, rules = apply_hybrid_guardrails(ticket, None, llm_proposal, "Worst experience ever fraud company")
    assert guarded["priority"] == "P1"
    assert "floor_p1_critical_sentiment" in rules

def test_vip_customer_priority_bump(db):
    """VIP customer segment bumps priority by one tier (P3 -> P2, P2 -> P1)."""
    vip_customer = Customer(id="CUS-VIP", name="VIP Client", email="vip@example.com", segment="VIP")
    ticket = Ticket(id="TKT-VIP-1", subject="Size question", topic="Sizing & Fit", customer_id="CUS-VIP", customer_name="VIP", customer_email="vip@example.com", priority="P3", status="Open", sla_due_at=utc_now())
    
    llm_proposal = {
        "topic": "Sizing & Fit",
        "priority": "P3",
        "sentimentScore": 65,
        "sentimentLabel": "Neutral",
        "sentimentReason": "Routine sizing question",
        "triageSummary": "Sizing fit inquiry"
    }
    guarded, rules = apply_hybrid_guardrails(ticket, vip_customer, llm_proposal, "Does this fit?")
    assert guarded["priority"] == "P2"
    assert "vip_bump_p3_to_p2" in rules

def test_pending_refund_approval_enforces_p2(db):
    """A ticket with pending refund approval must be at least P2."""
    ticket = Ticket(
        id="TKT-APR",
        subject="Refund waiting",
        topic="Billing & Refunds",
        customer_id="CUS-102",
        customer_name="Ava",
        customer_email="ava@example.com",
        priority="P3",
        status="Pending Approval",
        pending_approval_json=json.dumps({"amountInr": 4950}),
        sla_due_at=utc_now()
    )
    llm_proposal = {
        "topic": "Billing & Refunds",
        "priority": "P3",
        "sentimentScore": 50,
        "sentimentLabel": "Neutral",
        "sentimentReason": "Waiting for refund",
        "triageSummary": "Approval pending"
    }
    guarded, rules = apply_hybrid_guardrails(ticket, None, llm_proposal, "Waiting for refund")
    assert guarded["priority"] == "P2"
    assert "floor_p2_pending_approval" in rules

def test_resolved_ticket_never_reprioritised(db):
    """Resolved tickets must never be reprioritized."""
    ticket = Ticket(
        id="TKT-RES",
        subject="Resolved query",
        topic="General",
        customer_id="CUS-101",
        customer_name="Rohan",
        customer_email="rohan@example.com",
        priority="P3",
        status="Resolved",
        sla_due_at=utc_now()
    )
    llm_proposal = {
        "topic": "Billing & Refunds",
        "priority": "P1",
        "sentimentScore": 10,
        "sentimentLabel": "Critical",
        "sentimentReason": "Late complaint",
        "triageSummary": "Late complaint"
    }
    guarded, rules = apply_hybrid_guardrails(ticket, None, llm_proposal, "Fraud! paise wapas karo")
    assert guarded["priority"] == "P3"
    assert "resolved_immutable" in rules

def test_monotonic_priority_never_downgrades(db):
    """Automatic triage may only escalate priority, never downgrade (e.g. P1 stays P1)."""
    ticket = Ticket(
        id="TKT-P1",
        subject="Urgent issue",
        topic="General",
        customer_id="CUS-101",
        customer_name="Rohan",
        customer_email="rohan@example.com",
        priority="P1",
        status="Open",
        sla_due_at=utc_now()
    )
    llm_proposal = {
        "topic": "General",
        "priority": "P3",
        "sentimentScore": 60,
        "sentimentLabel": "Neutral",
        "sentimentReason": "Calm response",
        "triageSummary": "Calm inquiry"
    }
    guarded, rules = apply_hybrid_guardrails(ticket, None, llm_proposal, "Thanks for looking into it")
    assert guarded["priority"] == "P1"
    assert "monotonic_floor_preserved" in rules

def test_manual_override_lock_survives(db):
    """When human agent locks priority and topic, triage never overwrites them."""
    ticket = Ticket(
        id="TKT-LOCK",
        subject="Custom handling",
        topic="Special VIP VIP",
        customer_id="CUS-101",
        customer_name="Rohan",
        customer_email="rohan@example.com",
        priority="P2",
        topic_locked=True,
        priority_locked=True,
        status="Open",
        sla_due_at=utc_now()
    )
    llm_proposal = {
        "topic": "Order status",
        "priority": "P1",
        "sentimentScore": 15,
        "sentimentLabel": "Critical",
        "sentimentReason": "Critical",
        "triageSummary": "Critical"
    }
    guarded, rules = apply_hybrid_guardrails(ticket, None, llm_proposal, "Where is my item?")
    assert guarded["priority"] == "P2"
    assert guarded["topic"] == "Special VIP VIP"
    assert "priority_lock_held" in rules
    assert "topic_lock_held" in rules

# ================= PART 2: SLA TARGETS & FROZEN-TIME LABELS =================

def test_sla_durations():
    assert get_sla_duration("P1") == timedelta(minutes=30)
    assert get_sla_duration("P2") == timedelta(hours=4)
    assert get_sla_duration("P3") == timedelta(hours=24)

def test_sla_label_frozen_time():
    fixed_now = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
    
    # 2 hours 14 mins in the future
    future_time = fixed_now + timedelta(hours=2, minutes=14)
    assert compute_sla_label("Open", future_time, now_dt=fixed_now) == "in 2h 14m"

    # 12 minutes in the past (breached)
    past_time = fixed_now - timedelta(minutes=12)
    assert compute_sla_label("Open", past_time, now_dt=fixed_now) == "breached 12m ago"

    # 1 hour 5 minutes in the past
    past_hour = fixed_now - timedelta(hours=1, minutes=5)
    assert compute_sla_label("Open", past_hour, now_dt=fixed_now) == "breached 1h 5m ago"

    # Resolved stops the clock
    assert compute_sla_label("Resolved", past_time, now_dt=fixed_now) == "Resolved"

def test_recalculate_sla_on_priority_change():
    created = datetime(2026, 11, 28, 10, 0, 0, tzinfo=timezone.utc)
    ticket = Ticket(
        id="TKT-SLA-RECALC",
        subject="SLA check",
        topic="General",
        customer_id="CUS-101",
        customer_name="Rohan",
        customer_email="rohan@example.com",
        priority="P3",
        status="Open",
        created_at=created,
        sla_due_at=created + timedelta(hours=24)
    )
    # Switch to P1
    ticket.priority = "P1"
    new_due = recalculate_ticket_sla(ticket)
    assert new_due == created + timedelta(minutes=30)

# ================= PART 3: BACKGROUND SLA MONITOR =================

def test_sla_monitor_warning_and_breach(db):
    """Monitor sweeps open tickets and creates warning at 80% and breach at 100% exactly once."""
    now = datetime.now(timezone.utc)
    # Create ticket created 25 mins ago with P1 (30m SLA) -> 25/30 = 83.3% elapsed -> Warning threshold
    t_warning = Ticket(
        id="TKT-MON-WARN",
        subject="Warning ticket",
        topic="General",
        customer_id="CUS-101",
        customer_name="Rohan",
        customer_email="rohan@example.com",
        priority="P1",
        status="Open",
        created_at=now - timedelta(minutes=25),
        sla_due_at=now + timedelta(minutes=5),
        sla_warning_sent=False,
        sla_breached_sent=False
    )
    # Create ticket created 35 mins ago with P1 -> 35/30 = 116.7% elapsed -> Breached threshold
    t_breach = Ticket(
        id="TKT-MON-BREACH",
        subject="Breached ticket",
        topic="General",
        customer_id="CUS-102",
        customer_name="Ava",
        customer_email="ava@example.com",
        priority="P1",
        status="Open",
        created_at=now - timedelta(minutes=35),
        sla_due_at=now - timedelta(minutes=5),
        sla_warning_sent=False,
        sla_breached_sent=False
    )
    db.add(t_warning)
    db.add(t_breach)
    db.commit()

    # First sweep
    count = check_and_update_sla_breaches()
    assert count >= 2

    db.refresh(t_warning)
    db.refresh(t_breach)
    assert t_warning.sla_warning_sent is True
    assert t_warning.sla_breached_sent is False
    assert t_breach.sla_breached_sent is True

    # Second sweep: Deduplication ensures no duplicate notifications are generated
    count_second = check_and_update_sla_breaches()
    assert count_second == 0

# ================= PART 4: ROUTING BY SKILL & LOAD =================

def test_routing_skill_match_and_load(db):
    """Tickets route to matching skill, balancing by active urgent workload."""
    agent_name, match_reason, load = select_best_agent(db, "Order status")
    assert agent_name == "Aakash Verma"
    assert match_reason == "skill_match"

    agent_name_returns, match_reason_returns, _ = select_best_agent(db, "Returns & Exchanges")
    assert agent_name_returns == "Neha Sharma"
    assert match_reason_returns == "skill_match"

    agent_name_billing, match_reason_billing, _ = select_best_agent(db, "Billing & Refunds")
    assert agent_name_billing == "Priya S."
    assert match_reason_billing == "skill_match"

def test_route_ticket_to_human_records_event(db):
    ticket = Ticket(
        id="TKT-ROUTE-TEST",
        subject="Exchange jacket",
        topic="Returns & Exchanges",
        customer_id="CUS-104",
        customer_name="Vikram",
        customer_email="vikram@example.com",
        priority="P2",
        status="Human Requested",
        assigned_to="DeskPilot AI",
        sla_due_at=utc_now()
    )
    db.add(ticket)
    db.commit()

    assigned = route_ticket_to_human(ticket, db, reason="Customer escalated to human")
    assert assigned == "Neha Sharma"
    assert ticket.assigned_to == "Neha Sharma"

    event = db.query(TicketEvent).filter(
        TicketEvent.ticket_id == ticket.id,
        TicketEvent.event_type == "routed"
    ).first()
    assert event is not None
    assert "Neha Sharma" in event.reason

# ================= PART 5: ENDPOINT ROLE PROTECTION & IDEMPOTENCE =================

def test_auto_triage_endpoint_role_protection(client, customer_token, admin_token):
    # Customer gets 403 Forbidden
    res_cust = client.post("/api/tickets/auto-triage", headers={"Authorization": f"Bearer {customer_token}"})
    assert res_cust.status_code == 403

    # Admin gets 200 OK and processedCount
    res_admin = client.post("/api/tickets/auto-triage", headers={"Authorization": f"Bearer {admin_token}"})
    assert res_admin.status_code == 200
    data = res_admin.json()
    assert "processedCount" in data
    assert "state" in data
    assert data["processedCount"] >= 0

def test_get_ticket_events_endpoint(client, admin_token, db):
    ticket = db.query(Ticket).first()
    res = client.get(f"/api/tickets/{ticket.id}/events", headers={"Authorization": f"Bearer {admin_token}"})
    assert res.status_code == 200
    data = res.json()
    assert "events" in data
    assert isinstance(data["events"], list)
