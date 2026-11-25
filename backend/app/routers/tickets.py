import uuid
import json
from datetime import datetime, timezone, timedelta
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.entities import (
    User, Customer, Ticket, Message, AgentTrace, AdminNotification, utc_now
)
from app.schemas.api_schemas import (
    CreateTicketRequest, ReplyTicketRequest, UpdateTicketRequest,
    RequestHumanRequest, RunAiRequest, ApproveSuggestedRequest,
    ApprovalDecisionRequest
)
from app.services.state_service import (
    build_state, serialize_ticket, serialize_message, serialize_notification
)
from app.services.realtime import manager
from app.routers.deps import require_auth, require_admin

router = APIRouter(prefix="/api/tickets", tags=["tickets"])

@router.get("")
def list_tickets(
    user: User = Depends(require_auth),
    db: Session = Depends(get_db)
):
    if user.role in ["admin", "agent"]:
        tickets = db.query(Ticket).order_by(Ticket.updated_at.desc()).all()
    else:
        email_lower = user.email.lower()
        cust_id = user.customer_id
        tickets = db.query(Ticket).filter(
            (Ticket.customer_id == cust_id) | (Ticket.customer_email.ilike(email_lower))
        ).order_by(Ticket.updated_at.desc()).all()

    return {
        "tickets": [serialize_ticket(t) for t in tickets]
    }

@router.post("")
async def create_ticket(
    payload: CreateTicketRequest,
    user: User = Depends(require_auth),
    db: Session = Depends(get_db)
):
    now = utc_now()
    ticket_id = f"VN-{uuid.uuid4().hex[:4].upper()}"
    msg_id = f"MSG-{uuid.uuid4().hex[:6].upper()}"

    customer_name = user.name
    customer_email = user.email
    customer_id = user.customer_id or f"CUS-{uuid.uuid4().hex[:6].upper()}"

    # Target SLA: 4 hours default for Open tickets
    sla_due = now + timedelta(hours=4)

    ticket = Ticket(
        id=ticket_id,
        subject=payload.subject.strip(),
        topic=payload.topic.strip() if payload.topic else "General Support",
        order_id=payload.orderId.strip() if payload.orderId else None,
        customer_id=customer_id,
        customer_name=customer_name,
        customer_email=customer_email,
        priority="P3",
        priority_label="Normal",
        status="Open",
        sla_due_at=sla_due,
        assigned_to="Priya S.",
        sentiment_score=50,
        sentiment_label="Neutral",
        sentiment_reason="Customer opened new support request.",
        human_requested=False,
        human_requested_reason=None,
        ai_paused_for_human=False,
        ai_suggested_reply=None,
        ai_suggested_confidence=None,
        ai_grounded_sources=0,
        pending_approval_json=None,
        created_at=now,
        updated_at=now
    )
    db.add(ticket)

    first_msg = Message(
        id=msg_id,
        ticket_id=ticket_id,
        role="customer",
        author_name=customer_name,
        body=payload.message.strip(),
        tool_chips_json=None,
        created_at=now
    )
    db.add(first_msg)
    db.commit()
    db.refresh(ticket)

    serialized_ticket = serialize_ticket(ticket)
    serialized_msg = serialize_message(first_msg)
    state = build_state(user, db)

    # Realtime notification
    await manager.broadcast_message_created(ticket_id, serialized_msg)
    await manager.broadcast_ticket_updated(ticket_id, serialized_ticket)

    return {
        "ticket": serialized_ticket,
        "state": state,
        "agentWarning": None
    }

@router.get("/{ticket_id}")
def get_ticket(
    ticket_id: str,
    user: User = Depends(require_auth),
    db: Session = Depends(get_db)
):
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    if user.role not in ["admin", "agent"]:
        if ticket.customer_email.lower() != user.email.lower() and ticket.customer_id != user.customer_id:
            raise HTTPException(status_code=403, detail="Access denied.")

    return {
        "ticket": serialize_ticket(ticket)
    }

@router.post("/{ticket_id}/reply")
async def reply_ticket(
    ticket_id: str,
    payload: ReplyTicketRequest,
    user: User = Depends(require_auth),
    db: Session = Depends(get_db)
):
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    if user.role not in ["admin", "agent"]:
        if ticket.customer_email.lower() != user.email.lower() and ticket.customer_id != user.customer_id:
            raise HTTPException(status_code=403, detail="Access denied.")

    now = utc_now()
    msg_id = f"MSG-{uuid.uuid4().hex[:6].upper()}"

    role = "admin" if user.role in ["admin", "agent"] else "customer"
    new_msg = Message(
        id=msg_id,
        ticket_id=ticket.id,
        role=role,
        author_name=user.name,
        body=payload.body.strip(),
        tool_chips_json=None,
        created_at=now
    )
    db.add(new_msg)

    ticket.updated_at = now
    if role == "admin" and ticket.status == "Open":
        ticket.status = "AI Handled"
    db.commit()
    db.refresh(ticket)

    serialized_ticket = serialize_ticket(ticket)
    serialized_msg = serialize_message(new_msg)
    state = build_state(user, db)

    await manager.broadcast_message_created(ticket.id, serialized_msg)
    await manager.broadcast_ticket_updated(ticket.id, serialized_ticket)

    return {
        "ticket": serialized_ticket,
        "state": state,
        "agentWarning": None
    }

@router.patch("/{ticket_id}")
async def update_ticket(
    ticket_id: str,
    payload: UpdateTicketRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    now = utc_now()
    if payload.status is not None:
        ticket.status = payload.status
    if payload.priority is not None:
        ticket.priority = payload.priority
        if payload.priority == "P1":
            ticket.priority_label = "Urgent"
        elif payload.priority == "P2":
            ticket.priority_label = "High"
        else:
            ticket.priority_label = "Normal"
    if payload.topic is not None:
        ticket.topic = payload.topic
    if payload.aiPausedForHuman is not None:
        ticket.ai_paused_for_human = payload.aiPausedForHuman
    if payload.assignedTo is not None:
        ticket.assigned_to = payload.assignedTo

    ticket.updated_at = now
    db.commit()
    db.refresh(ticket)

    serialized_ticket = serialize_ticket(ticket)
    state = build_state(user, db)

    await manager.broadcast_ticket_updated(ticket.id, serialized_ticket)

    return {
        "ticket": serialized_ticket,
        "state": state
    }

@router.post("/{ticket_id}/request-human")
async def request_human(
    ticket_id: str,
    payload: RequestHumanRequest,
    user: User = Depends(require_auth),
    db: Session = Depends(get_db)
):
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    if user.role not in ["admin", "agent"]:
        if ticket.customer_email.lower() != user.email.lower() and ticket.customer_id != user.customer_id:
            raise HTTPException(status_code=403, detail="Access denied.")

    now = utc_now()
    escalation_text = (
        payload.reason.strip()
        if payload.reason and payload.reason.strip()
        else "Customer indicated they were not satisfied with automated responses and requested human assistance."
    )

    ticket.human_requested = True
    ticket.human_requested_reason = escalation_text
    ticket.ai_paused_for_human = True
    ticket.status = "Human Requested"
    ticket.priority = "P1"
    ticket.priority_label = "Urgent"
    ticket.sentiment_score = min(ticket.sentiment_score if ticket.sentiment_score is not None else 20, 20)
    ticket.sentiment_label = "Critical"
    ticket.sentiment_reason = escalation_text
    ticket.updated_at = now

    # Add trace
    step_num = len(ticket.agent_traces) + 1
    trace = AgentTrace(
        id=f"TRC-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=ticket.id,
        step_number=step_num,
        tool_name="customer_requested_human",
        arguments_json=json.dumps({"reason": escalation_text}),
        result_json=json.dumps({"escalated": True, "assignedTo": ticket.assigned_to, "aiPausedForHuman": True}),
        status="completed",
        duration_ms=5,
        timestamp=now
    )
    db.add(trace)

    # Add AI acknowledgment message
    bot_msg = Message(
        id=f"MSG-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=ticket.id,
        role="gemini_agent",
        author_name="DeskPilot AI",
        body=f"I understand you'd like to speak with a person. I've escalated your conversation ({ticket.id}) with urgent priority to our human support specialist, {ticket.assigned_to}, and paused automated replies. Someone from our team will respond directly here shortly.",
        tool_chips_json=json.dumps([{"toolName": "request_human_assistance", "label": f"Assigned · {ticket.assigned_to}"}]),
        created_at=now
    )
    db.add(bot_msg)

    # Create admin notification
    notif = AdminNotification(
        id=f"NOTIF-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=ticket.id,
        customer_name=ticket.customer_name,
        severity="critical",
        title=f"Critical Escalation · {ticket.customer_name}",
        reason=escalation_text,
        sentiment_score=ticket.sentiment_score,
        read=False,
        created_at=now
    )
    db.add(notif)
    db.commit()
    db.refresh(ticket)

    serialized_ticket = serialize_ticket(ticket)
    serialized_msg = serialize_message(bot_msg)
    serialized_notif = serialize_notification(notif)
    state = build_state(user, db)

    await manager.broadcast_message_created(ticket.id, serialized_msg)
    await manager.broadcast_ticket_updated(ticket.id, serialized_ticket)
    await manager.broadcast_urgent_notification(serialized_notif)

    return {
        "ticket": serialized_ticket,
        "state": state
    }

# ====== AI-DEPENDENT ENDPOINTS (STUBBED FOR LOOP 1) ======

@router.post("/{ticket_id}/run-ai")
def run_ai_stub(
    ticket_id: str,
    payload: RunAiRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    return {
        "ticket": serialize_ticket(ticket),
        "state": build_state(user, db),
        "agentWarning": "AI not connected yet"
    }

@router.post("/{ticket_id}/approve-suggested")
async def approve_suggested_stub(
    ticket_id: str,
    payload: ApproveSuggestedRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    body_to_send = (payload.editedBody or ticket.ai_suggested_reply or "").strip()
    if not body_to_send:
        raise HTTPException(status_code=400, detail="No reply text to send.")

    now = utc_now()
    new_msg = Message(
        id=f"MSG-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=ticket.id,
        role="gemini_agent",
        author_name="DeskPilot AI (Approved)",
        body=body_to_send,
        tool_chips_json=None,
        created_at=now
    )
    db.add(new_msg)
    ticket.ai_suggested_reply = None
    ticket.updated_at = now
    if ticket.status == "Open":
        ticket.status = "AI Handled"
    db.commit()
    db.refresh(ticket)

    serialized_ticket = serialize_ticket(ticket)
    serialized_msg = serialize_message(new_msg)
    state = build_state(user, db)

    await manager.broadcast_message_created(ticket.id, serialized_msg)
    await manager.broadcast_ticket_updated(ticket.id, serialized_ticket)

    return {
        "ticket": serialized_ticket,
        "state": state
    }

@router.post("/{ticket_id}/approval")
def approval_decision_stub(
    ticket_id: str,
    payload: ApprovalDecisionRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    ticket.pending_approval_json = None
    ticket.updated_at = utc_now()
    db.commit()
    db.refresh(ticket)

    return {
        "ticket": serialize_ticket(ticket),
        "state": build_state(user, db)
    }

@router.post("/{ticket_id}/analyze-sentiment")
def analyze_sentiment_stub(
    ticket_id: str,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    return {
        "ticket": serialize_ticket(ticket),
        "state": build_state(user, db),
        "agentWarning": "AI not connected yet"
    }

@router.post("/auto-triage")
def auto_triage_stub(
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    return {
        "processedCount": 0,
        "state": build_state(user, db),
        "agentWarning": "AI not connected yet"
    }
