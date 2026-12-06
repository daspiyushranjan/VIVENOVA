import json
import uuid
from datetime import timedelta
from app.config import settings
from app.database import SessionLocal
from app.models.entities import OrderRecord, IdempotencyLog, utc_now


def _auth_header(token: str):
    return {"Authorization": f"Bearer {token}"}


def _create_temp_refundable_order(db) -> OrderRecord:
    oid = f"#VN-T{uuid.uuid4().hex[:3].upper()}"
    order = OrderRecord(
        id=oid,
        customer_id="CUS-102",
        customer_email="ava.k@example.com",
        customer_name="Ava Kapoor",
        total_inr=2000,
        payment_status="Duplicate Charge",
        order_status="Packed · Ships Today",
        tracking_code=f"BD-{uuid.uuid4().hex[:6].upper()}-IN",
        refunded_inr=0,
        refund_reason=None,
        placed_at=utc_now(),
        items_json=json.dumps([{"productId": "P1", "name": "Test Knit", "size": "M", "quantity": 1, "priceInr": 2000}]),
    )
    db.add(order)
    db.commit()
    db.refresh(order)
    return order


def test_dry_run_refund_does_not_mutate_db(client, admin_token, monkeypatch):
    monkeypatch.setattr(settings, "DRY_RUN", True)
    db = SessionLocal()
    order = _create_temp_refundable_order(db)
    oid_param = order.id.lstrip("#")
    try:
        res = client.post(
            f"/api/orders/{oid_param}/refund",
            headers=_auth_header(admin_token),
            json={
                "idempotency_key": f"dry-ref-{uuid.uuid4().hex[:8]}",
                "amountInr": 1000,
                "reasonCode": "DUPLICATE_CHARGE",
                "reason": "Dry run test refund",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["simulated"] is True
        assert data["paymentStatus"] == "Refunded"

        db.expire_all()
        fresh = db.query(OrderRecord).filter(OrderRecord.id == order.id).first()
        assert fresh.payment_status == "Duplicate Charge"
        assert (fresh.refunded_inr or 0) == 0
    finally:
        db.query(OrderRecord).filter(OrderRecord.id == order.id).delete()
        db.commit()
        db.close()


def test_dry_run_order_update_does_not_mutate_db(client, admin_token, monkeypatch):
    monkeypatch.setattr(settings, "DRY_RUN", True)
    db = SessionLocal()
    order = _create_temp_refundable_order(db)
    oid_param = order.id.lstrip("#")
    try:
        res = client.patch(
            f"/api/orders/{oid_param}",
            headers=_auth_header(admin_token),
            json={
                "idempotency_key": f"dry-upd-{uuid.uuid4().hex[:8]}",
                "orderStatus": "Delivered",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["simulated"] is True
        assert data["orderStatus"] == "Delivered"

        db.expire_all()
        fresh = db.query(OrderRecord).filter(OrderRecord.id == order.id).first()
        assert fresh.order_status == "Packed · Ships Today"
    finally:
        db.query(OrderRecord).filter(OrderRecord.id == order.id).delete()
        db.commit()
        db.close()


def test_real_mode_refund_mutates_db(client, admin_token, monkeypatch):
    monkeypatch.setattr(settings, "DRY_RUN", False)
    db = SessionLocal()
    order = _create_temp_refundable_order(db)
    oid_param = order.id.lstrip("#")
    ikey = f"real-ref-{uuid.uuid4().hex[:8]}"
    try:
        res = client.post(
            f"/api/orders/{oid_param}/refund",
            headers=_auth_header(admin_token),
            json={
                "idempotency_key": ikey,
                "amountInr": 1000,
                "reasonCode": "DUPLICATE_CHARGE",
                "reason": "Real mode refund",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["simulated"] is False
        assert data["refundedInr"] == 1000

        db.expire_all()
        fresh = db.query(OrderRecord).filter(OrderRecord.id == order.id).first()
        assert fresh.payment_status == "Refunded"
        assert fresh.refunded_inr == 1000
    finally:
        db.query(IdempotencyLog).filter(IdempotencyLog.key == ikey).delete()
        db.query(OrderRecord).filter(OrderRecord.id == order.id).delete()
        db.commit()
        db.close()


def test_idempotency_first_executes_repeat_returns_cached_without_reexecuting(client, admin_token, monkeypatch):
    monkeypatch.setattr(settings, "DRY_RUN", False)
    db = SessionLocal()
    order = _create_temp_refundable_order(db)
    oid_param = order.id.lstrip("#")
    ikey = f"idem-ref-{uuid.uuid4().hex[:8]}"
    try:
        first = client.post(
            f"/api/orders/{oid_param}/refund",
            headers=_auth_header(admin_token),
            json={
                "idempotency_key": ikey,
                "amountInr": 1000,
                "reasonCode": "DUPLICATE_CHARGE",
            },
        )
        assert first.status_code == 200
        assert first.json()["cached"] is False
        assert first.json()["refundedInr"] == 1000

        # Repeat with same idempotency_key within 24h returns cached response rather than failing "already refunded"
        second = client.post(
            f"/api/orders/{oid_param}/refund",
            headers=_auth_header(admin_token),
            json={
                "idempotency_key": ikey,
                "amountInr": 1000,
                "reasonCode": "DUPLICATE_CHARGE",
            },
        )
        assert second.status_code == 200
        assert second.json()["cached"] is True
        assert second.json()["refundedInr"] == 1000

        db.expire_all()
        fresh = db.query(OrderRecord).filter(OrderRecord.id == order.id).first()
        assert fresh.refunded_inr == 1000
    finally:
        db.query(IdempotencyLog).filter(IdempotencyLog.key == ikey).delete()
        db.query(OrderRecord).filter(OrderRecord.id == order.id).delete()
        db.commit()
        db.close()


def test_idempotency_missing_key_returns_422(client, admin_token):
    db = SessionLocal()
    order = _create_temp_refundable_order(db)
    oid_param = order.id.lstrip("#")
    try:
        res_refund = client.post(
            f"/api/orders/{oid_param}/refund",
            headers=_auth_header(admin_token),
            json={"amountInr": 500, "reasonCode": "DUPLICATE_CHARGE"},
        )
        assert res_refund.status_code == 422

        res_patch = client.patch(
            f"/api/orders/{oid_param}",
            headers=_auth_header(admin_token),
            json={"orderStatus": "Shipped"},
        )
        assert res_patch.status_code == 422
    finally:
        db.query(OrderRecord).filter(OrderRecord.id == order.id).delete()
        db.commit()
        db.close()


def test_idempotency_expired_key_reexecutes_after_24h(client, admin_token, monkeypatch):
    monkeypatch.setattr(settings, "DRY_RUN", False)
    db = SessionLocal()
    order = _create_temp_refundable_order(db)
    oid_param = order.id.lstrip("#")
    ikey = f"stale-key-{uuid.uuid4().hex[:8]}"
    try:
        stale_entry = IdempotencyLog(
            key=ikey,
            endpoint=f"PATCH /api/orders/{order.id}",
            result_json=json.dumps({"orderId": order.id, "orderStatus": "OldCachedStatus"}),
            created_at=utc_now() - timedelta(hours=25),
        )
        db.add(stale_entry)
        db.commit()

        res = client.patch(
            f"/api/orders/{oid_param}",
            headers=_auth_header(admin_token),
            json={"idempotency_key": ikey, "orderStatus": "In Transit"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["cached"] is False
        assert data["orderStatus"] == "In Transit"
    finally:
        db.query(IdempotencyLog).filter(IdempotencyLog.key == ikey).delete()
        db.query(OrderRecord).filter(OrderRecord.id == order.id).delete()
        db.commit()
        db.close()
