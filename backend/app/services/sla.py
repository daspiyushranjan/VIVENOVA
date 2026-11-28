from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Optional
from app.config import settings
from app.models.entities import Ticket

# Target resolution SLAs measured from ticket creation
BASE_SLA_DURATIONS: Dict[str, timedelta] = {
    "P1": timedelta(minutes=30),   # 30 mins
    "P2": timedelta(hours=4),      # 4 hours
    "P3": timedelta(hours=24)      # 24 hours
}

def get_sla_scale() -> float:
    try:
        val = float(getattr(settings, "SLA_SCALE", 1.0))
        return val if val > 0 else 1.0
    except Exception:
        return 1.0

def get_sla_duration(priority: str) -> timedelta:
    base = BASE_SLA_DURATIONS.get(priority.upper(), timedelta(hours=24))
    scale = get_sla_scale()
    return timedelta(seconds=max(1.0, base.total_seconds() * scale))

def calculate_sla_due_at(created_at: datetime, priority: str) -> datetime:
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    duration = get_sla_duration(priority)
    return created_at + duration

def recalculate_ticket_sla(ticket: Ticket) -> datetime:
    """Recomputes sla_due_at when priority changes. Stops clock if resolved."""
    if ticket.status == "Resolved":
        return ticket.sla_due_at
    
    created_at = ticket.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
        
    ticket.sla_due_at = calculate_sla_due_at(created_at, ticket.priority)
    return ticket.sla_due_at

def get_ticket_sla_progress(ticket: Ticket, now_dt: Optional[datetime] = None) -> Dict[str, Any]:
    """
    Returns SLA progress ratio and flags:
    ratio >= 0.8: Warning threshold
    ratio >= 1.0: Breached threshold
    """
    if ticket.status == "Resolved":
        return {
            "elapsed_seconds": 0,
            "total_seconds": 0,
            "ratio": 0.0,
            "is_warning": False,
            "is_breached": False,
            "resolved": True
        }

    now = now_dt or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    created_at = ticket.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)

    total_seconds = get_sla_duration(ticket.priority).total_seconds()
    elapsed_seconds = (now - created_at).total_seconds()
    ratio = elapsed_seconds / total_seconds if total_seconds > 0 else 1.0

    return {
        "elapsed_seconds": elapsed_seconds,
        "total_seconds": total_seconds,
        "ratio": ratio,
        "is_warning": ratio >= 0.8,
        "is_breached": ratio >= 1.0,
        "resolved": False
    }
