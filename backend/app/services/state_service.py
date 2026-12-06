import json
from datetime import datetime, timezone
from typing import Dict, Any, List
from sqlalchemy.orm import Session
from app.config import settings
from app.models.entities import (
    User, Customer, Product, OrderRecord, Ticket, Message,
    AgentTrace, KnowledgeArticle, CompanyPolicy,
    AdminNotification, AgentPolicyConfig, TicketEvent
)
from app.services.analytics import compute_analytics

def _iso_utc(dt: datetime | None) -> str:
    if not dt:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def compute_sla_label(status: str, sla_due_at: datetime, now_dt: datetime = None) -> str:
    if status == "Resolved":
        return "Resolved"
    
    now = now_dt or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    # Ensure sla_due_at has timezone
    if sla_due_at.tzinfo is None:
        sla_due_at = sla_due_at.replace(tzinfo=timezone.utc)
        
    diff = sla_due_at - now
    total_seconds = int(diff.total_seconds())
    
    if total_seconds < 0:
        past = abs(total_seconds)
        h = past // 3600
        m = (past % 3600) // 60
        if h > 0:
            return f"breached {h}h {m}m ago"
        elif m > 0:
            return f"breached {m}m ago"
        return "breached just now"
    
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    
    if hours > 0:
        return f"in {hours}h {minutes}m"
    elif minutes > 0:
        return f"in {minutes}m"
    return "due now"

def serialize_product(p: Product) -> Dict[str, Any]:
    try:
        sizes = json.loads(p.sizes_json)
    except Exception:
        sizes = ["One Size"]
    return {
        "id": p.id,
        "sku": p.sku,
        "name": p.name,
        "category": p.category,
        "priceInr": p.price_inr,
        "description": p.description,
        "fabric": p.fabric,
        "sizes": sizes,
        "imageUrl": p.image_url,
        "inStock": p.in_stock
    }

def serialize_customer(c: Customer) -> Dict[str, Any]:
    return {
        "id": c.id,
        "name": c.name,
        "email": c.email,
        "segment": c.segment,
        "ordersCount": c.orders_count,
        "lifetimeValueInr": c.lifetime_value_inr,
        "lastOrderLabel": c.last_order_label,
        "address": c.address or ""
    }

def serialize_order(o: OrderRecord) -> Dict[str, Any]:
    try:
        items = json.loads(o.items_json)
    except Exception:
        items = []
    return {
        "id": o.id,
        "customerId": o.customer_id,
        "customerEmail": o.customer_email,
        "customerName": o.customer_name,
        "items": items,
        "totalInr": o.total_inr,
        "paymentStatus": o.payment_status,
        "orderStatus": o.order_status,
        "trackingCode": o.tracking_code,
        "placedAt": _iso_utc(o.placed_at),
        "refundedInr": o.refunded_inr,
        "refundReason": o.refund_reason
    }

def serialize_message(m: Message) -> Dict[str, Any]:
    tool_chips = None
    if m.tool_chips_json:
        try:
            tool_chips = json.loads(m.tool_chips_json)
        except Exception:
            tool_chips = None
    citations = None
    if getattr(m, "citations_json", None):
        try:
            parsed = json.loads(m.citations_json)
            if isinstance(parsed, list):
                citations = [c for c in parsed if float(c.get("score", 0)) > 0]
                if not citations:
                    citations = None
        except Exception:
            citations = None
    return {
        "id": m.id,
        "role": m.role,
        "authorName": m.author_name,
        "body": m.body,
        "createdAt": _iso_utc(m.created_at),
        "toolChips": tool_chips,
        "citations": citations,
    }

def serialize_agent_trace(t: AgentTrace) -> Dict[str, Any]:
    args = {}
    res = {}
    if t.arguments_json:
        try:
            args = json.loads(t.arguments_json)
        except Exception:
            args = {}
    if t.result_json:
        try:
            res = json.loads(t.result_json)
        except Exception:
            res = {}
    return {
        "id": t.id,
        "stepNumber": t.step_number,
        "toolName": t.tool_name,
        "arguments": args,
        "result": res,
        "status": t.status,
        "durationMs": t.duration_ms,
        "timestamp": _iso_utc(t.timestamp)
    }

def serialize_ticket(t: Ticket) -> Dict[str, Any]:
    pending_approval = None
    if t.pending_approval_json:
        try:
            pending_approval = json.loads(t.pending_approval_json)
        except Exception:
            pending_approval = None

    ai_suggested_citations = None
    if getattr(t, "ai_suggested_citations_json", None):
        try:
            parsed_cits = json.loads(t.ai_suggested_citations_json)
            if isinstance(parsed_cits, list):
                ai_suggested_citations = [c for c in parsed_cits if float(c.get("score", 0)) > 0]
                if not ai_suggested_citations:
                    ai_suggested_citations = None
        except Exception:
            ai_suggested_citations = None

    messages = [serialize_message(m) for m in t.messages] if t.messages else []
    agent_trace = [serialize_agent_trace(tr) for tr in t.agent_traces] if t.agent_traces else []

    return {
        "id": t.id,
        "subject": t.subject,
        "topic": t.topic,
        "orderId": t.order_id,
        "customerId": t.customer_id,
        "customerName": t.customer_name,
        "customerEmail": t.customer_email,
        "priority": t.priority,
        "priorityLabel": t.priority_label,
        "status": t.status,
        "slaDueAt": _iso_utc(t.sla_due_at) if t.sla_due_at else None,
        "slaDueLabel": compute_sla_label(t.status, t.sla_due_at),
        "assignedTo": t.assigned_to,
        "topicLocked": bool(t.topic_locked),
        "priorityLocked": bool(t.priority_locked),
        "triageSummary": t.triage_summary,
        "sentimentScore": t.sentiment_score,
        "sentimentLabel": t.sentiment_label,
        "sentimentReason": t.sentiment_reason,
        "humanRequested": t.human_requested,
        "humanRequestedReason": t.human_requested_reason,
        "aiPausedForHuman": t.ai_paused_for_human,
        "aiSuggestedReply": t.ai_suggested_reply,
        "aiSuggestedConfidence": t.ai_suggested_confidence,
        "aiGroundedSources": t.ai_grounded_sources,
        "aiSuggestedCitations": ai_suggested_citations,
        "pendingApproval": pending_approval,
        "resolvedAt": _iso_utc(t.resolved_at) if getattr(t, "resolved_at", None) else None,
        "resolvedBy": getattr(t, "resolved_by", None),
        "csatScore": getattr(t, "csat_score", None),
        "csatComment": getattr(t, "csat_comment", None),
        "csatAt": _iso_utc(t.csat_at) if getattr(t, "csat_at", None) else None,
        "isHistorical": bool(getattr(t, "is_historical", False)),
        "createdAt": _iso_utc(t.created_at),
        "updatedAt": _iso_utc(t.updated_at),
        "messages": messages,
        "agentTrace": agent_trace
    }

def serialize_ticket_event(e: TicketEvent) -> Dict[str, Any]:
    return {
        "id": e.id,
        "ticketId": e.ticket_id,
        "eventType": e.event_type,
        "reason": e.reason,
        "actor": e.actor,
        "createdAt": _iso_utc(e.created_at)
    }

def serialize_knowledge_article(k: KnowledgeArticle) -> Dict[str, Any]:
    return {
        "id": k.id,
        "title": k.title,
        "category": k.category,
        "summary": k.summary,
        "content": k.content,
        "sourceType": k.source_type,
        "pdfFileName": k.pdf_file_name,
        "pdfStoredFile": k.pdf_stored_path,
        "pdfSizeBytes": k.pdf_size_bytes,
        "version": int(getattr(k, "version", 1) or 1),
        "updatedAt": _iso_utc(k.updated_at)
    }

def serialize_company_policy(p: CompanyPolicy) -> Dict[str, Any]:
    return {
        "id": p.id,
        "title": p.title,
        "summary": p.summary,
        "content": p.content,
        "enabledForAutomation": p.enabled_for_automation,
        "updatedAt": _iso_utc(p.updated_at)
    }

def serialize_notification(n: AdminNotification) -> Dict[str, Any]:
    return {
        "id": n.id,
        "ticketId": n.ticket_id,
        "customerName": n.customer_name,
        "severity": n.severity,
        "title": n.title,
        "reason": n.reason,
        "sentimentScore": n.sentiment_score,
        "read": n.read,
        "createdAt": _iso_utc(n.created_at)
    }

def serialize_policy_config(cfg: AgentPolicyConfig | None) -> Dict[str, Any]:
    if not cfg:
        return {
            "autoDeployEnabled": True,
            "autoRefundLimitInr": 2500,
            "thinkingLevel": "HIGH",
            "brandVoice": "Empathetic, clear, concise, fluent in English and Hinglish",
            "escalationRules": "Escalate on billing disputes or customer request"
        }
    return {
        "autoDeployEnabled": cfg.auto_deploy_enabled,
        "autoRefundLimitInr": cfg.auto_refund_limit_inr,
        "thinkingLevel": cfg.thinking_level,
        "brandVoice": cfg.brand_voice,
        "escalationRules": cfg.escalation_rules
    }

def build_state(user: User | None, db: Session) -> Dict[str, Any]:
    """
    Returns the complete DeskState scoped to the user role:
    Admin/Agent gets all records.
    Customer gets only their own tickets, orders, and customer profile.
    Unauthenticated gets products, company policies, and empty sensitive fields.
    """
    products = [serialize_product(p) for p in db.query(Product).all()]
    policies = [serialize_company_policy(p) for p in db.query(CompanyPolicy).all()]
    kb = [serialize_knowledge_article(k) for k in db.query(KnowledgeArticle).all()]
    cfg = db.query(AgentPolicyConfig).first()
    policy_config = serialize_policy_config(cfg)

    if not user:
        return {
            "products": products,
            "customers": [],
            "orders": [],
            "tickets": [],
            "knowledgeBase": kb,
            "companyPolicies": policies,
            "notifications": [],
            "policy": policy_config,
            "dryRun": bool(settings.DRY_RUN),
        }

    is_privileged = user.role in ["admin", "agent"]
    analytics_summary = None

    if is_privileged:
        customers = [serialize_customer(c) for c in db.query(Customer).all()]
        orders = [serialize_order(o) for o in db.query(OrderRecord).order_by(OrderRecord.placed_at.desc()).all()]
        tickets = [
            serialize_ticket(t)
            for t in db.query(Ticket)
            .filter(Ticket.is_historical == False)
            .order_by(Ticket.updated_at.desc())
            .all()
        ]
        notifications = [serialize_notification(n) for n in db.query(AdminNotification).order_by(AdminNotification.created_at.desc()).all()]
        today_stats = compute_analytics(db, range_key="today")
        analytics_summary = {
            "aiResolutionRateToday": today_stats["aiResolutionRate"],
            "resolvedToday": today_stats["resolvedCount"],
            "totalToday": today_stats["totalTickets"],
            "openKnowledgeGapsCount": today_stats["openKnowledgeGapsCount"],
        }
    else:
        # Customer scope: by customer_id or email
        email_lower = user.email.lower()
        cust_id = user.customer_id
        
        cust_query = db.query(Customer).filter(
            (Customer.id == cust_id) | (Customer.email.ilike(email_lower))
        )
        customers = [serialize_customer(c) for c in cust_query.all()]
        
        order_query = db.query(OrderRecord).filter(
            (OrderRecord.customer_id == cust_id) | (OrderRecord.customer_email.ilike(email_lower))
        ).order_by(OrderRecord.placed_at.desc())
        orders = [serialize_order(o) for o in order_query.all()]
        
        ticket_query = db.query(Ticket).filter(
            Ticket.is_historical == False,
            (Ticket.customer_id == cust_id) | (Ticket.customer_email.ilike(email_lower))
        ).order_by(Ticket.updated_at.desc())
        tickets = [serialize_ticket(t) for t in ticket_query.all()]
        notifications = []

    res = {
        "products": products,
        "customers": customers,
        "orders": orders,
        "tickets": tickets,
        "knowledgeBase": kb,
        "companyPolicies": policies,
        "notifications": notifications,
        "policy": policy_config,
        "dryRun": bool(settings.DRY_RUN),
    }
    if analytics_summary is not None:
        res["analyticsSummary"] = analytics_summary
    return res
