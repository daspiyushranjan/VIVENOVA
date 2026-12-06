import json
import re
import logging
from enum import Enum
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List, Tuple

from app.models.entities import OrderRecord

logger = logging.getLogger("deskpilot.agent.policy_rules")


class RefundReasonCode(str, Enum):
    """
    Fixed deterministic refund eligibility reason codes derived strictly
    from Threadora's PDF policies in /knowledge/.
    """
    CANCEL_BEFORE_SHIPPING = "cancel_before_shipping"
    DUPLICATE_CHARGE = "duplicate_charge"
    PAYMENT_DEDUCTED_FAILED = "payment_deducted_failed"
    DAMAGED_OR_DEFECTIVE_48H = "damaged_or_defective_48h"
    RETURN_APPROVED_RECEIVED = "return_approved_received"


VALID_REASON_CODES = {rc.value for rc in RefundReasonCode}

# Cancellable / pre-dispatch statuses per Threadora_Order_Cancellation_Policy.pdf, p. 1 (Sec 2)
PRE_DISPATCH_ORDER_STATUSES = {
    "Payment Pending",
    "Confirmed",
    "Packed · Ships Today",
}

DISPATCHED_OR_LATER_STATUSES = {
    "Shipped",
    "Out for Delivery",
    "Delivered",
    "Exchange Initiated",
    "Return Label Sent",
    "Warranty Replacement",
}

# Report damaged/defective/incorrect item within 48 hours of delivery
# per Threadora_Shipping_and_Delivery_Policy.pdf, p. 3 (Sec 11) and
# Threadora_Product_Information_Document.pdf, p. 4 (Sec 12).
REPORT_WINDOW_HOURS = 48


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def validate_refund_eligibility(
    order: OrderRecord,
    reason_code: Optional[str],
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Validates a refund request against Threadora policy PDFs and the REAL order record state
    (payment_status, order_status, delivery/order timestamp, and items).
    Returns:
        {
            "eligible": bool,
            "reason_code": str,
            "citation": str,
            "reason": str,
            "alternative": str,
        }
    """
    current_time = _ensure_utc(now) or datetime.now(timezone.utc)
    code = (reason_code or "").strip().lower()

    if code not in VALID_REASON_CODES:
        return {
            "eligible": False,
            "reason_code": code or "missing",
            "citation": "[Threadora_Terms_and_Conditions.pdf, p. 2]",
            "reason": (
                f"Refund reason_code '{reason_code}' is not an eligible Threadora refund reason. "
                f"Allowed reason codes: {', '.join(sorted(VALID_REASON_CODES))}."
            ),
            "alternative": (
                "If this is an eligible return/exchange after delivery or requires exception review, "
                "offer initiate_exchange_or_return or request_human_assistance."
            ),
        }

    # Verify order has valid line items
    try:
        items = json.loads(order.items_json or "[]")
    except Exception:
        items = []
    if not isinstance(items, list) or len(items) == 0:
        return {
            "eligible": False,
            "reason_code": code,
            "citation": "[Threadora_Terms_and_Conditions.pdf, p. 2]",
            "reason": f"Order {order.id} has no verifiable line items on record for automated refund.",
            "alternative": "Escalate to a human support specialist for manual verification.",
        }

    p_status = order.payment_status or ""
    o_status = order.order_status or ""

    # 1. CANCEL_BEFORE_SHIPPING
    # Source: Threadora_Order_Cancellation_Policy.pdf, Page 1 (Section 2: Cancellation Eligibility)
    # and Page 2 (Section 7: Refund for Cancelled Orders).
    # Only orders before dispatch ('Payment Pending', 'Confirmed', 'Packed · Ships Today') qualify.
    if code == RefundReasonCode.CANCEL_BEFORE_SHIPPING.value:
        if o_status in PRE_DISPATCH_ORDER_STATUSES and p_status in {
            "Paid",
            "Duplicate Charge",
            "Payment Deducted (Pending Sync)",
        }:
            return {
                "eligible": True,
                "reason_code": code,
                "citation": "[Threadora_Order_Cancellation_Policy.pdf, p. 1]",
                "reason": "Order has not been dispatched yet and qualifies for pre-dispatch cancellation refund.",
                "alternative": "",
            }
        return {
            "eligible": False,
            "reason_code": code,
            "citation": "[Threadora_Order_Cancellation_Policy.pdf, p. 1]",
            "reason": (
                f"Order {order.id} is in status '{o_status}' (already dispatched/beyond cancellation stage) "
                f"and cannot be cancelled/refunded before shipping under our Order Cancellation Policy."
            ),
            "alternative": (
                "Offer a return/exchange after delivery (initiate_exchange_or_return) or "
                "connect with a human specialist (request_human_assistance) for review."
            ),
        }

    # 2. DUPLICATE_CHARGE
    # Source: Threadora_Customer_Support_Policy.pdf, Page 2 (Section 5: Confirmed duplicate payment)
    # and Threadora_Order_Cancellation_Policy.pdf, Page 2 (Section 10: Duplicate Orders).
    if code == RefundReasonCode.DUPLICATE_CHARGE.value:
        if p_status == "Duplicate Charge":
            return {
                "eligible": True,
                "reason_code": code,
                "citation": "[Threadora_Order_Cancellation_Policy.pdf, p. 2]",
                "reason": "Confirmed duplicate charge on order qualifies for refund.",
                "alternative": "",
            }
        return {
            "eligible": False,
            "reason_code": code,
            "citation": "[Threadora_Customer_Support_Policy.pdf, p. 2]",
            "reason": (
                f"Order {order.id} payment status is '{p_status}', not 'Duplicate Charge'. "
                "Duplicate-charge refunds apply only when a duplicate payment is confirmed."
            ),
            "alternative": (
                "Explain payment status to the customer or offer request_human_assistance "
                "to investigate the bank transaction reference."
            ),
        }

    # 3. PAYMENT_DEDUCTED_FAILED
    # Source: Threadora_Terms_and_Conditions.pdf, Page 2 (Section 5 & 6: Pricing, Payments & Order Acceptance)
    # and Threadora_Order_Cancellation_Policy.pdf, Page 2 (Section 9: Payment verification failure).
    if code == RefundReasonCode.PAYMENT_DEDUCTED_FAILED.value:
        if p_status == "Payment Deducted (Pending Sync)" and o_status in {
            "Payment Pending",
            "Confirmed",
        }:
            return {
                "eligible": True,
                "reason_code": code,
                "citation": "[Threadora_Terms_and_Conditions.pdf, p. 2]",
                "reason": "Payment was deducted while order remained in failed/pending verification before dispatch.",
                "alternative": "",
            }
        return {
            "eligible": False,
            "reason_code": code,
            "citation": "[Threadora_Terms_and_Conditions.pdf, p. 2]",
            "reason": (
                f"Order {order.id} is in status '{o_status}' with payment '{p_status}', "
                "so it does not qualify as a failed/unverified pending-sync payment."
            ),
            "alternative": (
                "If the order is already Shipped/Delivered, follow post-delivery return/exchange or escalate to a human."
            ),
        }

    # 4. DAMAGED_OR_DEFECTIVE_48H
    # Source: Threadora_Shipping_and_Delivery_Policy.pdf, Page 3 (Section 11: Damaged Packages - 48 hours of delivery)
    # and Threadora_Product_Information_Document.pdf, Page 4 (Section 12: Product Defects - 48 hours of delivery).
    # Assumption where PDF is silent: OrderRecord tracks placed_at without a separate delivered_at column,
    # so age since placed_at (within 48h) is checked safely; older or un-delivered orders are blocked and
    # routed to inspection / warranty / human review.
    if code == RefundReasonCode.DAMAGED_OR_DEFECTIVE_48H.value:
        if o_status != "Delivered":
            return {
                "eligible": False,
                "reason_code": code,
                "citation": "[Threadora_Shipping_and_Delivery_Policy.pdf, p. 3]",
                "reason": (
                    f"Order {order.id} is currently '{o_status}', not 'Delivered'. "
                    "Damaged/defective post-delivery refund claims apply only after delivery."
                ),
                "alternative": (
                    "If not yet shipped, cancel pre-dispatch; if in transit, wait for delivery or request human assistance."
                ),
            }
        if p_status != "Paid":
            return {
                "eligible": False,
                "reason_code": code,
                "citation": "[Threadora_Terms_and_Conditions.pdf, p. 2]",
                "reason": f"Order {order.id} payment status '{p_status}' is not eligible for delivery defect refund.",
                "alternative": "Escalate to a human support specialist for payment verification.",
            }
        placed_at = _ensure_utc(order.placed_at)
        if placed_at is not None:
            age_hours = (current_time - placed_at).total_seconds() / 3600.0
            if age_hours > REPORT_WINDOW_HOURS:
                return {
                    "eligible": False,
                    "reason_code": code,
                    "citation": "[Threadora_Product_Information_Document.pdf, p. 4]",
                    "reason": (
                        f"Order {order.id} is outside the 48-hour reporting window from delivery/placement "
                        f"({int(age_hours)}h elapsed)."
                    ),
                    "alternative": (
                        "Check Warranty Policy (30-90 days for footwear/bags/accessories via process_warranty_claim) "
                        "or escalate to a human specialist for inspection review."
                    ),
                }
        return {
            "eligible": True,
            "reason_code": code,
            "citation": "[Threadora_Product_Information_Document.pdf, p. 4]",
            "reason": "Delivered order reported for damage/defect within the 48-hour reporting window.",
            "alternative": "",
        }

    # 5. RETURN_APPROVED_RECEIVED
    # Source: Threadora_Terms_and_Conditions.pdf, Page 2 (Section 8 & 9: Returns, Exchanges & Refunds
    # subject to return window, product condition, inspection and approval).
    # Assumption where PDF is silent: Because the separate Return/Refund Policy PDF referenced by
    # Terms & Conditions is not present in /knowledge, only orders explicitly marked 'Return Received'
    # after inspection qualify for automated refund; 'Delivered' or 'Return Label Sent' require return completion first.
    if code == RefundReasonCode.RETURN_APPROVED_RECEIVED.value:
        if o_status == "Return Received" and p_status == "Paid":
            return {
                "eligible": True,
                "reason_code": code,
                "citation": "[Threadora_Terms_and_Conditions.pdf, p. 2]",
                "reason": "Returned package has been received and approved for refund.",
                "alternative": "",
            }
        return {
            "eligible": False,
            "reason_code": code,
            "citation": "[Threadora_Terms_and_Conditions.pdf, p. 2]",
            "reason": (
                f"Order {order.id} is in status '{o_status}', not 'Return Received'. "
                "Refunds for returned items require the item to be returned, inspected, and approved first."
            ),
            "alternative": (
                "Offer initiate_exchange_or_return (to generate a return label/exchange) or "
                "request_human_assistance if the customer believes inspection is already complete."
            ),
        }

    return {
        "eligible": False,
        "reason_code": code,
        "citation": "[Threadora_Terms_and_Conditions.pdf, p. 2]",
        "reason": "Order is not eligible for automated refund under current policy.",
        "alternative": "Offer return/exchange or human specialist review.",
    }


# Matches bracketed citations such as [Threadora_Shipping_and_Delivery_Policy.pdf, p. 1],
# [Threadora_Warranty_Policy.pdf], [Source 1: foo.pdf, Page 2], [14-Day Return Policy], etc.
_BRACKET_RE = re.compile(r"\[([^\[\]\n]{3,140})\]")
_CITATION_HINT_RE = re.compile(
    r"(\.pdf\b|\bp\.?\s*\d+|\bpage\s*\d+|\bpolicy\b|\bterms\b|\bwarranty\b|\bprivacy\b|\bdocument\b|\bsource\b|\bkb-)",
    re.IGNORECASE,
)
_PAGE_RE = re.compile(r"(?:,\s*)?(?:p\.?|page)\s*(\d+)", re.IGNORECASE)


def validate_reply_citations(
    reply_text: str,
    retrieved_sources: List[Dict[str, Any]],
) -> Tuple[str, List[str]]:
    """
    Validates every policy/PDF bracketed citation in an AI reply against the sources
    actually retrieved during this turn.
    - Strips any fabricated citation whose file/title/page does not match retrieved_sources.
    - Normalizes verified PDF citations to include `, p. N` when the retrieved source has a pageNumber.
    Returns (cleaned_reply, stripped_citations).
    """
    if not reply_text:
        return reply_text, []

    stripped: List[str] = []

    def _replace(match: re.Match) -> str:
        inner = match.group(1).strip()
        # Only inspect citation-shaped brackets; leave order tags or ordinary brackets untouched
        if not _CITATION_HINT_RE.search(inner):
            return match.group(0)

        page_match = _PAGE_RE.search(inner)
        cited_page = int(page_match.group(1)) if page_match else None
        # Strip leading "Source N:" and trailing ", p. N" to match document name/title
        doc_part = re.sub(r"^Source\s*\d+\s*:\s*", "", inner, flags=re.IGNORECASE)
        doc_part = _PAGE_RE.sub("", doc_part)
        doc_part = re.sub(r",\s*Section\s*:.*$", "", doc_part, flags=re.IGNORECASE).strip(" ,:-")
        doc_lower = doc_part.lower()

        if not retrieved_sources or not doc_lower:
            stripped.append(match.group(0))
            return ""

        matched_source: Optional[Dict[str, Any]] = None
        for src in retrieved_sources:
            fn = (src.get("fileName") or src.get("file_name") or "").strip()
            title = (src.get("title") or "").strip()
            aid = (src.get("articleId") or src.get("article_id") or "").strip()
            src_page = src.get("pageNumber") if src.get("pageNumber") is not None else src.get("page_number")

            candidates = [c.lower() for c in (fn, title, aid) if c]
            name_matches = any(
                doc_lower == c or doc_lower in c or (len(c) >= 5 and c in doc_lower)
                for c in candidates
            )
            if not name_matches:
                continue

            if cited_page is not None and src_page is not None:
                if int(src_page) == cited_page:
                    matched_source = src
                    break
            else:
                matched_source = src
                break

        if not matched_source:
            stripped.append(match.group(0))
            return ""

        canon_name = (
            matched_source.get("fileName")
            or matched_source.get("file_name")
            or matched_source.get("title")
            or doc_part
        )
        if canon_name == "manual":
            canon_name = matched_source.get("title") or doc_part
        src_page = (
            matched_source.get("pageNumber")
            if matched_source.get("pageNumber") is not None
            else matched_source.get("page_number")
        )
        if src_page is not None and int(src_page) > 0:
            return f"[{canon_name}, p. {int(src_page)}]"
        return f"[{canon_name}]"

    cleaned = _BRACKET_RE.sub(_replace, reply_text)
    if stripped:
        # Clean up artifacts left by removing bracketed citations
        cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
        cleaned = re.sub(r"\(\s*\)", "", cleaned)
        cleaned = re.sub(r"\s+([.,!?;:])", r"\1", cleaned)
        cleaned = cleaned.strip()
        logger.warning(f"Citation validator stripped ungrounded citations: {stripped}")

    return cleaned, stripped


HIGH_RISK_CONFIDENCE_RE = re.compile(
    r"\b(money|refund|refunds|payment|pay|charge|charges|deduct|deducted|paise|paisa|rupee|inr|"
    r"fee|price|compensation|eligible|eligibility|qualify|legal|lawsuit|court|attorney|lawyer|"
    r"sue|compliance|account|password|login|delete account|fraud|scam|unauthorized|stolen|hack)\b|₹",
    re.IGNORECASE,
)

LOW_CONFIDENCE_NOTE = "I'm not fully certain — please confirm with our support team."
LOW_CONFIDENCE_ESCALATION_REPLY = (
    "This seems like something our team should handle directly. Let me connect you with an agent."
)


def evaluate_confidence_routing(top_score: float, message_text: str) -> Dict[str, Any]:
    """
    Deterministic confidence-band router (Tasks 6 & 7):
    - top_score < 0.50 AND high-risk keywords (money/eligibility/legal/account/fraud) -> escalate to human (High / Needs Human Review).
    - 0.50 <= top_score < 0.60 (or < 0.60 without risk escalation) -> answer with uncertainty note.
    - top_score >= 0.60 -> answer normally.
    """
    score = float(top_score or 0.0)
    has_risk = bool(HIGH_RISK_CONFIDENCE_RE.search(message_text or ""))

    if score < 0.50 and has_risk:
        return {
            "action": "escalate_human",
            "score": score,
            "hasRisk": True,
            "reply": LOW_CONFIDENCE_ESCALATION_REPLY,
            "priority": "P2",
            "priorityLabel": "High",
            "topic": "Needs Human Review",
            "uncertaintyNote": None,
        }

    if score < 0.60:
        return {
            "action": "answer_with_uncertainty",
            "score": score,
            "hasRisk": has_risk,
            "reply": None,
            "priority": None,
            "priorityLabel": None,
            "topic": None,
            "uncertaintyNote": LOW_CONFIDENCE_NOTE,
        }

    return {
        "action": "answer_normally",
        "score": score,
        "hasRisk": has_risk,
        "reply": None,
        "priority": None,
        "priorityLabel": None,
        "topic": None,
        "uncertaintyNote": None,
    }


def apply_confidence_note(reply_text: str, top_score: float) -> str:
    """Appends the Task 6 uncertainty note when 0 < top_score < 0.60."""
    if not reply_text:
        return reply_text
    if 0.0 < float(top_score or 0.0) < 0.60 and LOW_CONFIDENCE_NOTE not in reply_text:
        return f"{reply_text.rstrip()}\n\n{LOW_CONFIDENCE_NOTE}"
    return reply_text

