import re
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List, Tuple
from pydantic import BaseModel, Field

from app.models.entities import Ticket, Customer, Message, AdminNotification, TicketEvent, utc_now
from app.services.llm.factory import get_llm_provider
from app.services.sla import recalculate_ticket_sla
from app.services.realtime import manager, safe_broadcast
from app.services.state_service import serialize_ticket, serialize_notification
from app.utils.pii_redactor import redact

logger = logging.getLogger("deskpilot.triage")

VALID_TOPICS: List[str] = [
    "Order status",
    "Billing & Refunds",
    "Returns & Exchanges",
    "Cancellation",
    "Warranty",
    "Sizing & Fit",
    "General"
]

PRIORITY_RANKS: Dict[str, int] = {
    "P1": 1,
    "P2": 2,
    "P3": 3
}

class TriageLLMOutput(BaseModel):
    topic: str = Field(description="One of: Order status, Billing & Refunds, Returns & Exchanges, Cancellation, Warranty, Sizing & Fit, General")
    priority: str = Field(description="One of: P1, P2, P3")
    sentimentScore: int = Field(description="0 to 100 integer emotional distress score")
    sentimentLabel: str = Field(description="One of: Critical, Frustrated, Neutral, Satisfied")
    sentimentReason: str = Field(description="Concise 1-sentence explanation of customer emotion")
    triageSummary: str = Field(description="Concise 1-sentence summary of the ticket issue")

def score_to_sentiment_label(score: int) -> str:
    if score < 30:
        return "Critical"
    elif score < 50:
        return "Frustrated"
    elif score < 75:
        return "Neutral"
    else:
        return "Satisfied"

def sanitize_topic(topic: Optional[str]) -> str:
    if not topic:
        return "General"
    t_clean = topic.strip()
    for vt in VALID_TOPICS:
        if vt.lower() == t_clean.lower():
            return vt
    # Partial matching
    tl = t_clean.lower()
    if "refund" in tl or "bill" in tl or "pay" in tl:
        return "Billing & Refunds"
    if "cancel" in tl:
        return "Cancellation"
    if "return" in tl or "exchange" in tl:
        return "Returns & Exchanges"
    if "size" in tl or "fit" in tl:
        return "Sizing & Fit"
    if "order" in tl or "ship" in tl or "track" in tl or "deliver" in tl:
        return "Order status"
    if "warrant" in tl or "defect" in tl:
        return "Warranty"
    return "General"

def sanitize_priority(priority: Optional[str]) -> str:
    if not priority:
        return "P3"
    p = priority.strip().upper()
    if p in ["P1", "P2", "P3"]:
        return p
    if "URGENT" in p or "CRITICAL" in p or "1" in p:
        return "P1"
    if "HIGH" in p or "MEDIUM" in p or "2" in p:
        return "P2"
    return "P3"

def deterministic_keyword_triage(text: str, current_priority: str = "P3") -> Dict[str, Any]:
    """Fallback deterministic rules when LLM fails or is unavailable."""
    tl = text.lower()
    
    # Defaults
    topic = "General"
    priority = "P3"
    sentiment_score = 60
    sentiment_label = "Neutral"
    sentiment_reason = "Default neutral assessment based on customer inquiry."
    triage_summary = "Customer inquiry received."
    rule_fired = "fallback_default"

    # Emergency / Critical / Fraud keywords
    if any(k in tl for k in ["fraud", "police", "scam", "chor", "consumer court", "lawyer", "chori", "legal notice"]):
        topic = "General"
        priority = "P1"
        sentiment_score = 12
        sentiment_label = "Critical"
        sentiment_reason = "Urgent legal or fraud allegation detected."
        triage_summary = "Urgent issue with severe customer dissatisfaction."
        rule_fired = "keyword_fraud_legal"
    # Payment / Duplicate charge / Deducted
    elif any(k in tl for k in ["double charge", "charged twice", "paise kat", "payment deduct", "payment failed", "paisa kat gaya", "duplicate charge", "unauthorized charge"]):
        topic = "Billing & Refunds"
        priority = "P2"
        sentiment_score = 25
        sentiment_label = "Critical"
        sentiment_reason = "Financial transaction issue with deducted or duplicate payment."
        triage_summary = "Customer reported deducted or duplicate payment without order confirmation."
        rule_fired = "keyword_payment_deducted"
    elif any(k in tl for k in ["refund", "refunds", "paise wapas", "money back", "paisa wapas"]):
        topic = "Billing & Refunds"
        priority = "P2"
        sentiment_score = 42
        sentiment_label = "Frustrated"
        sentiment_reason = "Customer seeking refund assistance."
        triage_summary = "Refund status request."
        rule_fired = "keyword_refund"
    elif any(k in tl for k in ["cancel", "cancellation", "order cancel", "cancel kar"]):
        topic = "Cancellation"
        priority = "P2"
        sentiment_score = 45
        sentiment_label = "Frustrated"
        sentiment_reason = "Order cancellation requested."
        triage_summary = "Customer requested order cancellation."
        rule_fired = "keyword_cancellation"
    elif any(k in tl for k in ["exchange", "return", "badal", "wapas", "pickup"]):
        topic = "Returns & Exchanges"
        priority = "P3"
        sentiment_score = 55
        sentiment_label = "Neutral"
        sentiment_reason = "Customer requesting return or size exchange."
        triage_summary = "Return or exchange inquiry."
        rule_fired = "keyword_returns"
    elif any(k in tl for k in ["size", "sizing", "fit", "chhota", "bada", "tight", "loose"]):
        topic = "Sizing & Fit"
        priority = "P3"
        sentiment_score = 65
        sentiment_label = "Neutral"
        sentiment_reason = "Sizing and product fit consultation."
        triage_summary = "Customer asking about product sizing and fit."
        rule_fired = "keyword_sizing"
    elif any(k in tl for k in ["warranty", "tear", "torn", "defective", "defect", "damage", "kharab", "stitching"]):
        topic = "Warranty"
        priority = "P2"
        sentiment_score = 35
        sentiment_label = "Frustrated"
        sentiment_reason = "Customer reported product quality defect or warranty claim."
        triage_summary = "Product defect or warranty assistance needed."
        rule_fired = "keyword_warranty"
    elif any(k in tl for k in ["track", "where is", "delivery", "kab aayega", "kahan hai", "shipped", "courier", "bluedart", "delhivery"]):
        topic = "Order status"
        priority = "P3"
        sentiment_score = 58
        sentiment_label = "Neutral"
        sentiment_reason = "Routine order delivery status inquiry."
        triage_summary = "Order tracking and delivery inquiry."
        rule_fired = "keyword_tracking"

    return {
        "topic": topic,
        "priority": priority,
        "sentimentScore": sentiment_score,
        "sentimentLabel": sentiment_label,
        "sentimentReason": sentiment_reason,
        "triageSummary": triage_summary,
        "ruleFired": rule_fired
    }

def apply_hybrid_guardrails(
    ticket: Ticket,
    customer: Optional[Customer],
    llm_result: Dict[str, Any],
    combined_text: str
) -> Tuple[Dict[str, Any], List[str]]:
    """
    Applies strict code-enforced floors and business rules to LLM recommendations.
    Enforces that priority only ascends (never downgraded automatically).
    """
    topic = llm_result["topic"]
    priority = llm_result["priority"]
    score = llm_result["sentimentScore"]
    label = llm_result["sentimentLabel"]
    reason = llm_result["sentimentReason"]
    summary = llm_result["triageSummary"]
    
    rules_applied: List[str] = []
    text_lower = combined_text.lower()

    # Rule 1: Resolved tickets are NEVER re-prioritised
    if ticket.status == "Resolved":
        rules_applied.append("resolved_immutable")
        priority = ticket.priority
        return {
            "topic": ticket.topic if ticket.topic_locked else topic,
            "priority": ticket.priority,
            "sentimentScore": score,
            "sentimentLabel": label,
            "sentimentReason": reason,
            "triageSummary": summary,
            "rulesApplied": rules_applied
        }, rules_applied

    # Rule 2: Payment deducted / duplicate charge / login blocked => at least P2
    payment_cues = [
        "payment deducted", "paid twice", "charged twice", "double charge",
        "duplicate charge", "paise kat gaye", "paisa kat gaya", "payment pending",
        "account blocked", "login blocked", "unauthorized payment"
    ]
    if any(cue in text_lower for cue in payment_cues):
        if PRIORITY_RANKS.get(priority, 3) > PRIORITY_RANKS["P2"]:
            priority = "P2"
            rules_applied.append("floor_p2_payment_deducted")

    # Rule 3: Sentiment score < 20 => at least P1
    if score < 20:
        if PRIORITY_RANKS.get(priority, 3) > PRIORITY_RANKS["P1"]:
            priority = "P1"
            rules_applied.append("floor_p1_critical_sentiment")

    # Rule 4: Ticket with pending refund approval => at least P2
    if ticket.pending_approval_json:
        if PRIORITY_RANKS.get(priority, 3) > PRIORITY_RANKS["P2"]:
            priority = "P2"
            rules_applied.append("floor_p2_pending_approval")

    # Rule 5: VIP customer segment bumps priority by 1 level
    if customer and getattr(customer, "segment", "").upper() == "VIP":
        if priority == "P3":
            priority = "P2"
            rules_applied.append("vip_bump_p3_to_p2")
        elif priority == "P2":
            priority = "P1"
            rules_applied.append("vip_bump_p2_to_p1")

    # Rule 6: Monotonic priority floor - automatic triage never downgrades existing priority
    current_rank = PRIORITY_RANKS.get(ticket.priority, 3)
    proposed_rank = PRIORITY_RANKS.get(priority, 3)
    if proposed_rank > current_rank:
        # Proposed rank is weaker (e.g. proposed P3 when current is P2) -> keep current
        priority = ticket.priority
        rules_applied.append("monotonic_floor_preserved")

    # Rule 7: Manual override locks
    if ticket.priority_locked:
        priority = ticket.priority
        rules_applied.append("priority_lock_held")

    if ticket.topic_locked:
        topic = ticket.topic
        rules_applied.append("topic_lock_held")

    # Recalculate label if score adjusted
    label = score_to_sentiment_label(score)

    return {
        "topic": topic,
        "priority": priority,
        "sentimentScore": score,
        "sentimentLabel": label,
        "sentimentReason": reason,
        "triageSummary": summary,
        "rulesApplied": rules_applied
    }, rules_applied

def triage_ticket_content(
    subject: str,
    messages_text: str,
    customer_segment: str = "New",
    current_priority: str = "P3"
) -> Dict[str, Any]:
    """Calls Gemini LLM with structured schema, falling back to deterministic rules if needed."""
    full_text = redact(f"Subject: {subject}\nMessages:\n{messages_text}")
    
    prompt = f"""You are DeskPilot's intelligent support triage & sentiment engine for Threadora (an Indian D2C apparel brand).
Analyze this customer ticket thread and produce a structured triage classification.
The customer may write in English or colloquial Hinglish (Romanized Hindi-English mix e.g. "paise kat gaye order nahi mila", "ghatiya fabric", "exchange kar do", "mast jacket").

Input Ticket Thread:
{full_text}
Customer Segment: {customer_segment}
Current Priority: {current_priority}

Classification Rules:
1. topic: MUST be exactly one of:
   - "Order status" (tracking, delivery date, transit delay, courier questions)
   - "Billing & Refunds" (payment deducted, duplicate charge, refund timeline, UPI check)
   - "Returns & Exchanges" (size change, reverse pickup, exchange request)
   - "Cancellation" (cancel order before dispatch, address mistake)
   - "Warranty" (fabric damage, color bleed, torn stitching within warranty)
   - "Sizing & Fit" (size recommendations, measurements, fit advice)
   - "General" (store hours, policies, general inquiries)

2. priority:
   - "P1" (Urgent): Severe crisis, financial fraud, extreme distress, abusive threat, prompt legal action
   - "P2" (High): Deducted payment without confirmation, cancellation request before dispatch, defective garment, frustrated customer
   - "P3" (Normal): Standard inquiry, sizing question, routine exchange, happy or calm inquiry

3. sentimentScore (0 to 100):
   - 0-29: Critical (furious, panicked, double-charged, screaming in Hinglish e.g. "paise wapas karo fraud company")
   - 30-49: Frustrated (annoyed, impatient e.g. "kitna time lagega yaar", "no response yet")
   - 50-74: Neutral (calm, factual inquiry e.g. "mera order status kya hai")
   - 75-100: Satisfied (polite, grateful e.g. "shukriya", "thank you so much")

4. sentimentLabel: "Critical", "Frustrated", "Neutral", or "Satisfied"
5. sentimentReason: 1 clear sentence explaining why the customer feels this way.
6. triageSummary: 1 clear sentence summarizing the root issue and recommended action.
"""

    llm = get_llm_provider()
    for attempt in range(2):
        try:
            res = llm.generate_structured(
                prompt=prompt,
                response_schema=TriageLLMOutput,
                system_instruction="You are an expert bilingual Indian e-commerce support triage system. Return valid structured JSON."
            )
            data: Dict[str, Any] = {}
            if hasattr(res, "model_dump"):
                data = res.model_dump()
            elif isinstance(res, dict):
                data = res
            elif isinstance(res, str):
                data = json.loads(res.strip())
            
            topic = sanitize_topic(data.get("topic"))
            priority = sanitize_priority(data.get("priority"))
            score = max(0, min(100, int(data.get("sentimentScore", 55))))
            label = data.get("sentimentLabel") or score_to_sentiment_label(score)
            reason = data.get("sentimentReason") or "Scored by Gemini triage classifier."
            summary = data.get("triageSummary") or f"Customer inquiring about {topic}."

            return {
                "topic": topic,
                "priority": priority,
                "sentimentScore": score,
                "sentimentLabel": label,
                "sentimentReason": reason,
                "triageSummary": summary,
                "success": True
            }
        except Exception as e:
            logger.warning(f"LLM triage attempt {attempt+1} failed: {e}")
            if attempt == 1:
                break

    # Fallback to deterministic rules
    fallback = deterministic_keyword_triage(full_text, current_priority=current_priority)
    fallback["success"] = False
    return fallback

def evaluate_and_triage_ticket(
    ticket: Ticket,
    customer: Optional[Customer],
    db_session: Any,
    trigger: str = "auto"
) -> Dict[str, Any]:
    """
    Full triage pipeline:
    1. Extracts messages and subject.
    2. Runs LLM classification (or deterministic fallback).
    3. Applies code-enforced hybrid guardrails (floors, VIP bump, monotonic increase).
    4. Mutates ticket in-place and recalculates SLA if priority changed.
    5. Deduplicates critical sentiment (<20) alerts.
    6. Emits TicketEvent and WebSocket updates.
    """
    # Build text
    msg_bodies = [m.body for m in ticket.messages] if ticket.messages else []
    combined_messages = "\n".join(msg_bodies)
    combined_text = f"{ticket.subject}\n{combined_messages}"
    cust_segment = customer.segment if customer else "New"

    # Step 1: LLM or deterministic
    raw_triage = triage_ticket_content(
        subject=ticket.subject,
        messages_text=combined_messages,
        customer_segment=cust_segment,
        current_priority=ticket.priority
    )

    # Step 2: Hybrid Rules & Floors
    guarded, rules = apply_hybrid_guardrails(ticket, customer, raw_triage, combined_text)

    # Step 3: Mutate Ticket
    old_priority = ticket.priority
    new_priority = guarded["priority"]

    if not ticket.topic_locked:
        ticket.topic = guarded["topic"]

    if not ticket.priority_locked:
        ticket.priority = new_priority
        ticket.priority_label = "Urgent" if new_priority == "P1" else ("High" if new_priority == "P2" else "Normal")

    ticket.sentiment_score = guarded["sentimentScore"]
    ticket.sentiment_label = guarded["sentimentLabel"]
    ticket.sentiment_reason = guarded["sentimentReason"]
    ticket.triage_summary = guarded["triageSummary"]
    ticket.updated_at = utc_now()

    # Step 4: Recompute SLA if priority changed
    if old_priority != new_priority:
        recalculate_ticket_sla(ticket)

    # Step 5: Check Critical Notification (< 20)
    if ticket.sentiment_score is not None and ticket.sentiment_score < 20 and ticket.status != "Resolved":
        # Deduplicate: check if a critical notification already exists for this ticket
        existing_notif = db_session.query(AdminNotification).filter(
            AdminNotification.ticket_id == ticket.id,
            AdminNotification.severity == "critical"
        ).first()

        if not existing_notif:
            notif = AdminNotification(
                id=f"NOTIF-{uuid.uuid4().hex[:6].upper()}",
                ticket_id=ticket.id,
                customer_name=ticket.customer_name,
                severity="critical",
                title=f"Critical Sentiment ({ticket.sentiment_score}/100): {ticket.customer_name}",
                reason=ticket.sentiment_reason or "Customer in severe distress.",
                sentiment_score=ticket.sentiment_score,
                read=False,
                created_at=utc_now()
            )
            db_session.add(notif)
            db_session.flush()
            safe_broadcast(manager.broadcast_urgent_notification(serialize_notification(notif)))

    # Step 6: Log TicketEvent
    rules_desc = f" (Rules: {', '.join(rules)})" if rules else ""
    event_reason = f"Triaged as {ticket.topic} | {ticket.priority} | Score {ticket.sentiment_score}{rules_desc}"
    evt = TicketEvent(
        id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=ticket.id,
        event_type="triaged",
        reason=event_reason,
        actor="gemini" if raw_triage.get("success") else "system",
        created_at=utc_now()
    )
    db_session.add(evt)
    db_session.commit()
    db_session.refresh(ticket)

    # Broadcast update to console
    safe_broadcast(manager.broadcast_ticket_updated(ticket.id, serialize_ticket(ticket)))

    return guarded
