import uuid
import json
import logging
from datetime import timedelta, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.config import settings
from app.database import get_db
from app.models.entities import User, Product, OrderRecord, IdempotencyLog, utc_now
from app.schemas.api_schemas import (
    PlaceOrderRequest,
    ProcessRefundRequest,
    UpdateOrderRequest,
    CancelOrderRequest,
)
from app.services.agent.action_authorizer import authorize_proposed_action
from app.services.state_service import build_state, serialize_order
from app.routers.deps import require_auth, require_admin, require_strict_admin

logger = logging.getLogger("deskpilot.routers.orders")

router = APIRouter(prefix="/api/orders", tags=["orders"])


def _normalize_order_id(order_id: str) -> str:
    clean = str(order_id or "").strip().upper()
    return clean if clean.startswith("#") else f"#{clean}"


def _check_idempotency(db: Session, key: str, endpoint: str):
    existing = db.query(IdempotencyLog).filter(IdempotencyLog.key == key).first()
    if not existing:
        return None
    if existing.endpoint != endpoint:
        raise HTTPException(status_code=409, detail="Idempotency key already used for a different endpoint.")
    now = utc_now()
    created = existing.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    if (now - created) <= timedelta(hours=24):
        logger.info("Idempotency cache hit key=%s endpoint=%s", key, endpoint)
        return json.loads(existing.result_json)
    db.delete(existing)
    db.commit()
    return None

@router.post("")
def place_order(
    payload: PlaceOrderRequest,
    user: User = Depends(require_auth),
    db: Session = Depends(get_db)
):
    if not payload.items:
        raise HTTPException(status_code=400, detail="Order items cannot be empty.")

    now = utc_now()
    order_id = f"#VN-{uuid.uuid4().hex[:4].upper()}"

    order_items = []
    total_inr = 0

    for item in payload.items:
        prod = db.query(Product).filter(Product.id == item.productId).first()
        prod_name = prod.name if prod else "Custom Product"
        price = prod.price_inr if prod else 2000
        total_inr += price * item.quantity
        order_items.append({
            "productId": item.productId,
            "name": prod_name,
            "size": item.size,
            "quantity": item.quantity,
            "priceInr": price
        })

    order = OrderRecord(
        id=order_id,
        customer_id=user.customer_id or f"CUS-{uuid.uuid4().hex[:6].upper()}",
        customer_email=user.email,
        customer_name=user.name,
        total_inr=total_inr,
        payment_status="Paid",
        order_status="Packed · Ships Today",
        tracking_code=f"BD-{uuid.uuid4().hex[:7].upper()}-IN",
        refunded_inr=None,
        refund_reason=None,
        placed_at=now,
        items_json=json.dumps(order_items)
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    serialized = serialize_order(order)
    state = build_state(user, db)

    return {
        "order": serialized,
        "state": state
    }


@router.post("/{order_id}/refund")
def process_refund(
    order_id: str,
    payload: ProcessRefundRequest,
    user: User = Depends(require_strict_admin),
    db: Session = Depends(get_db)
):
    """
    Admin-only direct refund endpoint protected by idempotency_key (24h window),
    deterministic action_authorizer policy checks, and DRY_RUN mode.
    """
    norm_id = _normalize_order_id(order_id)
    endpoint_key = f"POST /api/orders/{norm_id}/refund"

    cached = _check_idempotency(db, payload.idempotency_key, endpoint_key)
    if cached is not None:
        return {**cached, "cached": True, "state": build_state(user, db)}

    auth = authorize_proposed_action(
        db=db,
        ticket_id=payload.ticketId,
        customer_id=None,
        action_type="refund",
        args={
            "orderId": norm_id,
            "amountInr": payload.amountInr,
            "reasonCode": payload.reasonCode,
            "reason": payload.reason,
        },
    )

    if auth["status"] == "failed":
        raise HTTPException(status_code=404, detail=auth.get("reason", "Order not found."))
    if auth["status"] == "blocked":
        raise HTTPException(status_code=400, detail=auth.get("reason", "Refund blocked by policy."))

    order = auth["order"]
    amount = int(auth["amountInr"])
    eligibility = auth["eligibility"]
    already_refunded = order.refunded_inr or 0

    if settings.DRY_RUN:
        logger.info(
            "[SIMULATED] process_refund order=%s amount=%s reasonCode=%s",
            order.id, amount, eligibility["reason_code"],
        )
        return {
            "simulated": True,
            "executed": True,
            "orderId": order.id,
            "refundedInr": already_refunded + amount,
            "paymentStatus": "Refunded",
            "reasonCode": eligibility["reason_code"],
            "policyCitation": eligibility["citation"],
            "order": serialize_order(order),
            "state": build_state(user, db),
        }

    now = utc_now()
    order.payment_status = "Refunded"
    order.order_status = "Refunded"
    order.refunded_inr = already_refunded + amount
    order.refund_reason = payload.reason or eligibility["reason"]
    order.refunded_at = now

    result_payload = {
        "simulated": False,
        "executed": True,
        "cached": False,
        "orderId": order.id,
        "refundedInr": order.refunded_inr,
        "paymentStatus": order.payment_status,
        "reasonCode": eligibility["reason_code"],
        "policyCitation": eligibility["citation"],
        "order": serialize_order(order),
    }
    db.add(IdempotencyLog(
        key=payload.idempotency_key,
        endpoint=endpoint_key,
        result_json=json.dumps(result_payload),
        created_at=now,
    ))
    db.commit()
    db.refresh(order)

    result_payload["order"] = serialize_order(order)
    return {**result_payload, "state": build_state(user, db)}


@router.patch("/{order_id}")
def update_order(
    order_id: str,
    payload: UpdateOrderRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    Order status/payment update endpoint requiring an idempotency_key (422 if missing)
    and honoring DRY_RUN simulation mode.
    """
    key = payload.idempotency_key
    norm_id = _normalize_order_id(order_id)
    endpoint_key = f"PATCH /api/orders/{norm_id}"

    cached = _check_idempotency(db, key, endpoint_key)
    if cached is not None:
        return {**cached, "cached": True, "state": build_state(user, db)}

    auth = authorize_proposed_action(
        db=db,
        ticket_id=None,
        customer_id=None,
        action_type="order_update",
        args={"orderId": norm_id},
    )
    if not auth["authorized"]:
        raise HTTPException(
            status_code=404 if auth["status"] == "failed" else 400,
            detail=auth.get("reason", "Order update blocked."),
        )

    order = auth["order"]
    if settings.DRY_RUN:
        logger.info(
            "[SIMULATED] update_order order=%s status=%s payment=%s",
            order.id, payload.orderStatus, payload.paymentStatus,
        )
        return {
            "simulated": True,
            "executed": True,
            "orderId": order.id,
            "orderStatus": payload.orderStatus or order.order_status,
            "paymentStatus": payload.paymentStatus or order.payment_status,
            "trackingCode": payload.trackingCode or order.tracking_code,
            "order": serialize_order(order),
            "state": build_state(user, db),
        }

    now = utc_now()
    if payload.orderStatus is not None:
        order.order_status = payload.orderStatus
    if payload.paymentStatus is not None:
        order.payment_status = payload.paymentStatus
    if payload.trackingCode is not None:
        order.tracking_code = payload.trackingCode

    db.commit()
    db.refresh(order)

    result_payload = {
        "simulated": False,
        "executed": True,
        "cached": False,
        "orderId": order.id,
        "orderStatus": order.order_status,
        "paymentStatus": order.payment_status,
        "trackingCode": order.tracking_code,
        "order": serialize_order(order),
    }
    db.add(IdempotencyLog(
        key=key,
        endpoint=endpoint_key,
        result_json=json.dumps(result_payload),
        created_at=now,
    ))
    db.commit()
    return {**result_payload, "state": build_state(user, db)}


@router.post("/{order_id}/cancel")
def cancel_order_endpoint(
    order_id: str,
    payload: CancelOrderRequest = CancelOrderRequest(),
    user: User = Depends(require_auth),
    db: Session = Depends(get_db)
):
    """Cancel pre-dispatch order through action_authorizer with DRY_RUN support."""
    norm_id = _normalize_order_id(order_id)
    scoped_customer = user.customer_id if user.role == "customer" else None

    if payload.idempotency_key:
        endpoint_key = f"POST /api/orders/{norm_id}/cancel"
        cached = _check_idempotency(db, payload.idempotency_key, endpoint_key)
        if cached is not None:
            return {**cached, "cached": True, "state": build_state(user, db)}

    auth = authorize_proposed_action(
        db=db,
        ticket_id=None,
        customer_id=scoped_customer,
        action_type="cancel",
        args={"orderId": norm_id, "reason": payload.reason},
    )
    if not auth["authorized"]:
        status_code = 404 if auth["status"] == "failed" else (403 if "does not belong" in (auth.get("reason") or "") else 400)
        raise HTTPException(status_code=status_code, detail=auth.get("reason", "Order cancellation blocked."))

    order = auth["order"]
    if settings.DRY_RUN:
        logger.info("[SIMULATED] cancel_order_endpoint order=%s", order.id)
        return {
            "simulated": True,
            "executed": True,
            "orderId": order.id,
            "orderStatus": "Cancelled",
            "paymentStatus": "Refunded" if order.payment_status in ["Paid", "Duplicate Charge"] else order.payment_status,
            "order": serialize_order(order),
            "state": build_state(user, db),
        }

    now = utc_now()
    order.order_status = "Cancelled"
    if order.payment_status in ["Paid", "Duplicate Charge"]:
        order.payment_status = "Refunded"
        order.refunded_inr = order.total_inr
        order.refunded_at = now
        order.refund_reason = payload.reason or "Customer requested order cancellation before dispatch"

    result_payload = {
        "simulated": False,
        "executed": True,
        "cached": False,
        "orderId": order.id,
        "orderStatus": order.order_status,
        "paymentStatus": order.payment_status,
        "order": serialize_order(order),
    }
    if payload.idempotency_key:
        db.add(IdempotencyLog(
            key=payload.idempotency_key,
            endpoint=f"POST /api/orders/{norm_id}/cancel",
            result_json=json.dumps(result_payload),
            created_at=now,
        ))
    db.commit()
    db.refresh(order)
    result_payload["order"] = serialize_order(order)
    return {**result_payload, "state": build_state(user, db)}
