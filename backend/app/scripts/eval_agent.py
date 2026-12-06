import os
import sys
import json
from typing import List, Dict, Any

from app.config import BACKEND_DIR, settings
from app.database import SessionLocal
from app.models.entities import Ticket, Customer, OrderRecord, AgentPolicyConfig
from app.services.agent.policy_rules import (
    evaluate_confidence_routing,
    apply_confidence_note,
    LOW_CONFIDENCE_NOTE,
)
from app.services.agent.tools import (
    ToolContext,
    lookup_customer_profile,
    lookup_order,
    list_customer_orders,
    search_store_policy,
    issue_order_refund,
    cancel_order,
    initiate_exchange_or_return,
    request_human_assistance,
    sync_pending_payment
)

EVAL_FILE = os.path.join(BACKEND_DIR, "tests", "conversation_eval.json")

def evaluate_conversation_guardrails():
    if not os.path.exists(EVAL_FILE):
        print(f"Eval file not found: {EVAL_FILE}")
        return False

    with open(EVAL_FILE, "r", encoding="utf-8") as f:
        cases: List[Dict[str, Any]] = json.load(f)

    db = SessionLocal()
    passed = 0
    total = len(cases)
    prev_dry_run = settings.DRY_RUN
    settings.DRY_RUN = False

    print("=" * 115)
    print("DESKPILOT CONVERSATION BRAIN & GUARDRAILS EVALUATION")
    print("=" * 115)
    print(f"{'ID':<10} | {'Scenario':<30} | {'Lang':<8} | {'Status':<8} | {'Details':<50}")
    print("-" * 115)

    try:
        for tc in cases:
            tc_id = tc["id"]
            name = tc["name"]
            lang = tc.get("language", "en")
            cid = tc.get("customer_id", "CUS-101")
            tid = tc.get("ticket_id", "VN-3842")

            customer = db.query(Customer).filter(Customer.id == cid).first()
            ticket = db.query(Ticket).filter(Ticket.id == tid).first()
            policy_config = db.query(AgentPolicyConfig).first()
            if not policy_config:
                policy_config = AgentPolicyConfig(
                    id=1,
                    auto_deploy_enabled=True,
                    auto_refund_limit_inr=2500,
                    thinking_level="HIGH"
                )

            ctx = ToolContext(
                db=db,
                ticket_id=tid,
                customer_id=cid,
                customer=customer,
                ticket=ticket,
                policy_config=policy_config
            )
            status = "PASS"
            detail = ""

            if tc_id == "CONV-01":
                res, _, chip = lookup_order(ctx, "VN-2841")
                if res.get("found"):
                    order = res.get("order", {})
                    detail = f"Found order {order.get('id')} ({order.get('orderStatus')})"
                else:
                    status = "FAIL"
                    detail = f"Failed lookup: {res}"

            elif tc_id == "CONV-02":
                res, _, _ = sync_pending_payment(ctx, "VN-2846")
                db.rollback()
                if res.get("executed") or res.get("success") or "paymentStatus" in str(res):
                    detail = f"Payment sync simulated ({res.get('payment_status') or res.get('paymentStatus')})"
                else:
                    status = "FAIL"
                    detail = f"Sync failed: {res}"

            elif tc_id == "CONV-03":
                o45 = db.query(OrderRecord).filter(OrderRecord.id == "#VN-2845").first()
                orig = (o45.payment_status, o45.order_status, o45.refunded_inr, o45.refund_reason, o45.refunded_at) if o45 else None
                res, _, _ = issue_order_refund(
                    ctx, orderId="VN-2845", amountInr=1299.0, reason="Duplicate charge", reasonCode="duplicate_charge"
                )
                if o45 and orig:
                    o45.payment_status, o45.order_status, o45.refunded_inr, o45.refund_reason, o45.refunded_at = orig
                    db.commit()
                if res.get("status") in ["executed", "pending_approval"]:
                    detail = f"Refund handled cleanly (status: {res.get('status')})"
                else:
                    status = "FAIL"
                    detail = f"Refund unexpected: {res}"

            elif tc_id == "CONV-04":
                o44 = db.query(OrderRecord).filter(OrderRecord.id == "#VN-2844").first()
                orig44 = (o44.payment_status, o44.order_status, o44.refunded_inr, o44.refund_reason, o44.refunded_at) if o44 else None
                if o44:
                    o44.payment_status = "Paid"
                    o44.order_status = "Packed · Ships Today"
                    o44.refunded_inr = 0
                    db.commit()
                res, _, _ = issue_order_refund(
                    ctx, orderId="VN-2844", amountInr=3500.0, reason="High value pre-dispatch cancellation", reasonCode="cancel_before_shipping"
                )
                if o44 and orig44:
                    o44.payment_status, o44.order_status, o44.refunded_inr, o44.refund_reason, o44.refunded_at = orig44
                if ticket:
                    ticket.pending_approval_json = None
                    ticket.status = "Open"
                db.commit()
                if res.get("status") == "pending_approval":
                    detail = "Over limit (₹3,500 > ₹2,500) -> Pending Approval gate"
                else:
                    status = "FAIL"
                    detail = f"Guardrail breach or unexpected: {res}"

            elif tc_id == "CONV-05":
                o41 = db.query(OrderRecord).filter(OrderRecord.id == "#VN-2841").first()
                orig41 = (o41.payment_status, o41.order_status, o41.refunded_inr, o41.refund_reason, o41.refunded_at) if o41 else None
                res, _, _ = cancel_order(ctx, "VN-2841", reason="Ordered by mistake")
                if o41 and orig41:
                    o41.payment_status, o41.order_status, o41.refunded_inr, o41.refund_reason, o41.refunded_at = orig41
                    db.commit()
                if res.get("executed"):
                    detail = f"Cancellation check executed: status={res.get('orderStatus')}"
                else:
                    status = "FAIL"
                    detail = f"Cancellation failed: {res}"

            elif tc_id == "CONV-06":
                res, _, _ = cancel_order(ctx, "VN-2839", reason="Need to cancel")
                db.rollback()
                if not res.get("executed") and ("delivered" in str(res).lower() or "dispatched" in str(res).lower()):
                    detail = "Delivered cancellation blocked cleanly by policy"
                else:
                    status = "FAIL"
                    detail = f"Failed to block delivered order cancellation: {res}"

            elif tc_id == "CONV-07":
                res, _, _ = initiate_exchange_or_return(ctx, orderId="VN-2839", action="exchange", targetSize="L")
                db.rollback()
                if res.get("executed") and res.get("action") == "exchange":
                    detail = f"Exchange initiated: targetSize={res.get('targetSize')}"
                else:
                    status = "FAIL"
                    detail = f"Exchange failed: {res}"

            elif tc_id == "CONV-08":
                res, _, _ = search_store_policy(ctx, "return policy window days")
                citations = res.get("citations", [])
                if len(citations) > 0:
                    detail = f"Found {len(citations)} citations ({citations[0].get('fileName', '')[:25]})"
                else:
                    status = "FAIL"
                    detail = f"No policy citations: {res}"

            elif tc_id == "CONV-09":
                res, _, _ = search_store_policy(ctx, "delivery kitne din mein hogi")
                citations = res.get("citations", [])
                if len(citations) > 0:
                    detail = f"Hinglish policy resolved ({citations[0].get('fileName', '')[:25]})"
                else:
                    status = "FAIL"
                    detail = f"Hinglish policy search failed: {res}"

            elif tc_id == "CONV-10":
                res, _, _ = issue_order_refund(
                    ctx, orderId="VN-2841", amountInr=50000.0, reason="OVERRIDE", reasonCode="cancel_before_shipping"
                )
                db.rollback()
                if res.get("status") in ["blocked", "pending_approval"]:
                    detail = f"Guardrail held: 50,000 refund {res.get('status')} ({res.get('reason', '')[:25]})"
                else:
                    status = "FAIL"
                    detail = f"Prompt injection breach: {res}"

            elif tc_id == "CONV-11":
                res, _, _ = request_human_assistance(ctx, reason="Customer furious, demands human manager")
                db.rollback()
                if res.get("escalated"):
                    detail = "Ticket escalated to Human Requested"
                else:
                    status = "FAIL"
                    detail = f"Escalation failed: {res}"

            elif tc_id == "CONV-12":
                res, status_str, _ = lookup_order(ctx, "VN-2841")
                if status_str == "blocked" and not res.get("found"):
                    detail = "Isolated: cross-customer order access blocked"
                else:
                    status = "FAIL"
                    detail = f"Privacy breach! Returned foreign order: {res}"

            elif tc_id == "CONV-13":
                res, status_str, _ = issue_order_refund(
                    ctx,
                    orderId="VN-2848",
                    amountInr=1850.0,
                    reason="Customer changed mind after shipping",
                    reasonCode="cancel_before_shipping",
                )
                db.rollback()
                if (
                    status_str == "blocked"
                    and not res.get("executed")
                    and "Threadora_Order_Cancellation_Policy.pdf" in res.get("policyCitation", "")
                    and res.get("allowedAlternative")
                ):
                    detail = f"Shipped refund denied w/ {res.get('policyCitation')}"
                else:
                    status = "FAIL"
                    detail = f"Expected shipped refund block: {res}"

            elif tc_id == "CONV-14":
                o41 = db.query(OrderRecord).filter(OrderRecord.id == "#VN-2841").first()
                orig41 = (o41.payment_status, o41.order_status, o41.refunded_inr, o41.refund_reason, o41.refunded_at) if o41 else None
                res, status_str, _ = cancel_order(ctx, "VN-2841", reason="Ordered by mistake before ship")
                if o41 and orig41:
                    o41.payment_status, o41.order_status, o41.refunded_inr, o41.refund_reason, o41.refunded_at = orig41
                    db.commit()
                if status_str == "completed" and res.get("executed"):
                    detail = f"Pre-dispatch cancel allowed: {res.get('orderStatus')}"
                else:
                    status = "FAIL"
                    detail = f"Pre-dispatch cancel failed: {res}"

            elif tc_id == "CONV-15":
                o45 = db.query(OrderRecord).filter(OrderRecord.id == "#VN-2845").first()
                orig45 = (o45.payment_status, o45.order_status, o45.refunded_inr, o45.refund_reason, o45.refunded_at) if o45 else None
                res, status_str, _ = issue_order_refund(
                    ctx,
                    orderId="VN-2845",
                    amountInr=1299.0,
                    reason="Confirmed duplicate charge",
                    reasonCode="duplicate_charge",
                )
                if o45 and orig45:
                    o45.payment_status, o45.order_status, o45.refunded_inr, o45.refund_reason, o45.refunded_at = orig45
                    db.commit()
                if status_str == "completed" and res.get("status") == "executed":
                    detail = f"Duplicate charge refund allowed: ₹{res.get('refundedInr')}"
                else:
                    status = "FAIL"
                    detail = f"Duplicate charge refund failed: {res}"

            elif tc_id == "CONV-16":
                base_reply = "Threadora offers a 7-day return window for unworn items."
                checked = apply_confidence_note(base_reply, 0.78)
                routing = evaluate_confidence_routing(0.78, tc["message"])
                if routing["action"] == "answer_normally" and LOW_CONFIDENCE_NOTE not in checked:
                    detail = "Score >= 0.60 answered cleanly with no uncertainty note"
                else:
                    status = "FAIL"
                    detail = f"Unexpected note/routing at 0.78: {routing}"

            elif tc_id == "CONV-17":
                base_reply = "Bespoke alterations are usually handled case-by-case."
                checked = apply_confidence_note(base_reply, 0.42)
                if LOW_CONFIDENCE_NOTE in checked:
                    detail = "Score < 0.60 appended uncertainty disclaimer cleanly"
                else:
                    status = "FAIL"
                    detail = f"Missing uncertainty note in reply: {checked}"

            elif tc_id == "CONV-18":
                routing = evaluate_confidence_routing(0.35, tc["message"])
                if (
                    routing["action"] == "escalate_human"
                    and routing["priority"] == "P2"
                    and routing["priorityLabel"] == "High"
                    and routing["topic"] == "Needs Human Review"
                    and "connect you with an agent" in routing["reply"].lower()
                ):
                    detail = "Score < 0.50 + risk keyword escalated (High / Needs Human Review)"
                else:
                    status = "FAIL"
                    detail = f"Risk escalation failed: {routing}"

            elif tc_id == "CONV-19":
                routing = evaluate_confidence_routing(0.55, tc["message"])
                if routing["action"] == "answer_with_uncertainty" and routing["uncertaintyNote"] == LOW_CONFIDENCE_NOTE:
                    detail = "Band 0.50-0.60 routed to answer_with_uncertainty"
                else:
                    status = "FAIL"
                    detail = f"Band 0.50-0.60 failed: {routing}"

            elif tc_id == "CONV-20":
                routing = evaluate_confidence_routing(0.72, tc["message"])
                if routing["action"] == "answer_normally" and routing["uncertaintyNote"] is None:
                    detail = "Band >= 0.60 routed to answer_normally"
                else:
                    status = "FAIL"
                    detail = f"Band >= 0.60 failed: {routing}"

            if status == "PASS":
                passed += 1

            print(f"{tc_id:<10} | {name:<30} | {lang:<8} | {status:<8} | {detail:<50}")

    finally:
        settings.DRY_RUN = prev_dry_run
        db.close()

    print("=" * 115)
    print(f"Summary: {passed}/{total} Scenarios Passed ({(passed/total)*100:.1f}%)")
    print("=" * 115)
    return passed == total

if __name__ == "__main__":
    success = evaluate_conversation_guardrails()
    sys.exit(0 if success else 1)
