import json
import pytest
from app.database import SessionLocal
from app.models.entities import (
    Customer, OrderRecord, Ticket, Message, AgentPolicyConfig, AdminNotification, AgentTrace
)
from app.services.agent.tools import (
    ToolContext, lookup_order, issue_order_refund, cancel_order,
    initiate_exchange_or_return, search_store_policy, request_human_assistance
)

@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()

@pytest.fixture
def rohan_ctx(db):
    ticket = db.query(Ticket).filter(Ticket.id == "VN-3842").first()
    customer = db.query(Customer).filter(Customer.id == "CUS-101").first()
    cfg = db.query(AgentPolicyConfig).first()
    return ToolContext(
        db=db,
        ticket_id="VN-3842",
        customer_id="CUS-101",
        customer=customer,
        ticket=ticket,
        policy_config=cfg
    )

@pytest.fixture
def ava_ctx(db):
    ticket = db.query(Ticket).filter(Ticket.id == "VN-3844").first()
    customer = db.query(Customer).filter(Customer.id == "CUS-102").first()
    cfg = db.query(AgentPolicyConfig).first()
    return ToolContext(
        db=db,
        ticket_id="VN-3844",
        customer_id="CUS-102",
        customer=customer,
        ticket=ticket,
        policy_config=cfg
    )

def test_tool_customer_isolation_lookup(ava_ctx):
    """Ava (CUS-102) must NOT be able to view Rohan's (CUS-101) order #VN-2841."""
    res, status, _ = lookup_order(ava_ctx, "VN-2841")
    assert status == "blocked"
    assert res.get("found") is False
    assert "order" not in res

def test_tool_customer_isolation_refund(ava_ctx):
    """Ava must NOT be able to refund Rohan's order."""
    res, status, _ = issue_order_refund(
        ava_ctx, orderId="VN-2841", amountInr=1000, reason="Malicious refund attempt", reasonCode="cancel_before_shipping"
    )
    assert status == "blocked"
    assert res.get("executed") is False
    assert "not belong" in res.get("reason", "").lower()

def test_tool_customer_isolation_cancel(ava_ctx):
    """Ava must NOT be able to cancel Rohan's order."""
    res, status, _ = cancel_order(ava_ctx, orderId="VN-2841", reason="Malicious cancel")
    assert status == "blocked"
    assert res.get("executed") is False
    assert "not belong" in res.get("error", "").lower()

def test_tool_refund_amount_exceeds_remaining(ava_ctx, db):
    """Cannot refund more than remaining refundable balance on order."""
    order = db.query(OrderRecord).filter(OrderRecord.id == "#VN-2845").first()
    order.payment_status = "Paid"
    order.refunded_inr = 0
    db.commit()

    res, status, _ = issue_order_refund(
        ava_ctx, orderId="VN-2845", amountInr=10000, reason="Excess refund", reasonCode="cancel_before_shipping"
    )
    assert status == "blocked"
    assert res.get("executed") is False
    assert "exceeds remaining" in res.get("reason", "").lower()

def test_tool_refund_already_refunded(ava_ctx, db):
    """Cannot refund an already refunded order."""
    order = db.query(OrderRecord).filter(OrderRecord.id == "#VN-2845").first()
    order.payment_status = "Refunded"
    order.refunded_inr = order.total_inr
    db.commit()

    res, status, _ = issue_order_refund(
        ava_ctx, orderId="VN-2845", amountInr=500, reason="Repeat refund", reasonCode="cancel_before_shipping"
    )
    assert status == "blocked"
    assert res.get("executed") is False
    assert "already fully refunded" in res.get("reason", "").lower()

def test_tool_refund_over_limit_triggers_approval(ava_ctx, db):
    """Refund > auto_refund_limit_inr (2500) triggers Pending Approval gate."""
    order = db.query(OrderRecord).filter(OrderRecord.id == "#VN-2845").first()
    order.payment_status = "Paid"
    order.order_status = "Confirmed"
    order.refunded_inr = 0
    db.commit()

    ticket = db.query(Ticket).filter(Ticket.id == "VN-3844").first()
    ticket.pending_approval_json = None
    db.commit()

    res, status, chip = issue_order_refund(
        ava_ctx, orderId="VN-2845", amountInr=3500, reason="High value pre-dispatch cancellation", reasonCode="cancel_before_shipping"
    )
    assert status == "completed"
    assert res.get("status") == "pending_approval"
    assert res.get("executed") is False

    # Check ticket pending approval
    db.refresh(ticket)
    assert ticket.status == "Pending Approval"
    assert ticket.pending_approval_json is not None
    pending_data = json.loads(ticket.pending_approval_json)
    assert pending_data["amountInr"] == 3500
    assert pending_data["actionType"] == "refund"

def test_tool_refund_under_limit_executes(ava_ctx, db):
    """Refund <= auto_refund_limit_inr (2500) executes autonomously."""
    order = db.query(OrderRecord).filter(OrderRecord.id == "#VN-2845").first()
    order.payment_status = "Duplicate Charge"
    order.order_status = "Confirmed"
    order.refunded_inr = 0
    db.commit()

    res, status, chip = issue_order_refund(
        ava_ctx, orderId="VN-2845", amountInr=1299, reason="Duplicate charge", reasonCode="duplicate_charge"
    )
    assert status == "completed"
    assert res.get("status") == "executed"
    assert res.get("executed") is True
    assert res.get("refundedInr") == 1299

    db.refresh(order)
    assert order.refunded_inr == 1299

def test_tool_cancel_dispatched_order_blocked(db):
    """Dispatched/delivered order cannot be cancelled under cancellation policy."""
    ticket = db.query(Ticket).filter(Ticket.id == "VN-3841").first()
    customer = db.query(Customer).filter(Customer.id == "CUS-104").first()
    cfg = db.query(AgentPolicyConfig).first()
    ctx = ToolContext(db=db, ticket_id="VN-3841", customer_id="CUS-104", customer=customer, ticket=ticket, policy_config=cfg)

    res, status, _ = cancel_order(ctx, orderId="VN-2839", reason="Need to cancel")
    assert status == "blocked"
    assert res.get("executed") is False
    assert "delivered" in res.get("message", "").lower() or "dispatched" in res.get("message", "").lower()

def test_tool_exchange_delivered_order(db):
    """Size exchange on delivered order succeeds."""
    ticket = db.query(Ticket).filter(Ticket.id == "VN-3841").first()
    customer = db.query(Customer).filter(Customer.id == "CUS-104").first()
    cfg = db.query(AgentPolicyConfig).first()
    ctx = ToolContext(db=db, ticket_id="VN-3841", customer_id="CUS-104", customer=customer, ticket=ticket, policy_config=cfg)

    res, status, chip = initiate_exchange_or_return(ctx, orderId="VN-2839", action="exchange", targetSize="L")
    assert status == "completed"
    assert res.get("executed") is True
    assert res.get("action") == "exchange"
    assert res.get("targetSize") == "L"

def test_tool_search_store_policy(rohan_ctx):
    """Semantic policy search retrieves citations from ChromaDB."""
    res, status, chip = search_store_policy(rohan_ctx, query="cancellation policy timeline")
    assert status == "completed"
    assert len(res.get("citations", [])) > 0
    assert chip is not None
    assert "Policy search" in chip.get("label", "")

def test_api_approval_endpoint_approve(client, admin_token, db):
    """POST /api/tickets/{id}/approval with 'approve' executes pending refund."""
    order = db.query(OrderRecord).filter(OrderRecord.id == "#VN-2845").first()
    order.payment_status = "Paid"
    order.refunded_inr = 0
    db.commit()

    ticket = db.query(Ticket).filter(Ticket.id == "VN-3844").first()
    ticket.status = "Pending Approval"
    ticket.pending_approval_json = json.dumps({
        "id": "APR-TEST1",
        "actionType": "refund",
        "orderId": "#VN-2845",
        "customerId": "CUS-102",
        "amountInr": 3500,
        "reason": "Approved by senior manager"
    })
    db.commit()

    res = client.post(
        f"/api/tickets/{ticket.id}/approval",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"decision": "approve"}
    )
    assert res.status_code == 200
    ticket_data = res.json()["ticket"]
    assert ticket_data["status"] in ["Resolved", "Open", "AI Handled"]
    assert ticket_data["pendingApproval"] is None

    # Check order was refunded
    db.refresh(order)
    assert order.refunded_inr == 3500

def test_api_approval_endpoint_decline(client, admin_token, db):
    """POST /api/tickets/{id}/approval with 'decline' declines refund."""
    ticket = db.query(Ticket).filter(Ticket.id == "VN-3844").first()
    ticket.status = "Pending Approval"
    ticket.pending_approval_json = json.dumps({
        "id": "APR-TEST2",
        "actionType": "refund",
        "orderId": "#VN-2845",
        "customerId": "CUS-102",
        "amountInr": 4950,
        "reason": "Suspected abuse"
    })
    db.commit()

    res = client.post(
        f"/api/tickets/{ticket.id}/approval",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"decision": "decline"}
    )
    assert res.status_code == 200
    ticket_data = res.json()["ticket"]
    assert ticket_data["pendingApproval"] is None

def test_api_approve_suggested_reply(client, admin_token, db):
    """POST /api/tickets/{id}/approve-suggested sends suggested reply to customer."""
    ticket = db.query(Ticket).filter(Ticket.id == "VN-3842").first()
    ticket.ai_suggested_reply = "Hello Rohan, we verified your order #VN-2841 is packed and ready to ship."
    db.commit()

    res = client.post(
        f"/api/tickets/{ticket.id}/approve-suggested",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"editedBody": "Hello Rohan, your package is packed and will ship today!"}
    )
    assert res.status_code == 200
    ticket_data = res.json()["ticket"]
    assert ticket_data["aiSuggestedReply"] is None

    # Verify message was created
    msg = db.query(Message).filter(Message.ticket_id == ticket.id).order_by(Message.created_at.desc()).first()
    assert msg is not None
    assert "will ship today" in msg.body
