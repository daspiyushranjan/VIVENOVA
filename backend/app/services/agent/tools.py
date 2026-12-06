import os
import re
import json
import uuid
import time
import random
import logging
from typing import Dict, Any, Optional, Tuple, List
from dataclasses import dataclass, field
from sqlalchemy.orm import Session

from app.config import settings
from app.models.entities import (
    Ticket, Customer, OrderRecord, KnowledgeArticle, CompanyPolicy,
    AgentTrace, AdminNotification, AgentPolicyConfig, TicketEvent, utc_now
)
from app.services.state_service import serialize_customer, serialize_order, serialize_ticket, serialize_notification
from app.services.realtime import manager, safe_broadcast
from app.services.agent.policy_rules import validate_refund_eligibility
from app.services.agent.action_authorizer import authorize_proposed_action
from app.services.kb_gaps import log_knowledge_gap
from app.utils.pii_redactor import redact_structure
from app.rag.retriever import retrieve_detailed

logger = logging.getLogger("deskpilot.agent.tools")

@dataclass
class ToolContext:
    db: Session
    ticket_id: str
    customer_id: str
    customer: Optional[Customer]
    ticket: Optional[Ticket]
    policy_config: AgentPolicyConfig
    escalated_by_tool: bool = False
    retrieved_sources: List[Dict[str, Any]] = field(default_factory=list)


def _record_policy_citation_source(context: ToolContext, citation_str: str):
    """Records a deterministic policy citation returned by policy_rules into retrieved_sources."""
    if not citation_str:
        return
    clean = citation_str.strip("[] ")
    parts = [p.strip() for p in clean.split(",")]
    file_name = parts[0] if parts else clean
    page_num = 1
    if len(parts) > 1:
        m = re.search(r"(\d+)", parts[1])
        if m:
            page_num = int(m.group(1))
    context.retrieved_sources.append({
        "fileName": file_name,
        "title": file_name.replace(".pdf", "").replace("_", " "),
        "pageNumber": page_num,
    })

def _normalize_order_id(order_id: Optional[str]) -> str:
    if not order_id:
        return ""
    clean = order_id.strip().upper()
    if clean.startswith("VN-"):
        return f"#{clean}"
    if not clean.startswith("#"):
        return f"#{clean}"
    return clean

def lookup_customer_profile(context: ToolContext, **kwargs) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """Retrieve trusted customer profile and recent orders for the ticket's customer."""
    customer = context.customer
    if not customer:
        customer = context.db.query(Customer).filter(Customer.id == context.customer_id).first()
    if not customer:
        return {"found": False, "message": "Customer profile not found."}, "completed", None

    orders = context.db.query(OrderRecord).filter(OrderRecord.customer_id == customer.id).all()
    serialized_customer = serialize_customer(customer)
    serialized_orders = [serialize_order(o) for o in orders]

    return {
        "found": True,
        "customer": serialized_customer,
        "recentOrders": serialized_orders
    }, "completed", {"toolName": "lookup_customer_profile", "label": f"Profile · {customer.name}"}

def lookup_order(context: ToolContext, orderId: Optional[str] = None, **kwargs) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """Look up an order by ID, enforcing that it belongs to the authenticated ticket customer."""
    norm_id = _normalize_order_id(orderId or (context.ticket.order_id if context.ticket else None))

    if norm_id:
        order = context.db.query(OrderRecord).filter(OrderRecord.id == norm_id).first()
        if not order:
            return {"found": False, "message": f"Order {norm_id} not found."}, "completed", None

        # Guardrail: Customer isolation
        if order.customer_id != context.customer_id:
            logger.warning(f"Security: customer {context.customer_id} attempted to lookup foreign order {norm_id}")
            return {"found": False, "message": f"Order {norm_id} not found."}, "blocked", None

        all_cust_orders = context.db.query(OrderRecord).filter(OrderRecord.customer_id == order.customer_id).all()
        return {
            "found": True,
            "order": serialize_order(order),
            "allCustomerOrders": [serialize_order(o) for o in all_cust_orders]
        }, "completed", {"toolName": "lookup_order", "label": f"Order lookup · {order.id}"}

    # If no specific order ID, return all orders for this customer
    orders = context.db.query(OrderRecord).filter(OrderRecord.customer_id == context.customer_id).all()
    return {
        "found": len(orders) > 0,
        "orders": [serialize_order(o) for o in orders]
    }, "completed", {"toolName": "lookup_order", "label": f"Orders list · {len(orders)} orders"}

def list_customer_orders(context: ToolContext, **kwargs) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """List all orders belonging to the ticket's customer."""
    orders = context.db.query(OrderRecord).filter(OrderRecord.customer_id == context.customer_id).all()
    return {
        "found": len(orders) > 0,
        "orders": [serialize_order(o) for o in orders]
    }, "completed", {"toolName": "list_customer_orders", "label": f"Orders list ({len(orders)})"}

def search_store_policy(context: ToolContext, query: str, **kwargs) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """Semantic policy search across knowledge base and active policies."""
    res = retrieve_detailed(query, k=4)
    citations = res.get("citations", [])
    
    formatted_citations = [
        {
            "articleId": c.article_id,
            "title": c.title,
            "fileName": c.title if c.file_name == "manual" else c.file_name,
            "pageNumber": c.page_number,
            "section": c.section,
            "snippet": c.snippet,
            "score": c.score
        }
        for c in citations
    ]
    context.retrieved_sources.extend(formatted_citations)

    if res.get("answerable") is False:
        log_knowledge_gap(
            question=query,
            normalized_question=res.get("normalized_query") or query,
            language=res.get("detected_language") or "english",
            ticket_id=context.ticket_id,
            db=context.db,
        )

    return {
        "query": query,
        "answerable": res.get("answerable", True),
        "confidence": res.get("top_score", 0.0),
        "citations": formatted_citations
    }, "completed", {"toolName": "search_store_policy", "label": f"Policy search · {query[:25]}"}

def read_policy_pdf(context: ToolContext, articleId: str, question: Optional[str] = None, **kwargs) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """Inspect full extracted text or specific clause of an ingested PDF policy article."""
    art_clean = articleId.strip().upper()
    art = context.db.query(KnowledgeArticle).filter(KnowledgeArticle.id == art_clean).first()
    if not art:
        # Try matching by title or partial id
        art = context.db.query(KnowledgeArticle).filter(KnowledgeArticle.title.ilike(f"%{articleId}%")).first()
    if not art:
        return {"found": False, "error": f"Policy article {articleId} not found."}, "failed", None

    # Record pages present in the read PDF so citation validator permits citing them
    page_nums = [int(p) for p in re.findall(r"---\s*Page\s*(\d+)\s*---", art.content or "")] or [1]
    for p in page_nums:
        context.retrieved_sources.append({
            "articleId": art.id,
            "title": art.title,
            "fileName": art.pdf_file_name or art.title,
            "pageNumber": p,
        })

    return {
        "found": True,
        "articleId": art.id,
        "title": art.title,
        "category": art.category,
        "pdfFileName": art.pdf_file_name,
        "answerFromPdf": art.content[:2000]
    }, "completed", {"toolName": "read_policy_pdf", "label": f"PDF read · {art.pdf_file_name or art.id}"}

def sync_pending_payment(context: ToolContext, orderId: str, **kwargs) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """Resolve gateway payment sync delay for an order stuck in pending sync."""
    auth = authorize_proposed_action(
        db=context.db,
        ticket_id=context.ticket_id,
        customer_id=context.customer_id,
        action_type="sync_payment",
        args={"orderId": orderId},
    )
    if not auth["authorized"]:
        if auth.get("escalated"):
            context.escalated_by_tool = True
        return {"executed": False, "error": auth.get("reason", "Action blocked.")}, auth["status"], None

    order = auth["order"]
    if settings.DRY_RUN:
        logger.info("[SIMULATED] sync_pending_payment for order %s ticket %s", order.id, context.ticket_id)
        return {
            "executed": True,
            "simulated": True,
            "orderId": order.id,
            "paymentStatus": "Paid",
            "orderStatus": "Confirmed",
        }, "completed", {"toolName": "sync_pending_payment", "label": f"[SIMULATED] Payment synced · {order.id}"}

    order.payment_status = "Paid"
    if order.order_status in ["Payment Pending", "Confirmed"]:
        order.order_status = "Confirmed"

    context.db.commit()
    context.db.refresh(order)

    return {
        "executed": True,
        "orderId": order.id,
        "paymentStatus": order.payment_status,
        "orderStatus": order.order_status
    }, "completed", {"toolName": "sync_pending_payment", "label": f"Payment synced · {order.id}"}

def issue_order_refund(
    context: ToolContext,
    orderId: str,
    amountInr: float,
    reason: str = "",
    reasonCode: Optional[str] = None,
    reason_code: Optional[str] = None,
    **kwargs
) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """
    Issue an order refund in INR routed strictly through action_authorizer.
    Never executes unless deterministic eligibility, ownership, balance, injection,
    and threshold checks pass. Respects DRY_RUN mode.
    """
    effective_code = reasonCode or reason_code
    auth = authorize_proposed_action(
        db=context.db,
        ticket_id=context.ticket_id,
        customer_id=context.customer_id,
        action_type="refund",
        args={
            "orderId": orderId,
            "amountInr": amountInr,
            "reason": reason,
            "reasonCode": effective_code,
        },
    )
    if auth.get("policyCitation"):
        _record_policy_citation_source(context, auth["policyCitation"])
    elif auth.get("eligibility", {}).get("citation"):
        _record_policy_citation_source(context, auth["eligibility"]["citation"])

    if auth["status"] in ("blocked", "failed"):
        if auth.get("escalated"):
            context.escalated_by_tool = True
        return {
            "status": auth["status"],
            "executed": False,
            "reasonCode": auth.get("reasonCode"),
            "policyCitation": auth.get("policyCitation"),
            "reason": auth.get("reason"),
            "error": auth.get("reason"),
            "allowedAlternative": auth.get("allowedAlternative"),
        }, auth["status"], None

    order = auth["order"]
    amount = int(auth["amountInr"])
    eligibility = auth["eligibility"]
    already_refunded = order.refunded_inr or 0

    if auth["status"] == "pending_approval":
        limit_inr = auth["limitInr"]
        approval_id = f"APR-{uuid.uuid4().hex[:6].upper()}"
        if settings.DRY_RUN:
            logger.info("[SIMULATED] Refund approval queued order=%s amount=%s", order.id, amount)
            return {
                "status": "pending_approval",
                "simulated": True,
                "executed": False,
                "requiresApproval": True,
                "approvalId": approval_id,
                "limitInr": limit_inr,
                "amountInr": amount,
                "reasonCode": eligibility["reason_code"],
                "policyCitation": eligibility["citation"],
                "message": f"[SIMULATED] ₹{amount} exceeds automated refund limit of ₹{limit_inr}. Queued for human supervisor approval."
            }, "completed", {"toolName": "issue_order_refund", "label": f"[SIMULATED] Approval queued · {order.id}"}

        approval_data = {
            "id": approval_id,
            "actionType": "refund",
            "orderId": order.id,
            "customerId": order.customer_id,
            "amountInr": amount,
            "reasonCode": eligibility["reason_code"],
            "reason": reason or eligibility["reason"],
            "proposedAt": utc_now().isoformat()
        }

        if context.ticket:
            context.ticket.pending_approval_json = json.dumps(approval_data)
            context.ticket.status = "Pending Approval"
            context.ticket.updated_at = utc_now()

            notif_id = f"NOTIF-{uuid.uuid4().hex[:6].upper()}"
            notif = AdminNotification(
                id=notif_id,
                ticket_id=context.ticket.id,
                customer_name=context.customer.name if context.customer else "Customer",
                severity="urgent",
                title=f"High-Value Refund Pending Approval: ₹{amount}",
                reason=f"Order {order.id}: {reason or eligibility['reason']} (Limit: ₹{limit_inr})",
                sentiment_score=context.ticket.sentiment_score,
                read=False,
                created_at=utc_now()
            )
            context.db.add(notif)
            context.db.commit()
            safe_broadcast(manager.broadcast_urgent_notification(serialize_notification(notif)))

        return {
            "status": "pending_approval",
            "executed": False,
            "requiresApproval": True,
            "approvalId": approval_id,
            "limitInr": limit_inr,
            "amountInr": amount,
            "reasonCode": eligibility["reason_code"],
            "policyCitation": eligibility["citation"],
            "message": f"₹{amount} exceeds automated refund limit of ₹{limit_inr}. Queued for human supervisor approval."
        }, "completed", {"toolName": "issue_order_refund", "label": f"Approval queued · {order.id}"}

    # Authorized execution (check DRY_RUN)
    if settings.DRY_RUN:
        logger.info("[SIMULATED] issue_order_refund order=%s amount=%s reasonCode=%s", order.id, amount, eligibility["reason_code"])
        return {
            "status": "executed",
            "simulated": True,
            "executed": True,
            "orderId": order.id,
            "refundedInr": already_refunded + amount,
            "paymentStatus": "Refunded",
            "reasonCode": eligibility["reason_code"],
            "policyCitation": eligibility["citation"],
        }, "completed", {"toolName": "issue_order_refund", "label": f"[SIMULATED] Refunded ₹{amount} · {order.id}"}

    now = utc_now()
    order.payment_status = "Refunded"
    order.order_status = "Refunded"
    order.refunded_inr = already_refunded + amount
    order.refund_reason = reason or eligibility["reason"]
    order.refunded_at = now

    if context.ticket:
        context.ticket.updated_at = now

    context.db.commit()
    context.db.refresh(order)

    return {
        "status": "executed",
        "executed": True,
        "orderId": order.id,
        "refundedInr": order.refunded_inr,
        "paymentStatus": order.payment_status,
        "reasonCode": eligibility["reason_code"],
        "policyCitation": eligibility["citation"],
    }, "completed", {"toolName": "issue_order_refund", "label": f"Refunded ₹{amount} · {order.id}"}

def initiate_exchange_or_return(context: ToolContext, orderId: str, action: str, targetSize: Optional[str] = None, **kwargs) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """Initiate a 14-day size exchange or generate a prepaid return label for a delivered order."""
    _record_policy_citation_source(context, "[Threadora_Return_and_Exchange_Policy.pdf, p. 1]")
    act = "exchange" if action == "exchange" else "return_label"
    auth = authorize_proposed_action(
        db=context.db,
        ticket_id=context.ticket_id,
        customer_id=context.customer_id,
        action_type=act,
        args={"orderId": orderId, "action": act, "targetSize": targetSize},
    )
    if not auth["authorized"]:
        if auth.get("escalated"):
            context.escalated_by_tool = True
        return {"executed": False, "error": auth.get("reason")}, auth["status"], None

    order = auth["order"]
    label_code = f"RL-{random.randint(10000, 89999)}-IN"
    new_status = "Exchange Initiated" if act == "exchange" else "Return Label Sent"
    chip_label = f"Exchange {targetSize or ''} · {order.id}".strip() if act == "exchange" else f"Return label · {label_code}"

    if settings.DRY_RUN:
        logger.info("[SIMULATED] initiate_exchange_or_return order=%s action=%s label=%s", order.id, act, label_code)
        return {
            "executed": True,
            "simulated": True,
            "action": act,
            "orderId": order.id,
            "trackingCode": label_code,
            "orderStatus": new_status,
            "targetSize": targetSize,
        }, "completed", {"toolName": "initiate_exchange_or_return", "label": f"[SIMULATED] {chip_label}"}

    order.tracking_code = label_code
    order.order_status = new_status

    if act == "exchange" and targetSize and order.items_json:
        try:
            items = json.loads(order.items_json)
            if items and isinstance(items, list):
                items[0]["size"] = targetSize
                order.items_json = json.dumps(items)
        except Exception:
            pass

    if context.ticket:
        context.ticket.updated_at = utc_now()

    context.db.commit()
    context.db.refresh(order)

    return {
        "executed": True,
        "action": act,
        "orderId": order.id,
        "trackingCode": label_code,
        "orderStatus": order.order_status,
        "targetSize": targetSize
    }, "completed", {"toolName": "initiate_exchange_or_return", "label": chip_label}

def cancel_order(context: ToolContext, orderId: str, reason: Optional[str] = None, **kwargs) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """Cancel order under Order Cancellation Policy via action_authorizer if not yet dispatched."""
    _record_policy_citation_source(context, "[Threadora_Order_Cancellation_Policy.pdf, p. 1]")
    auth = authorize_proposed_action(
        db=context.db,
        ticket_id=context.ticket_id,
        customer_id=context.customer_id,
        action_type="cancel",
        args={"orderId": orderId, "reason": reason},
    )
    if not auth["authorized"]:
        if auth.get("escalated"):
            context.escalated_by_tool = True
        return {
            "executed": False,
            "orderId": _normalize_order_id(orderId),
            "policyCitation": auth.get("policyCitation", "[Threadora_Order_Cancellation_Policy.pdf, p. 1]"),
            "error": auth.get("reason"),
            "message": auth.get("reason"),
        }, auth["status"], None

    order = auth["order"]
    if settings.DRY_RUN:
        logger.info("[SIMULATED] cancel_order %s", order.id)
        return {
            "executed": True,
            "simulated": True,
            "orderId": order.id,
            "orderStatus": "Cancelled",
            "paymentStatus": "Refunded" if order.payment_status in ["Paid", "Duplicate Charge"] else order.payment_status,
            "refundedInr": order.total_inr if order.payment_status in ["Paid", "Duplicate Charge"] else 0,
        }, "completed", {"toolName": "cancel_order", "label": f"[SIMULATED] Cancelled · {order.id}"}

    now = utc_now()
    order.order_status = "Cancelled"
    if order.payment_status in ["Paid", "Duplicate Charge"]:
        order.payment_status = "Refunded"
        order.refunded_inr = order.total_inr
        order.refunded_at = now
        order.refund_reason = reason or "Customer requested order cancellation before dispatch"

    if context.ticket:
        context.ticket.updated_at = now

    context.db.commit()
    context.db.refresh(order)

    return {
        "executed": True,
        "orderId": order.id,
        "orderStatus": order.order_status,
        "paymentStatus": order.payment_status,
        "refundedInr": order.refunded_inr or 0
    }, "completed", {"toolName": "cancel_order", "label": f"Cancelled · {order.id}"}

def process_warranty_claim(context: ToolContext, orderId: str, defectDescription: str, **kwargs) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """Approve and dispatch free replacement under Warranty Policy."""
    _record_policy_citation_source(context, "[Threadora_Warranty_Policy.pdf, p. 1]")
    auth = authorize_proposed_action(
        db=context.db,
        ticket_id=context.ticket_id,
        customer_id=context.customer_id,
        action_type="warranty",
        args={"orderId": orderId, "defectDescription": defectDescription},
    )
    if not auth["authorized"]:
        if auth.get("escalated"):
            context.escalated_by_tool = True
        return {"executed": False, "error": auth.get("reason")}, auth["status"], None

    order = auth["order"]
    replacement_code = f"WR-{random.randint(10000, 89999)}-IN"

    if settings.DRY_RUN:
        logger.info("[SIMULATED] process_warranty_claim order=%s tracking=%s", order.id, replacement_code)
        return {
            "executed": True,
            "simulated": True,
            "orderId": order.id,
            "orderStatus": "Warranty Replacement",
            "replacementTracking": replacement_code,
            "defectDescription": defectDescription,
        }, "completed", {"toolName": "process_warranty_claim", "label": f"[SIMULATED] Warranty replacement · {replacement_code}"}

    order.order_status = "Warranty Replacement"
    order.tracking_code = replacement_code

    if context.ticket:
        context.ticket.updated_at = utc_now()

    context.db.commit()
    context.db.refresh(order)

    return {
        "executed": True,
        "orderId": order.id,
        "orderStatus": order.order_status,
        "replacementTracking": replacement_code,
        "defectDescription": defectDescription
    }, "completed", {"toolName": "process_warranty_claim", "label": f"Warranty replacement · {replacement_code}"}

def request_human_assistance(context: ToolContext, reason: str, **kwargs) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """Immediately hand off conversation to human specialist and pause further automated AI replies."""
    from app.services.routing import select_best_agent

    auth = authorize_proposed_action(
        db=context.db,
        ticket_id=context.ticket_id,
        customer_id=context.customer_id,
        action_type="escalate",
        args={"reason": reason},
    )
    if not auth["authorized"]:
        if auth.get("escalated"):
            context.escalated_by_tool = True
        return {"escalated": True, "status": "Human Requested", "blockedReason": auth.get("reason")}, "blocked", None

    ticket = context.ticket
    assigned_name = "Priya S."
    if ticket:
        assigned_name, _, _ = select_best_agent(context.db, ticket.topic)
        if settings.DRY_RUN:
            logger.info("[SIMULATED] request_human_assistance ticket=%s assigned=%s", ticket.id, assigned_name)
            return {
                "escalated": True,
                "simulated": True,
                "status": "Human Requested",
                "assignedTo": assigned_name,
            }, "completed", {"toolName": "request_human_assistance", "label": f"[SIMULATED] Escalated to {assigned_name}"}

        ticket.human_requested = True
        ticket.human_requested_reason = reason
        ticket.ai_paused_for_human = True
        ticket.status = "Human Requested"
        ticket.priority = "P1"
        ticket.priority_label = "Urgent"
        ticket.assigned_to = assigned_name
        ticket.updated_at = utc_now()
        context.escalated_by_tool = True

        notif_id = f"NOTIF-{uuid.uuid4().hex[:6].upper()}"
        notif = AdminNotification(
            id=notif_id,
            ticket_id=ticket.id,
            customer_name=context.customer.name if context.customer else "Customer",
            severity="critical",
            title=f"Human Assistance Requested: {ticket.id}",
            reason=reason,
            sentiment_score=ticket.sentiment_score,
            read=False,
            created_at=utc_now()
        )
        context.db.add(notif)
        context.db.commit()
        safe_broadcast(manager.broadcast_urgent_notification(serialize_notification(notif)))

    return {
        "escalated": True,
        "status": "Human Requested",
        "assignedTo": assigned_name
    }, "completed", {"toolName": "request_human_assistance", "label": f"Escalated to {assigned_name}"}

_CONFIRM_CLOSE_RE = re.compile(
    r"\b(thank|thanks|thank you|thx|solved|resolved|sorted|done|fixed|all good|great|perfect|awesome|got it|close|shukriya|dhanyawad|theek hai|thik hai|ho gaya|hogaya|mil gaya|badhiya|mast)\b",
    re.IGNORECASE,
)


def close_ticket(
    context: ToolContext,
    customerConfirmed: bool = False,
    resolutionSummary: Optional[str] = None,
    **kwargs
) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """
    Guarded AI ticket closure:
    1. Only allowed when customerConfirmed is True AND latest customer message confirms satisfaction.
    2. Blocked if pending approval or paused/escalated for human.
    3. Sets status='Resolved', resolved_by='ai', resolved_at=now, logs TicketEvent, asks for CSAT rating.
    """
    ticket = context.ticket
    if not ticket:
        return {"closed": False, "reason": "No active ticket context."}, "blocked", None

    if ticket.pending_approval_json:
        return {
            "closed": False,
            "reason": "Cannot close ticket while an action is pending supervisor approval."
        }, "blocked", None

    if ticket.human_requested or ticket.ai_paused_for_human:
        return {
            "closed": False,
            "reason": "Ticket is escalated/paused for a human specialist; AI cannot close it."
        }, "blocked", None

    if customerConfirmed is not True:
        return {
            "closed": False,
            "reason": "Customer must confirm the issue is solved before closing the ticket."
        }, "blocked", None

    cust_msgs = [m.body for m in (ticket.messages or []) if m.role == "customer"]
    latest_cust = cust_msgs[-1] if cust_msgs else ""
    if not _CONFIRM_CLOSE_RE.search(latest_cust):
        return {
            "closed": False,
            "reason": "Latest customer message does not indicate confirmation that the issue is solved."
        }, "blocked", None

    now = utc_now()
    ticket.status = "Resolved"
    ticket.resolved_at = ticket.resolved_at or now
    ticket.resolved_by = "ai"
    ticket.updated_at = now
    context.db.add(TicketEvent(
        id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=ticket.id,
        event_type="resolved",
        reason=resolutionSummary or "Closed by DeskPilot AI after customer confirmation.",
        actor="ai",
        created_at=now,
    ))
    context.db.commit()
    context.db.refresh(ticket)

    return {
        "closed": True,
        "status": "Resolved",
        "resolvedBy": "ai",
        "askForRating": True,
        "message": "Ticket marked Resolved. Invite customer to share a 1-5 star rating."
    }, "completed", {"toolName": "close_ticket", "label": "Resolved · Rating requested"}


def update_ticket_status(context: ToolContext, topic: Optional[str] = None, priority: Optional[str] = None, status: Optional[str] = None, **kwargs) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """Update ticket topic, priority (P1/P2/P3), and status."""
    ticket = context.ticket
    if not ticket:
        return {"updated": False}, "completed", None

    if topic:
        ticket.topic = topic.strip()
    if priority in ["P1", "P2", "P3"]:
        ticket.priority = priority
        ticket.priority_label = "Urgent" if priority == "P1" else ("High" if priority == "P2" else "Normal")
    if status and not ticket.human_requested and not ticket.pending_approval_json:
        if status in ["Open", "AI Handled", "Human Requested", "Pending Approval", "Resolved"]:
            if status == "Resolved":
                now = utc_now()
                ticket.resolved_at = ticket.resolved_at or now
                ticket.resolved_by = ticket.resolved_by or "ai"
            ticket.status = status

    ticket.updated_at = utc_now()
    context.db.commit()

    return {
        "updated": True,
        "status": ticket.status,
        "priority": ticket.priority,
        "topic": ticket.topic
    }, "completed", None

TOOL_REGISTRY = {
    "lookup_customer_profile": lookup_customer_profile,
    "lookup_order": lookup_order,
    "list_customer_orders": list_customer_orders,
    "search_store_policy": search_store_policy,
    "read_policy_pdf": read_policy_pdf,
    "sync_pending_payment": sync_pending_payment,
    "issue_order_refund": issue_order_refund,
    "initiate_exchange_or_return": initiate_exchange_or_return,
    "cancel_order": cancel_order,
    "process_warranty_claim": process_warranty_claim,
    "request_human_assistance": request_human_assistance,
    "close_ticket": close_ticket,
    "update_ticket_status": update_ticket_status,
}

def execute_d2c_tool(
    context: ToolContext,
    tool_name: str,
    args: Dict[str, Any],
    step_number: int
) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """
    Executes a tool within trusted customer context and records an AgentTrace row.
    """
    fn = TOOL_REGISTRY.get(tool_name)
    start_time = time.perf_counter()

    if not fn:
        duration_ms = max(1, int((time.perf_counter() - start_time) * 1000))
        err_res = {"error": f"Unknown tool: {tool_name}"}
        trace = AgentTrace(
            id=f"TRC-{uuid.uuid4().hex[:6].upper()}",
            ticket_id=context.ticket_id,
            step_number=step_number,
            tool_name=tool_name,
            arguments_json=json.dumps(args),
            result_json=json.dumps(err_res),
            status="failed",
            duration_ms=duration_ms,
            timestamp=utc_now()
        )
        context.db.add(trace)
        context.db.commit()
        return err_res, "failed", None

    try:
        result, status, chip = fn(context, **args)
    except Exception as e:
        logger.error(f"Error executing tool {tool_name}: {e}", exc_info=True)
        result = {"error": str(e)}
        status = "failed"
        chip = None

    duration_ms = max(1, int((time.perf_counter() - start_time) * 1000))

    # Persist PII-redacted agent trace to audit trail
    safe_args = redact_structure(args)
    safe_result = redact_structure(result)
    trace = AgentTrace(
        id=f"TRC-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=context.ticket_id,
        step_number=step_number,
        tool_name=tool_name,
        arguments_json=json.dumps(safe_args),
        result_json=json.dumps(safe_result),
        status=status,
        duration_ms=duration_ms,
        timestamp=utc_now()
    )
    context.db.add(trace)
    context.db.commit()

    return result, status, chip
