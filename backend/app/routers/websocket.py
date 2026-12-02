from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from typing import Optional
from app.database import SessionLocal
from app.models.entities import User
from app.services.realtime import manager
from app.services.auth_service import decode_access_token

router = APIRouter(tags=["websocket"])


@router.websocket("/ws")
async def websocket_endpoint(
    websocket: WebSocket,
    token: Optional[str] = Query(None)
):
    # Authenticate JWT token on connect; reject missing or invalid tokens
    if not token:
        await websocket.close(code=4001)
        return

    payload = decode_access_token(token)
    if not payload or not payload.get("id"):
        await websocket.close(code=4001)
        return

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.id == payload["id"]).first()
        if not user:
            await websocket.close(code=4001)
            return
        user_id = user.id
        user_role = user.role
        user_email = user.email
        user_customer_id = user.customer_id
    finally:
        db.close()

    await manager.connect(
        websocket,
        user_id=user_id,
        role=user_role,
        email=user_email,
        customer_id=user_customer_id,
    )
    try:
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)
