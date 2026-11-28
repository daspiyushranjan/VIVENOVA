import logging
import uuid
from typing import Dict, Any, List, Optional, Tuple
from sqlalchemy.orm import Session

from app.models.entities import Ticket, TicketEvent, utc_now
from app.services.realtime import manager, safe_broadcast
from app.services.state_service import serialize_ticket

logger = logging.getLogger("deskpilot.routing")

# Configurable human agent roster with skills
AGENT_ROSTER: List[Dict[str, Any]] = [
    {
        "name": "Priya S.",
        "email": "priya.s@threadora.in",
        "role": "Support Lead",
        "skills": ["Billing & Refunds", "Cancellation", "General", "Payment Deducted (Pending Sync)"]
    },
    {
        "name": "Aakash Verma",
        "email": "aakash.v@threadora.in",
        "role": "Logistics Specialist",
        "skills": ["Order status", "Shipping & Delivery", "Orders & Shipping"]
    },
    {
        "name": "Neha Sharma",
        "email": "neha.s@threadora.in",
        "role": "Apparel Specialist",
        "skills": ["Returns & Exchanges", "Sizing & Fit", "Warranty"]
    }
]

DEFAULT_FALLBACK_AGENT = "Priya S."

def get_agent_load(db: Session, agent_name: str) -> int:
    """Calculates active urgent workload (open/pending P1 and P2 tickets) for an agent."""
    active_statuses = ["Open", "Human Requested", "Pending Approval"]
    urgent_priorities = ["P1", "P2"]
    count = db.query(Ticket).filter(
        Ticket.assigned_to == agent_name,
        Ticket.status.in_(active_statuses),
        Ticket.priority.in_(urgent_priorities)
    ).count()
    return count

def select_best_agent(db: Session, topic: str) -> Tuple[str, str, int]:
    """
    Selects human agent by:
    1. Skill match with ticket topic.
    2. Lowest active P1/P2 load among skill-matched agents.
    3. Fallback to lowest overall load or Priya S.
    Returns (agent_name, match_reason, load_count).
    """
    topic_clean = topic.strip().lower()
    matched_candidates: List[Dict[str, Any]] = []

    for agent in AGENT_ROSTER:
        for skill in agent["skills"]:
            if skill.lower() in topic_clean or topic_clean in skill.lower():
                matched_candidates.append(agent)
                break

    candidates_to_evaluate = matched_candidates if matched_candidates else AGENT_ROSTER

    scored = []
    for ag in candidates_to_evaluate:
        load = get_agent_load(db, ag["name"])
        scored.append((load, ag["name"], "skill_match" if ag in matched_candidates else "lowest_load_fallback"))

    # Sort by load ascending, then lead fallback
    scored.sort(key=lambda x: (x[0], 0 if x[1] == DEFAULT_FALLBACK_AGENT else 1))

    best_load, best_name, reason = scored[0]
    return best_name, reason, best_load

def route_ticket_to_human(
    ticket: Ticket,
    db: Session,
    reason: Optional[str] = None,
    actor: str = "system"
) -> str:
    """
    Routes an escalated or pending ticket to the best matching human agent.
    Mutates ticket.assigned_to, records TicketEvent, commits, and broadcasts update.
    """
    agent_name, match_type, load = select_best_agent(db, ticket.topic)
    old_assigned = ticket.assigned_to

    ticket.assigned_to = agent_name
    ticket.updated_at = utc_now()

    event_reason = f"Routed to {agent_name} ({match_type}, current load: {load} P1/P2 tickets). Trigger: {reason or 'Human escalation'}"
    evt = TicketEvent(
        id=f"EVT-{uuid.uuid4().hex[:6].upper()}",
        ticket_id=ticket.id,
        event_type="routed",
        reason=event_reason,
        actor=actor,
        created_at=utc_now()
    )
    db.add(evt)
    db.commit()
    db.refresh(ticket)

    logger.info(f"Ticket {ticket.id} routed from '{old_assigned}' to '{agent_name}' ({match_type})")
    safe_broadcast(manager.broadcast_ticket_updated(ticket.id, serialize_ticket(ticket)))

    return agent_name
