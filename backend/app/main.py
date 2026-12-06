import asyncio
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.database import init_db
from app.services.sla_monitor import sla_monitor_task
from app.services.startup_check import get_health_status, run_startup_self_check
from app.utils.pii_redactor import PIIRedactingLogFilter
from app.routers import (
    auth, state, tickets, orders, knowledge, policy, notifications, websocket, analytics
)

# Attach PII redaction filter to all DeskPilot loggers
_pii_filter = PIIRedactingLogFilter()
logging.getLogger("deskpilot").addFilter(_pii_filter)
logging.getLogger("uvicorn").addFilter(_pii_filter)

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    run_startup_self_check(probe_network=True)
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
def health_check(probe: bool = True):
    return get_health_status(probe_llm=probe)

# Include API Routers
app.include_router(auth.router)
app.include_router(state.router)
app.include_router(tickets.router)
app.include_router(orders.router)
app.include_router(knowledge.router)
app.include_router(policy.router)
app.include_router(notifications.router)
app.include_router(websocket.router)
app.include_router(analytics.router)
