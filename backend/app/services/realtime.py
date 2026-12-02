import json
import asyncio
import logging
from dataclasses import dataclass
from typing import List, Dict, Any, Optional
from fastapi import WebSocket

logger = logging.getLogger("deskpilot.realtime")


@dataclass
class ConnectedClient:
    websocket: WebSocket
    user_id: str
    role: str
    email: str
    customer_id: Optional[str] = None


class ConnectionManager:
    def __init__(self):
        self.active_connections: List[ConnectedClient] = []

    async def connect(
        self,
        websocket: WebSocket,
        user_id: str = "anon",
        role: str = "customer",
        email: str = "",
        customer_id: Optional[str] = None
    ):
        await websocket.accept()
        client = ConnectedClient(
            websocket=websocket,
            user_id=user_id,
            role=role,
            email=email.lower() if email else "",
            customer_id=customer_id,
        )
        self.active_connections.append(client)
        logger.info(f"WebSocket client connected (role={role}, user={user_id}). Total clients: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        before = len(self.active_connections)
        self.active_connections = [c for c in self.active_connections if c.websocket is not websocket]
        if len(self.active_connections) != before:
            logger.info(f"WebSocket client disconnected. Total clients: {len(self.active_connections)}")

    def _should_receive(
        self,
        client: ConnectedClient,
        customer_id: Optional[str] = None,
        customer_email: Optional[str] = None,
        admin_only: bool = False,
    ) -> bool:
        if client.role in ("admin", "agent"):
            return True
        if admin_only:
            return False
        if customer_id and client.customer_id and client.customer_id == customer_id:
            return True
        if customer_email and client.email and client.email == customer_email.lower():
            return True
        return False

    async def broadcast(
        self,
        event: str,
        data: Dict[str, Any],
        customer_id: Optional[str] = None,
        customer_email: Optional[str] = None,
        admin_only: bool = False,
    ):
        payload = json.dumps({"event": event, "data": data})
        dead_connections: List[WebSocket] = []
        for client in list(self.active_connections):
            if not self._should_receive(
                client,
                customer_id=customer_id,
                customer_email=customer_email,
                admin_only=admin_only,
            ):
                continue
            try:
                await client.websocket.send_text(payload)
            except Exception as e:
                logger.warning(f"Error broadcasting {event} to client {client.user_id}: {e}")
                dead_connections.append(client.websocket)

        for dead in dead_connections:
            self.disconnect(dead)

    async def broadcast_message_created(
        self,
        ticket_id: str,
        message: Dict[str, Any],
        customer_id: Optional[str] = None,
        customer_email: Optional[str] = None,
    ):
        await self.broadcast(
            "message.created",
            {"ticketId": ticket_id, "message": message},
            customer_id=customer_id,
            customer_email=customer_email,
            admin_only=False,
        )

    async def broadcast_ticket_updated(
        self,
        ticket_id: str,
        ticket_data: Dict[str, Any],
        customer_id: Optional[str] = None,
        customer_email: Optional[str] = None,
    ):
        cid = customer_id or ticket_data.get("customerId")
        cemail = customer_email or ticket_data.get("customerEmail")
        await self.broadcast(
            "ticket.updated",
            {"ticketId": ticket_id, "ticket": ticket_data},
            customer_id=cid,
            customer_email=cemail,
            admin_only=False,
        )

    async def broadcast_ticket_ai_suggested(
        self,
        ticket_id: str,
        ai_suggested_reply: str,
        ai_suggested_confidence: Optional[int],
        ai_grounded_sources: int,
        citations: Optional[List[Dict[str, Any]]] = None,
    ):
        await self.broadcast(
            "ticket.ai_suggested",
            {
                "ticketId": ticket_id,
                "aiSuggestedReply": ai_suggested_reply,
                "aiSuggestedConfidence": ai_suggested_confidence,
                "aiGroundedSources": ai_grounded_sources,
                "citations": citations or [],
            },
            admin_only=True,
        )

    async def broadcast_ticket_ai_typing(
        self,
        ticket_id: str,
        typing: bool,
        customer_id: Optional[str] = None,
        customer_email: Optional[str] = None,
    ):
        await self.broadcast(
            "ticket.ai_typing",
            {"ticketId": ticket_id, "typing": typing},
            customer_id=customer_id,
            customer_email=customer_email,
            admin_only=False,
        )

    async def broadcast_urgent_notification(self, notification_data: Dict[str, Any]):
        await self.broadcast(
            "notification.urgent",
            notification_data,
            admin_only=True,
        )


manager = ConnectionManager()


def safe_broadcast(coro):
    """Safely dispatches async WebSocket broadcasts whether in or out of an active event loop."""
    try:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            asyncio.create_task(coro)
        else:
            asyncio.run(coro)
    except Exception as e:
        logger.warning(f"safe_broadcast failed: {e}")
