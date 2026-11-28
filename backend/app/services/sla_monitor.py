import asyncio
import logging
import uuid
from datetime import datetime, timezone
from app.database import SessionLocal
from app.models.entities import Ticket, AdminNotification, TicketEvent, utc_now
from app.services.sla import get_ticket_sla_progress
from app.services.realtime import manager, safe_broadcast
from app.services.state_service import serialize_ticket, serialize_notification

logger = logging.getLogger("deskpilot.sla_monitor")

def check_and_update_sla_breaches() -> int:
    """
    Synchronous sweep over open tickets.
    Creates warning notification at >= 80% SLA, breach notification at >= 100% SLA.
    Safe across app restarts via boolean flags on Ticket.
    """
    db = SessionLocal()
    updated_count = 0
    try:
        tickets = db.query(Ticket).filter(Ticket.status != "Resolved").all()
        now = datetime.now(timezone.utc)
        
        for t in tickets:
            progress = get_ticket_sla_progress(t, now_dt=now)
            
            # Check 80% warning
            if progress["is_warning"] and not t.sla_warning_sent:
                t.sla_warning_sent = True
                notif = AdminNotification(
                    id=f"NOTIF-{uuid.uuid4().hex[:6].upper()}",
                    ticket_id=t.id,
                    customer_name=t.customer_name,
                    severity="urgent",
                    title=f"SLA Warning (80% elapsed): Ticket {t.id}",
                    reason=f"Ticket {t.id} ({t.priority}) has reached 80% of its resolution SLA without resolution.",
                    sentiment_score=t.sentiment_score,
                    read=False,
                    created_at=utc_now()
                )
                db.add(notif)
                evt = TicketEvent(
                    id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
                    ticket_id=t.id,
                    event_type="sla_warning",
                    reason="Ticket reached 80% SLA threshold",
                    actor="system",
                    created_at=utc_now()
                )
                db.add(evt)
                db.commit()
                safe_broadcast(manager.broadcast_urgent_notification(serialize_notification(notif)))
                safe_broadcast(manager.broadcast_ticket_updated(t.id, serialize_ticket(t)))
                updated_count += 1
                logger.warning(f"SLA Warning created for Ticket {t.id}")

            # Check 100% breach
            if progress["is_breached"] and not t.sla_breached_sent:
                t.sla_breached_sent = True
                notif = AdminNotification(
                    id=f"NOTIF-{uuid.uuid4().hex[:6].upper()}",
                    ticket_id=t.id,
                    customer_name=t.customer_name,
                    severity="critical",
                    title=f"SLA BREACHED: Ticket {t.id}",
                    reason=f"Ticket {t.id} ({t.priority}) has breached its resolution SLA!",
                    sentiment_score=t.sentiment_score,
                    read=False,
                    created_at=utc_now()
                )
                db.add(notif)
                evt = TicketEvent(
                    id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
                    ticket_id=t.id,
                    event_type="sla_breached",
                    reason="Ticket reached 100% SLA threshold (Breached)",
                    actor="system",
                    created_at=utc_now()
                )
                db.add(evt)
                db.commit()
                safe_broadcast(manager.broadcast_urgent_notification(serialize_notification(notif)))
                safe_broadcast(manager.broadcast_ticket_updated(t.id, serialize_ticket(t)))
                updated_count += 1
                logger.error(f"SLA Breach recorded for Ticket {t.id}")
                
    except Exception as e:
        logger.error(f"Error during SLA monitor sweep: {e}")
        db.rollback()
    finally:
        db.close()
        
    return updated_count

async def sla_monitor_task():
    """Background asyncio worker running every 30 seconds."""
    logger.info("Starting background SLA monitor task (interval: 30s)")
    while True:
        try:
            check_and_update_sla_breaches()
        except Exception as e:
            logger.error(f"SLA monitor loop exception: {e}")
        await asyncio.sleep(30)
