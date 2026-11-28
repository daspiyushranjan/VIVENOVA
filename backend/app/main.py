import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.database import init_db
from app.services.sla_monitor import sla_monitor_task
from app.routers import (
    auth, state, tickets, orders, knowledge, policy, notifications, websocket
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    monitor_task = asyncio.create_task(sla_monitor_task())
    try:
        yield
    finally:
        monitor_task.cancel()
        try:
            await monitor_task
        except asyncio.CancelledError:
            pass

app = FastAPI(
    title="DeskPilot API",
    description="Autonomous Customer Support Desk API",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/api/health", tags=["system"])
def health_check():
    return {"status": "ok", "app": "DeskPilot", "version": "1.0.0"}

# Include API Routers
app.include_router(auth.router)
app.include_router(state.router)
app.include_router(tickets.router)
app.include_router(orders.router)
app.include_router(knowledge.router)
app.include_router(policy.router)
app.include_router(notifications.router)
app.include_router(websocket.router)
