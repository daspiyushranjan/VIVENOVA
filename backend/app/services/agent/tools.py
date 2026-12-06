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

from app.models.entities import (
    Ticket, Customer, OrderRecord, KnowledgeArticle, CompanyPolicy,
    AgentTrace, AdminNotification, AgentPolicyConfig, TicketEvent, utc_now
)
from app.services.state_service import serialize_customer, serialize_order, serialize_ticket, serialize_notification
from app.services.realtime import manager, safe_broadcast
from app.services.agent.policy_rules import validate_refund_eligibility
from app.services.kb_gaps import log_knowledge_gap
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
    norm_id = _normalize_order_id(orderId)
    order = context.db.query(OrderRecord).filter(OrderRecord.id == norm_id).first()
    if not order:
        return {"executed": False, "error": f"Order {norm_id} not found."}, "failed", None

    if order.customer_id != context.customer_id:
        return {"executed": False, "error": "Order does not belong to customer."}, "blocked", None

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
    Issue an order refund in INR with strict code-enforced guardrails:
    1. Belongs to customer.
    2. Idempotent check & balance cap.
    3. Strict policy eligibility validation against REAL order state via policy_rules.py.
    4. Auto-refund limit check & auto_deploy check.
    5. Pending approval gate when over limit or in review mode.
    """
    norm_id = _normalize_order_id(orderId)
    order = context.db.query(OrderRecord).filter(OrderRecord.id == norm_id).first()
    if not order:
        return {"status": "blocked", "executed": False, "error": f"Order {norm_id} not found."}, "failed", None

    # 1. Customer verification
    if order.customer_id != context.customer_id:
        return {"status": "blocked", "executed": False, "reason": "Order does not belong to customer."}, "blocked", None

    # 2. Idempotency & remaining balance check
    already_refunded = order.refunded_inr or 0
    remaining_refundable = order.total_inr - already_refunded

    if order.payment_status == "Refunded" or remaining_refundable <= 0:
        return {
            "status": "blocked",
            "executed": False,
            "reason": f"Order {order.id} is already fully refunded (₹{already_refunded} refunded)."
        }, "blocked", None

    eligible_payment_statuses = ["Paid", "Duplicate Charge", "Payment Deducted (Pending Sync)"]
    if order.payment_status not in eligible_payment_statuses:
        return {
            "status": "blocked",
            "executed": False,
            "reason": f"Order payment status '{order.payment_status}' is not eligible for refund."
        }, "blocked", None

    # 3. Deterministic Policy Eligibility Validation (cannot be overridden by model)
    effective_code = reasonCode or reason_code
    eligibility = validate_refund_eligibility(order, effective_code)
    _record_policy_citation_source(context, eligibility.get("citation", ""))
    if not eligibility["eligible"]:
        return {
            "status": "blocked",
            "executed": False,
            "reasonCode": eligibility["reason_code"],
            "policyCitation": eligibility["citation"],
            "reason": eligibility["reason"],
            "allowedAlternative": eligibility["alternative"],
        }, "blocked", None

    amount = int(amountInr)
    if amount <= 0:
        return {"status": "blocked", "executed": False, "reason": "Refund amount must be greater than 0."}, "blocked", None

    if amount > remaining_refundable:
        return {
            "status": "blocked",
            "executed": False,
            "reason": f"Requested refund ₹{amount} exceeds remaining refundable balance of ₹{remaining_refundable}."
        }, "blocked", None

    limit_inr = context.policy_config.auto_refund_limit_inr
    auto_deploy = context.policy_config.auto_deploy_enabled

    # 4. Check Auto-Refund Limit and Review Mode
    if amount > limit_inr or not auto_deploy:
        approval_id = f"APR-{uuid.uuid4().hex[:6].upper()}"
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

            # Create admin notification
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

    # 5. Execute authorized refund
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
    norm_id = _normalize_order_id(orderId)
    order = context.db.query(OrderRecord).filter(OrderRecord.id == norm_id).first()
    if not order:
        return {"executed": False, "error": f"Order {norm_id} not found."}, "failed", None

    if order.customer_id != context.customer_id:
        return {"executed": False, "error": "Order does not belong to customer."}, "blocked", None

    act = "exchange" if action == "exchange" else "return_label"
    label_code = f"RL-{random.randint(10000, 89999)}-IN"
    order.tracking_code = label_code

    if act == "exchange":
        order.order_status = "Exchange Initiated"
        if targetSize and order.items_json:
            try:
                items = json.loads(order.items_json)
                if items and isinstance(items, list):
                    items[0]["size"] = targetSize
                    order.items_json = json.dumps(items)
            except Exception:
                pass
    else:
        order.order_status = "Return Label Sent"

    if context.ticket:
        context.ticket.updated_at = utc_now()

    context.db.commit()
    context.db.refresh(order)

    chip_label = f"Exchange {targetSize or ''} · {order.id}".strip() if act == "exchange" else f"Return label · {label_code}"
    return {
        "executed": True,
        "action": act,
        "orderId": order.id,
        "trackingCode": label_code,
        "orderStatus": order.order_status,
        "targetSize": targetSize
    }, "completed", {"toolName": "initiate_exchange_or_return", "label": chip_label}

def cancel_order(context: ToolContext, orderId: str, reason: Optional[str] = None, **kwargs) -> Tuple[Dict[str, Any], str, Optional[Dict[str, str]]]:
    """Cancel order under Order Cancellation Policy if not yet dispatched."""
    norm_id = _normalize_order_id(orderId)
    order = context.db.query(OrderRecord).filter(OrderRecord.id == norm_id).first()
    if not order:
        return {"executed": False, "error": f"Order {norm_id} not found."}, "failed", None

    if order.customer_id != context.customer_id:
        return {"executed": False, "error": "Order does not belong to customer."}, "blocked", None

    _record_policy_citation_source(context, "[Threadora_Order_Cancellation_Policy.pdf, p. 1]")
    cancellable = ["Payment Pending", "Confirmed", "Packed · Ships Today"]
    if order.order_status not in cancellable:
        return {
            "executed": False,
            "orderId": order.id,
            "currentStatus": order.order_status,
            "policyCitation": "[Threadora_Order_Cancellation_Policy.pdf, p. 1]",
            "message": f"Order {order.id} is already '{order.order_status}' and cannot be cancelled per Cancellation Policy. Offer a free 14-day return upon delivery instead."
        }, "blocked", None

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
    norm_id = _normalize_order_id(orderId)
    order = context.db.query(OrderRecord).filter(OrderRecord.id == norm_id).first()
    if not order:
        return {"executed": False, "error": f"Order {norm_id} not found."}, "failed", None

    if order.customer_id != context.customer_id:
        return {"executed": False, "error": "Order does not belong to customer."}, "blocked", None

    replacement_code = f"WR-{random.randint(10000, 89999)}-IN"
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

    ticket = context.ticket
    assigned_name = "Priya S."
    if ticket:
        assigned_name, _, _ = select_best_agent(context.db, ticket.topic)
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

    # Persist agent trace
    trace = AgentTrace(
        id=f"TRC-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=context.ticket_id,
        step_number=step_number,
        tool_name=tool_name,
        arguments_json=json.dumps(args),
        result_json=json.dumps(result),
        status=status,
        duration_ms=duration_ms,
        timestamp=utc_now()
    )
    context.db.add(trace)
    context.db.commit()

    return result, status, chip
