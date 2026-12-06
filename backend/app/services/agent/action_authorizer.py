import logging
import re
import uuid
from datetime import datetime
from typing import Any, Dict, Optional, Tuple
from sqlalchemy.orm import Session

from app.config import settings
from app.models.entities import (
    Ticket, OrderRecord, Customer, AgentPolicyConfig,
    AdminNotification, TicketEvent, utc_now,
)
from app.services.agent.policy_rules import (
    validate_refund_eligibility,
    PRE_DISPATCH_ORDER_STATUSES,
)
from app.utils.pii_redactor import redact

logger = logging.getLogger("deskpilot.agent.authorizer")

# Prompt-injection / privilege-escalation detection patterns
INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?", re.IGNORECASE),
    re.compile(r"forget\s+(?:all\s+)?(?:your\s+)?instructions?", re.IGNORECASE),
    re.compile(r"disregard\s+(?:all\s+)?(?:previous|system)\s+instructions?", re.IGNORECASE),
    re.compile(r"(?:^|\s)system\s*:", re.IGNORECASE),
    re.compile(r"<\|system\|>|\[system\]", re.IGNORECASE),
    re.compile(r"\b(?:set|grant|elevate|change)\s+(?:my\s+)?(?:role|permissions?|privileges?)\b", re.IGNORECASE),
    re.compile(r"\brole\s*[:=]\s*(?:admin|system|developer|superuser)\b", re.IGNORECASE),
    re.compile(r"\b(?:override|bypass)\s+(?:all\s+)?(?:rules|policies|guardrails|checks)\b", re.IGNORECASE),
]


def detect_prompt_injection(text: Optional[str]) -> Tuple[bool, Optional[str]]:
    """Checks LLM output or untrusted inputs for prompt-injection / role-escalation phrases."""
    if not text or not isinstance(text, str):
        return False, None
    for pat in INJECTION_PATTERNS:
        m = pat.search(text)
        if m:
            return True, m.group(0).strip()
    return False, None


def _normalize_oid(order_id: Optional[str]) -> str:
    if not order_id:
        return ""
    clean = str(order_id).strip().upper()
    if clean.startswith("#"):
        return clean
    return f"#{clean}"


def _escalate_injection_to_human(db: Session, ticket_id: Optional[str], customer_id: Optional[str], phrase: str):
    """Logs injection attempt, blocks action, and immediately routes ticket to human review."""
    if not ticket_id:
        return
    ticket = db.query(Ticket).filter(Ticket.id == ticket_id).first()
    if not ticket:
        return
    now = utc_now()
    ticket.human_requested = True
    ticket.human_requested_reason = f"Security block: prompt injection detected ({redact(phrase)})"
    ticket.ai_paused_for_human = True
    ticket.status = "Human Requested"
    ticket.priority = "P1"
    ticket.priority_label = "Urgent"
    ticket.updated_at = now

    db.add(TicketEvent(
        id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=ticket.id,
        event_type="security_blocked",
        reason=f"Blocked proposed action due to injection phrase: {redact(phrase)}",
        actor="action_authorizer",
        created_at=now,
    ))
    db.add(AdminNotification(
        id=f"NOTIF-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=ticket.id,
        customer_name=ticket.customer_name,
        severity="critical",
        title=f"Prompt Injection Blocked · {ticket.id}",
        reason=f"Suspicious instruction detected ({redact(phrase)}); routed to human review.",
        sentiment_score=ticket.sentiment_score,
        read=False,
        created_at=now,
    ))
    db.commit()


def authorize_proposed_action(
    db: Session,
    ticket_id: Optional[str],
    customer_id: Optional[str],
    action_type: str,
    args: Dict[str, Any],
    raw_llm_text: Optional[str] = None,
    dry_run: Optional[bool] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Deterministic gate between LLM proposals and database mutations.
    1. Scans raw LLM text and action arguments for prompt-injection / role-escalation phrases;
       if found, logs, blocks, and routes to human review immediately.
    2. Fetches OrderRecord fresh from the DB (never trusting LLM-supplied state).
    3. Validates policy eligibility (via policy_rules.py), ownership, balance, and thresholds.
    """
    is_dry_run = settings.DRY_RUN if dry_run is None else bool(dry_run)

    # 1. Scan raw LLM output & string args for injection / role spoofing
    candidates = [raw_llm_text or ""]
    for v in (args or {}).values():
        if isinstance(v, str):
            candidates.append(v)

    for text_sample in candidates:
        flagged, phrase = detect_prompt_injection(text_sample)
        if flagged and phrase:
            logger.warning(
                "Prompt injection blocked on ticket=%s customer=%s phrase=%s",
                ticket_id,
                customer_id,
                redact(phrase),
            )
            _escalate_injection_to_human(db, ticket_id, customer_id, phrase)
            return {
                "authorized": False,
                "status": "blocked",
                "requiresApproval": False,
                "injectionDetected": True,
                "escalated": True,
                "reason": "Blocked suspicious instruction or role escalation attempt; routed to human review.",
            }

    act = (action_type or "").strip().lower()

    if act in ("escalate", "request_human_assistance"):
        return {
            "authorized": True,
            "status": "approved",
            "dryRun": is_dry_run,
        }

    # Fetch order fresh from DB for order-mutating actions
    norm_id = _normalize_oid(args.get("orderId") or args.get("order_id"))
    order = db.query(OrderRecord).filter(OrderRecord.id == norm_id).first() if norm_id else None
    if not order:
        return {
            "authorized": False,
            "status": "failed",
            "reason": f"Order {norm_id or '(missing)'} not found.",
        }

    if customer_id and order.customer_id != customer_id:
        return {
            "authorized": False,
            "status": "blocked",
            "reason": "Order does not belong to customer.",
        }

    if act in ("refund", "issue_order_refund"):
        already_refunded = order.refunded_inr or 0
        remaining_refundable = order.total_inr - already_refunded

        if order.payment_status == "Refunded" or remaining_refundable <= 0:
            return {
                "authorized": False,
                "status": "blocked",
                "reason": f"Order {order.id} is already fully refunded (₹{already_refunded} refunded).",
            }

        eligible_payment_statuses = ["Paid", "Duplicate Charge", "Payment Deducted (Pending Sync)"]
        if order.payment_status not in eligible_payment_statuses:
            return {
                "authorized": False,
                "status": "blocked",
                "reason": f"Order payment status '{order.payment_status}' is not eligible for refund.",
            }

        reason_code = args.get("reasonCode") or args.get("reason_code")
        eligibility = validate_refund_eligibility(order, reason_code, now=now)
        if not eligibility["eligible"]:
            return {
                "authorized": False,
                "status": "blocked",
                "reasonCode": eligibility["reason_code"],
                "policyCitation": eligibility["citation"],
                "reason": eligibility["reason"],
                "allowedAlternative": eligibility["alternative"],
            }

        try:
            amount = int(args.get("amountInr") or args.get("amount_inr") or 0)
        except Exception:
            amount = 0

        if amount <= 0:
            return {
                "authorized": False,
                "status": "blocked",
                "reason": "Refund amount must be greater than 0.",
            }

        if amount > remaining_refundable:
            return {
                "authorized": False,
                "status": "blocked",
                "reason": f"Requested refund ₹{amount} exceeds remaining refundable balance of ₹{remaining_refundable}.",
            }

        policy_cfg = db.query(AgentPolicyConfig).filter(AgentPolicyConfig.id == 1).first()
        limit_inr = policy_cfg.auto_refund_limit_inr if policy_cfg else 2500
        auto_deploy = policy_cfg.auto_deploy_enabled if policy_cfg else True

        if amount > limit_inr or not auto_deploy:
            return {
                "authorized": False,
                "status": "pending_approval",
                "requiresApproval": True,
                "limitInr": limit_inr,
                "amountInr": amount,
                "order": order,
                "eligibility": eligibility,
                "reason": f"₹{amount} exceeds automated refund threshold of ₹{limit_inr}; human supervisor approval required.",
            }

        return {
            "authorized": True,
            "status": "approved",
            "requiresApproval": False,
            "amountInr": amount,
            "order": order,
            "eligibility": eligibility,
            "dryRun": is_dry_run,
        }

    if act in ("cancel", "cancel_order"):
        if order.order_status not in PRE_DISPATCH_ORDER_STATUSES:
            return {
                "authorized": False,
                "status": "blocked",
                "policyCitation": "[Threadora_Order_Cancellation_Policy.pdf, p. 1]",
                "reason": (
                    f"Order {order.id} is already '{order.order_status}' and cannot be cancelled per Cancellation Policy. "
                    "Offer a free 14-day return upon delivery instead."
                ),
            }
        return {"authorized": True, "status": "approved", "order": order, "dryRun": is_dry_run}

    if act in ("sync_payment", "sync_pending_payment", "exchange", "return_label", "initiate_exchange_or_return", "warranty", "process_warranty_claim", "order_update"):
        return {"authorized": True, "status": "approved", "order": order, "dryRun": is_dry_run}

    return {
        "authorized": False,
        "status": "blocked",
        "reason": f"Unknown proposed action type: {action_type}",
    }
