import uuid
import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.entities import User, Product, OrderRecord, utc_now
from app.schemas.api_schemas import PlaceOrderRequest
from app.services.state_service import build_state, serialize_order
from app.routers.deps import require_auth

router = APIRouter(prefix="/api/orders", tags=["orders"])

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
