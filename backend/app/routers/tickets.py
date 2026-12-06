import asyncio
import uuid
import json
import logging
from datetime import datetime, timezone, timedelta
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session
from app.config import settings
from app.database import get_db
from app.models.entities import (
    User, Customer, OrderRecord, Ticket, Message, AgentTrace, AdminNotification, TicketEvent, utc_now
)
from app.schemas.api_schemas import (
    CreateTicketRequest, ReplyTicketRequest, UpdateTicketRequest,
    RequestHumanRequest, RunAiRequest, ApproveSuggestedRequest,
    ApprovalDecisionRequest, SubmitCsatRequest
)
from app.services.state_service import (
    build_state, serialize_ticket, serialize_message, serialize_notification, serialize_ticket_event
)
from app.services.realtime import manager
from app.services.rate_limit import rate_limiter, client_ip
from app.services.agent.agent import run_deskpilot_agent, run_ticket_ai_async
from app.services.copilot import generate_suggestion_async
from app.services.sla import calculate_sla_due_at, recalculate_ticket_sla
from app.services.triage import evaluate_and_triage_ticket
from app.services.routing import route_ticket_to_human
from app.routers.deps import require_auth, require_admin

logger = logging.getLogger("deskpilot.routers.tickets")

router = APIRouter(prefix="/api/tickets", tags=["tickets"])

@router.get("")
def list_tickets(
    user: User = Depends(require_auth),
    db: Session = Depends(get_db)
):
    if user.role in ["admin", "agent"]:
        tickets = (
            db.query(Ticket)
            .filter(Ticket.is_historical == False)
            .order_by(Ticket.updated_at.desc())
            .all()
        )
    else:
        email_lower = user.email.lower()
        cust_id = user.customer_id
        tickets = db.query(Ticket).filter(
            Ticket.is_historical == False,
            (Ticket.customer_id == cust_id) | (Ticket.customer_email.ilike(email_lower))
        ).order_by(Ticket.updated_at.desc()).all()

    return {
        "tickets": [serialize_ticket(t) for t in tickets]
    }

@router.post("")
async def create_ticket(
    payload: CreateTicketRequest,
    request: Request,
    user: User = Depends(require_auth),
    db: Session = Depends(get_db)
):
    rate_limiter.check(f"chat:{user.id}:{client_ip(request)}", max_requests=40, window_seconds=60)
    now = utc_now()
    ticket_id = f"VN-{uuid.uuid4().hex[:4].upper()}"
    msg_id = f"MSG-{uuid.uuid4().hex[:6].upper()}"

    customer_name = user.name
    customer_email = user.email
    customer_id = user.customer_id or f"CUS-{uuid.uuid4().hex[:6].upper()}"

    # Target SLA: 24 hours (P3) default
    sla_due = calculate_sla_due_at(now, "P3")

    ticket = Ticket(
        id=ticket_id,
        subject=payload.subject.strip(),
        topic=payload.topic.strip() if payload.topic else "General",
        order_id=payload.orderId.strip() if payload.orderId else None,
        customer_id=customer_id,
        customer_name=customer_name,
        customer_email=customer_email,
        priority="P3",
        priority_label="Normal",
        status="Open",
        sla_due_at=sla_due,
        assigned_to="DeskPilot AI",
        topic_locked=bool(payload.topic and payload.topic.strip()),
        priority_locked=False,
        triage_summary=None,
        sla_warning_sent=False,
        sla_breached_sent=False,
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

    created_evt = TicketEvent(
        id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=ticket_id,
        event_type="created",
        reason=f"Customer created ticket: {ticket.subject}",
        actor="customer",
        created_at=now
    )
    db.add(created_evt)

    db.commit()
    db.refresh(ticket)

    serialized_msg = serialize_message(first_msg)
    await manager.broadcast_message_created(
        ticket_id,
        serialized_msg,
        customer_id=ticket.customer_id,
        customer_email=ticket.customer_email,
    )

    # Automatic Triage on ticket creation (failure tolerant)
    try:
        cust = db.query(Customer).filter(Customer.id == ticket.customer_id).first()
        evaluate_and_triage_ticket(ticket, cust, db, trigger="create")
    except Exception as te:
        logger.warning(f"Initial triage failed for ticket {ticket.id}: {te}")

    # Autonomous Conversation Brain or Copilot Suggestion (Review Mode)
    try:
        await run_ticket_ai_async(ticket.id)
        db.expire_all()
        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first() or ticket
    except Exception as e:
        logger.error(f"Error running agent on new ticket {ticket.id}: {e}", exc_info=True)

    serialized_ticket = serialize_ticket(ticket)
    await manager.broadcast_ticket_updated(
        ticket_id,
        serialized_ticket,
        customer_id=ticket.customer_id,
        customer_email=ticket.customer_email,
    )

    state = build_state(user, db)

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
    request: Request,
    user: User = Depends(require_auth),
    db: Session = Depends(get_db)
):
    rate_limiter.check(f"chat:{user.id}:{client_ip(request)}", max_requests=60, window_seconds=60)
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
    if role == "admin":
        # Clear any pending copilot suggestion when the human agent sends a reply
        ticket.ai_suggested_reply = None
        ticket.ai_suggested_confidence = None
        ticket.ai_grounded_sources = 0
        ticket.ai_suggested_citations_json = None
        if ticket.status == "Open" and not ticket.ai_paused_for_human and not ticket.human_requested:
            ticket.status = "AI Handled"
    elif role == "customer":
        # Clear stale suggestion when a newer customer message arrives
        ticket.ai_suggested_reply = None
        ticket.ai_suggested_confidence = None
        ticket.ai_grounded_sources = 0
        ticket.ai_suggested_citations_json = None
        if ticket.status == "Resolved":
            ticket.status = "Open"
            ticket.resolved_at = None
            ticket.resolved_by = None

    db.commit()
    db.refresh(ticket)

    serialized_msg = serialize_message(new_msg)
    await manager.broadcast_message_created(
        ticket.id,
        serialized_msg,
        customer_id=ticket.customer_id,
        customer_email=ticket.customer_email,
    )

    # If customer replied, re-evaluate sentiment and trigger AI or Copilot suggestion
    if role == "customer":
        try:
            cust = db.query(Customer).filter(Customer.id == ticket.customer_id).first()
            evaluate_and_triage_ticket(ticket, cust, db, trigger="customer_reply")
        except Exception as te:
            logger.warning(f"Sentiment re-evaluation failed on reply for ticket {ticket.id}: {te}")

        try:
            await run_ticket_ai_async(ticket.id)
            db.expire_all()
            ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first() or ticket
        except Exception as e:
            logger.error(f"Error running agent on reply for ticket {ticket.id}: {e}", exc_info=True)

    serialized_ticket = serialize_ticket(ticket)
    await manager.broadcast_ticket_updated(
        ticket.id,
        serialized_ticket,
        customer_id=ticket.customer_id,
        customer_email=ticket.customer_email,
    )

    state = build_state(user, db)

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
        if payload.status == "Resolved":
            ticket.resolved_at = ticket.resolved_at or now
            ticket.resolved_by = "human"
            evt = TicketEvent(
                id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
                ticket_id=ticket.id,
                event_type="resolved",
                reason="Ticket marked resolved by agent",
                actor=user.name,
                created_at=now
            )
            db.add(evt)
        else:
            ticket.resolved_at = None
            ticket.resolved_by = None
            if payload.status in ["Human Requested", "Pending Approval"]:
                route_ticket_to_human(ticket, db, reason=f"Status set to {payload.status}", actor=user.name)

    if payload.priority is not None:
        ticket.priority = payload.priority
        ticket.priority_locked = True
        ticket.priority_label = "Urgent" if payload.priority == "P1" else ("High" if payload.priority == "P2" else "Normal")
        recalculate_ticket_sla(ticket)
        evt = TicketEvent(
            id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
            ticket_id=ticket.id,
            event_type="triaged",
            reason=f"Manual priority set to {payload.priority} (locked)",
            actor=user.name,
            created_at=now
        )
        db.add(evt)

    if payload.topic is not None:
        ticket.topic = payload.topic
        ticket.topic_locked = True
        evt = TicketEvent(
            id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
            ticket_id=ticket.id,
            event_type="triaged",
            reason=f"Manual topic set to {payload.topic} (locked)",
            actor=user.name,
            created_at=now
        )
        db.add(evt)

    if payload.aiPausedForHuman is not None:
        if payload.aiPausedForHuman is True:
            ticket.ai_paused_for_human = True
            if payload.assignedTo is None:
                ticket.assigned_to = user.name
            db.add(TicketEvent(
                id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
                ticket_id=ticket.id,
                event_type="takeover",
                reason=f"Human takeover by {user.name}; automated AI replies paused.",
                actor=user.name,
                created_at=now
            ))
        else:
            ticket.ai_paused_for_human = False
            ticket.human_requested = False
            if ticket.status == "Human Requested" and payload.status is None:
                ticket.status = "Open"
            # Preserve current assigned_to on handback unless explicitly changed
            db.add(TicketEvent(
                id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
                ticket_id=ticket.id,
                event_type="handback",
                reason=f"Handed back to DeskPilot AI by {user.name}; assignment retained ({ticket.assigned_to}).",
                actor=user.name,
                created_at=now
            ))

    if payload.assignedTo is not None:
        ticket.assigned_to = payload.assignedTo

    ticket.updated_at = now
    db.commit()
    db.refresh(ticket)

    serialized_ticket = serialize_ticket(ticket)
    state = build_state(user, db)

    await manager.broadcast_ticket_updated(
        ticket.id,
        serialized_ticket,
        customer_id=ticket.customer_id,
        customer_email=ticket.customer_email,
    )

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
    recalculate_ticket_sla(ticket)
    ticket.sentiment_score = min(ticket.sentiment_score if ticket.sentiment_score is not None else 20, 20)
    ticket.sentiment_label = "Critical"
    ticket.sentiment_reason = escalation_text
    ticket.updated_at = now

    route_ticket_to_human(ticket, db, reason=escalation_text, actor="customer")

    evt = TicketEvent(
        id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=ticket.id,
        event_type="escalated",
        reason=escalation_text,
        actor="customer",
        created_at=now
    )
    db.add(evt)

    # Add trace
    step_num = len(ticket.agent_traces) + 1 if ticket.agent_traces else 1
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

    serialized_msg = serialize_message(bot_msg)
    serialized_notif = serialize_notification(notif)

    await manager.broadcast_message_created(
        ticket.id,
        serialized_msg,
        customer_id=ticket.customer_id,
        customer_email=ticket.customer_email,
    )
    await manager.broadcast_urgent_notification(serialized_notif)

    # Trigger 2(c): Generate copilot suggestion immediately on escalation to human
    try:
        await generate_suggestion_async(ticket.id, broadcast=True)
        db.expire_all()
        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first() or ticket
    except Exception as ce:
        logger.warning(f"Copilot suggestion on escalation failed for {ticket.id}: {ce}")

    serialized_ticket = serialize_ticket(ticket)
    await manager.broadcast_ticket_updated(
        ticket.id,
        serialized_ticket,
        customer_id=ticket.customer_id,
        customer_email=ticket.customer_email,
    )
    state = build_state(user, db)

    return {
        "ticket": serialized_ticket,
        "state": state
    }

@router.post("/{ticket_id}/run-ai")
async def run_ai(
    ticket_id: str,
    payload: RunAiRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """Admin triggers Gemini agent on ticket (modes: auto, draft, send)."""
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    mode = payload.mode or "auto"
    options = {
        "forceSend": mode == "send",
        "draftOnly": mode == "draft"
    }

    try:
        updated_ticket = await run_ticket_ai_async(ticket_id, options=options)
        db.expire_all()
        updated_ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first() or ticket
    except Exception as e:
        logger.error(f"Error in run_ai on ticket {ticket_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"AI agent error: {str(e)}")

    return {
        "ticket": serialize_ticket(updated_ticket),
        "state": build_state(user, db),
        "agentWarning": None
    }

@router.post("/{ticket_id}/approve-suggested")
async def approve_suggested(
    ticket_id: str,
    payload: ApproveSuggestedRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    if payload.editedBody is not None:
        body_to_send = payload.editedBody.strip()
    else:
        body_to_send = (ticket.ai_suggested_reply or "").strip()

    if not body_to_send:
        raise HTTPException(status_code=400, detail="No reply text to send.")

    now = utc_now()
    new_msg = Message(
        id=f"MSG-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=ticket.id,
        role="admin",
        author_name=user.name,
        body=body_to_send,
        tool_chips_json=None,
        created_at=now
    )
    db.add(new_msg)
    ticket.ai_suggested_reply = None
    ticket.ai_suggested_confidence = None
    ticket.ai_grounded_sources = 0
    ticket.ai_suggested_citations_json = None
    ticket.updated_at = now
    if ticket.status == "Open" and not ticket.ai_paused_for_human and not ticket.human_requested:
        ticket.status = "AI Handled"
    db.commit()
    db.refresh(ticket)

    serialized_ticket = serialize_ticket(ticket)
    serialized_msg = serialize_message(new_msg)
    state = build_state(user, db)

    await manager.broadcast_message_created(
        ticket.id,
        serialized_msg,
        customer_id=ticket.customer_id,
        customer_email=ticket.customer_email,
    )
    await manager.broadcast_ticket_updated(
        ticket.id,
        serialized_ticket,
        customer_id=ticket.customer_id,
        customer_email=ticket.customer_email,
    )

    return {
        "ticket": serialized_ticket,
        "state": state
    }

@router.post("/{ticket_id}/approval")
async def approval_decision(
    ticket_id: str,
    payload: ApprovalDecisionRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    Admin approves or declines pending high-value refund or action.
    Re-validates everything in code before executing state change.
    """
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    if not ticket.pending_approval_json:
        raise HTTPException(status_code=404, detail="No pending approval found for this ticket.")

    try:
        approval = json.loads(ticket.pending_approval_json)
    except Exception:
        raise HTTPException(status_code=400, detail="Corrupted pending approval payload.")

    now = utc_now()
    decision = payload.decision.lower()

    if decision == "approve":
        order_id = approval.get("orderId")
        amount = int(approval.get("amountInr", 0))

        # Re-validate EVERYTHING in code
        order = db.query(OrderRecord).filter(OrderRecord.id == order_id).first()
        if not order:
            raise HTTPException(status_code=400, detail=f"Referenced order {order_id} no longer exists.")

        if order.customer_id != ticket.customer_id:
            raise HTTPException(status_code=400, detail="Security violation: Order does not match ticket customer.")

        already_refunded = order.refunded_inr or 0
        remaining = order.total_inr - already_refunded

        if remaining <= 0 or order.payment_status == "Refunded":
            raise HTTPException(status_code=400, detail=f"Order {order_id} has already been refunded.")

        if amount > remaining or amount <= 0:
            raise HTTPException(status_code=400, detail=f"Invalid approval refund amount ₹{amount} (remaining: ₹{remaining}).")

        if settings.DRY_RUN:
            logger.info("[SIMULATED] Admin approval refund ticket=%s order=%s amount=%s", ticket.id, order.id, amount)
            return {
                "simulated": True,
                "ticket": serialize_ticket(ticket),
                "order": {"id": order.id, "paymentStatus": order.payment_status, "refundedInr": order.refunded_inr},
                "state": build_state(user, db),
                "message": f"[SIMULATED] Would approve ₹{amount:,} refund for {order.id}. No database write executed.",
            }

        # Execute refund state changes
        order.payment_status = "Refunded"
        order.order_status = "Refunded"
        order.refunded_inr = already_refunded + amount
        order.refunded_at = now
        order.refund_reason = approval.get("reason", "Approved by human administrator")

        # Add customer-visible confirmation message
        approval_msg = Message(
            id=f"MSG-{uuid.uuid4().hex[:6].upper()}",
            ticket_id=ticket.id,
            role="admin",
            author_name=f"{user.name} (Approved)",
            body=f"Approved your ₹{amount:,} refund for {order.id}. It will reflect in your account within 3–5 business days.",
            tool_chips_json=json.dumps([{"toolName": "approval", "label": f"Approved refund ₹{amount}"}]),
            created_at=now
        )
        db.add(approval_msg)

        ticket.pending_approval_json = None
        ticket.status = "Resolved"
        ticket.resolved_at = ticket.resolved_at or now
        ticket.resolved_by = "human"
        ticket.updated_at = now
        db.add(TicketEvent(
            id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
            ticket_id=ticket.id,
            event_type="resolved",
            reason=f"Supervisor approved ₹{amount} refund for {order.id}.",
            actor=user.name,
            created_at=now,
        ))

        db.commit()
        db.refresh(ticket)

        serialized_msg = serialize_message(approval_msg)
        serialized_ticket = serialize_ticket(ticket)

        await manager.broadcast_message_created(
            ticket.id,
            serialized_msg,
            customer_id=ticket.customer_id,
            customer_email=ticket.customer_email,
        )
        await manager.broadcast_ticket_updated(
            ticket.id,
            serialized_ticket,
            customer_id=ticket.customer_id,
            customer_email=ticket.customer_email,
        )

    elif decision == "decline":
        order_id = approval.get("orderId")

        decline_msg = Message(
            id=f"MSG-{uuid.uuid4().hex[:6].upper()}",
            ticket_id=ticket.id,
            role="admin",
            author_name=f"{user.name} (Specialist)",
            body=f"We reviewed your refund request for {order_id} and cannot approve a direct payout under our current policy, though we can offer an instant size exchange or store credit.",
            tool_chips_json=json.dumps([{"toolName": "approval", "label": "Refund declined"}]),
            created_at=now
        )
        db.add(decline_msg)

        ticket.pending_approval_json = None
        ticket.status = "Open"
        ticket.updated_at = now

        db.commit()
        db.refresh(ticket)

        serialized_msg = serialize_message(decline_msg)
        serialized_ticket = serialize_ticket(ticket)

        await manager.broadcast_message_created(
            ticket.id,
            serialized_msg,
            customer_id=ticket.customer_id,
            customer_email=ticket.customer_email,
        )
        await manager.broadcast_ticket_updated(
            ticket.id,
            serialized_ticket,
            customer_id=ticket.customer_id,
            customer_email=ticket.customer_email,
        )

    else:
        raise HTTPException(status_code=400, detail="Invalid decision value. Must be 'approve' or 'decline'.")

    state = build_state(user, db)
    return {
        "ticket": serialized_ticket,
        "state": state
    }

@router.post("/{ticket_id}/analyze-sentiment")
def analyze_sentiment(
    ticket_id: str,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    cust = db.query(Customer).filter(Customer.id == ticket.customer_id).first()
    evaluate_and_triage_ticket(ticket, cust, db, trigger="manual_sentiment")

    return {
        "ticket": serialize_ticket(ticket),
        "state": build_state(user, db)
    }

@router.post("/auto-triage")
async def auto_triage_all_tickets(
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    Auto-triage all open or untriaged tickets with concurrency limit 3.
    Skips locked fields and applies hybrid floors.
    """
    tickets = db.query(Ticket).filter(
        Ticket.status != "Resolved",
        Ticket.is_historical == False,
    ).all()
    ticket_ids = [t.id for t in tickets]
    sem = asyncio.Semaphore(3)
    processed_count = 0

    def _triage_one_isolated(tid: str):
        from app.database import SessionLocal
        w_db = SessionLocal()
        try:
            tk = w_db.query(Ticket).filter(Ticket.id == tid).first()
            if not tk:
                return
            cust = w_db.query(Customer).filter(Customer.id == tk.customer_id).first()
            evaluate_and_triage_ticket(tk, cust, w_db, trigger="batch_auto_triage")
        finally:
            w_db.close()

    async def triage_worker(tid: str):
        nonlocal processed_count
        async with sem:
            loop = asyncio.get_running_loop()
            try:
                await loop.run_in_executor(None, _triage_one_isolated, tid)
                processed_count += 1
            except Exception as e:
                logger.error(f"Error triaging ticket {tid} in batch: {e}")

    if ticket_ids:
        await asyncio.gather(*(triage_worker(tid) for tid in ticket_ids), return_exceptions=True)
        db.expire_all()

    return {
        "processedCount": processed_count,
        "state": build_state(user, db)
    }

@router.get("/{ticket_id}/events")
def get_ticket_events(
    ticket_id: str,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    events = db.query(TicketEvent).filter(TicketEvent.ticket_id == ticket_id).order_by(TicketEvent.created_at.asc()).all()
    return {
        "events": [serialize_ticket_event(e) for e in events]
    }


@router.post("/{ticket_id}/csat")
async def submit_ticket_csat(
    ticket_id: str,
    payload: SubmitCsatRequest,
    user: User = Depends(require_auth),
    db: Session = Depends(get_db)
):
    """Customer submits a 1-5 CSAT rating once on their own Resolved ticket."""
    if user.role != "customer":
        raise HTTPException(status_code=403, detail="Only customers may submit CSAT ratings.")

    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found.")

    if ticket.customer_email.lower() != user.email.lower() and ticket.customer_id != user.customer_id:
        raise HTTPException(status_code=403, detail="You may only rate your own support ticket.")

    if ticket.status != "Resolved":
        raise HTTPException(status_code=400, detail="CSAT ratings can only be submitted on Resolved tickets.")

    if ticket.csat_score is not None:
        raise HTTPException(status_code=409, detail="CSAT rating has already been submitted for this ticket.")

    now = utc_now()
    ticket.csat_score = int(payload.score)
    ticket.csat_comment = payload.comment.strip() if payload.comment and payload.comment.strip() else None
    ticket.csat_at = now
    ticket.updated_at = now
    db.add(TicketEvent(
        id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=ticket.id,
        event_type="csat_submitted",
        reason=f"Customer rated {ticket.csat_score}/5" + (f": {ticket.csat_comment}" if ticket.csat_comment else ""),
        actor=user.name,
        created_at=now,
    ))
    db.commit()
    db.refresh(ticket)

    serialized_ticket = serialize_ticket(ticket)
    await manager.broadcast_ticket_updated(
        ticket.id,
        serialized_ticket,
        customer_id=ticket.customer_id,
        customer_email=ticket.customer_email,
    )
    return {
        "ticket": serialized_ticket,
        "state": build_state(user, db),
    }
