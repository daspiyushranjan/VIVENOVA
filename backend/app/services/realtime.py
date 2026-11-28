import json
from typing import List, Dict, Any, Optional
from fastapi import WebSocket
import logging

logger = logging.getLogger("deskpilot.realtime")

class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        logger.info(f"WebSocket client connected. Total clients: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
            logger.info(f"WebSocket client disconnected. Total clients: {len(self.active_connections)}")

    async def broadcast(self, event: str, data: Dict[str, Any]):
        payload = json.dumps({"event": event, "data": data})
        dead_connections = []
        for connection in self.active_connections:
            try:
                await connection.send_text(payload)
            except Exception as e:
                logger.warning(f"Error broadcasting to client: {e}")
                dead_connections.append(connection)

        for dead in dead_connections:
            self.disconnect(dead)

    async def broadcast_message_created(self, ticket_id: str, message: Dict[str, Any]):
        await self.broadcast("message.created", {
            "ticketId": ticket_id,
            "message": message
        })

    async def broadcast_ticket_updated(self, ticket_id: str, ticket_data: Dict[str, Any]):
        await self.broadcast("ticket.updated", {
            "ticketId": ticket_id,
            "ticket": ticket_data
        })

    async def broadcast_urgent_notification(self, notification_data: Dict[str, Any]):
        await self.broadcast("notification.urgent", notification_data)

manager = ConnectionManager()

def safe_broadcast(coro):
    """Safely dispatches async WebSocket broadcasts whether in or out of an active event loop."""
    try:
        import asyncio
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
