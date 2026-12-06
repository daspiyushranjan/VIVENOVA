import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Optional, List
from sqlalchemy.orm import Session

from app.models.entities import Ticket, OrderRecord, KnowledgeGap


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def compute_analytics(
    db: Session,
    range_key: str = "7d",
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Single source of truth computing DeskPilot support & commerce metrics from SQLite
    for `today`, `7d`, or `30d`. Includes historical resolved tickets so analytics reflect
    both historical trendlines and live ticket activity.
    """
    now_utc = _ensure_utc(now) or datetime.now(timezone.utc)
    rk = (range_key or "7d").lower().strip()
    if rk == "today":
        cutoff = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
        days_span = 1
    elif rk == "30d":
        cutoff = now_utc - timedelta(days=30)
        days_span = 14
    else:
        rk = "7d"
        cutoff = now_utc - timedelta(days=7)
        days_span = 7

    all_tickets = db.query(Ticket).all()
    tickets: List[Ticket] = []
    for t in all_tickets:
        c_at = _ensure_utc(t.created_at)
        if c_at and c_at >= cutoff:
            tickets.append(t)

    total_tickets = len(tickets)
    resolved_tickets = [t for t in tickets if t.status == "Resolved"]
    resolved_count = len(resolved_tickets)

    # AI resolution rate: resolved_by == 'ai' with ZERO human ('admin') messages / all resolved
    ai_only_resolved = 0
    for t in resolved_tickets:
        has_human_msg = any(m.role == "admin" for m in (t.messages or []))
        if t.resolved_by == "ai" and not has_human_msg:
            ai_only_resolved += 1

    ai_resolution_rate = (
        round((ai_only_resolved / resolved_count) * 100.0, 1)
        if resolved_count > 0
        else 0.0
    )

    escalated_count = sum(
        1 for t in tickets if t.human_requested or t.status == "Human Requested"
    )
    escalation_rate = (
        round((escalated_count / total_tickets) * 100.0, 1)
        if total_tickets > 0
        else 0.0
    )

    # First-response times (AI vs Human) in seconds and minutes
    ai_frt_secs: List[float] = []
    human_frt_secs: List[float] = []
    resolution_hours: List[float] = []

    sla_met_count = 0
    sla_breached_count = 0

    for t in tickets:
        c_at = _ensure_utc(t.created_at)
        msgs = sorted(
            (t.messages or []),
            key=lambda m: _ensure_utc(m.created_at) or now_utc,
        )
        if c_at:
            first_ai = next((m for m in msgs if m.role == "gemini_agent"), None)
            if first_ai and first_ai.created_at:
                diff = (_ensure_utc(first_ai.created_at) - c_at).total_seconds()
                ai_frt_secs.append(max(0.0, diff))

            first_human = next((m for m in msgs if m.role == "admin"), None)
            if first_human and first_human.created_at:
                diff = (_ensure_utc(first_human.created_at) - c_at).total_seconds()
                human_frt_secs.append(max(0.0, diff))

            if t.status == "Resolved" and t.resolved_at:
                res_dt = _ensure_utc(t.resolved_at)
                if res_dt:
                    resolution_hours.append(max(0.0, (res_dt - c_at).total_seconds() / 3600.0))

        # SLA calculation
        due_dt = _ensure_utc(t.sla_due_at)
        if t.status == "Resolved":
            res_dt = _ensure_utc(t.resolved_at or t.updated_at)
            breached = bool(due_dt and res_dt and res_dt > due_dt)
        else:
            breached = bool(t.sla_breached_sent or (due_dt and due_dt < now_utc))

        if breached:
            sla_breached_count += 1
        else:
            sla_met_count += 1

    avg_frt_ai_sec = round(sum(ai_frt_secs) / len(ai_frt_secs), 1) if ai_frt_secs else None
    avg_frt_ai_min = round(avg_frt_ai_sec / 60.0, 2) if avg_frt_ai_sec is not None else None
    avg_frt_human_sec = round(sum(human_frt_secs) / len(human_frt_secs), 1) if human_frt_secs else None
    avg_frt_human_min = round(avg_frt_human_sec / 60.0, 2) if avg_frt_human_sec is not None else None
    avg_resolution_hours = (
        round(sum(resolution_hours) / len(resolution_hours), 2)
        if resolution_hours
        else None
    )

    sla_met_pct = (
        round((sla_met_count / total_tickets) * 100.0, 1)
        if total_tickets > 0
        else 0.0
    )

    # CSAT
    csat_tickets = [
        t for t in tickets
        if t.csat_score is not None and 1 <= int(t.csat_score) <= 5
    ]
    csat_count = len(csat_tickets)
    csat_avg = (
        round(sum(int(t.csat_score) for t in csat_tickets) / csat_count, 2)
        if csat_count > 0
        else None
    )
    csat_dist = {str(star): 0 for star in range(1, 6)}
    for t in csat_tickets:
        csat_dist[str(int(t.csat_score))] += 1

    # Topic & sentiment breakdown
    topic_counts = Counter(t.topic or "General" for t in tickets)
    tickets_by_topic = [
        {"topic": topic, "count": cnt}
        for topic, cnt in topic_counts.most_common()
    ]

    sentiment_dist = {
        "Critical": 0,
        "Frustrated": 0,
        "Neutral": 0,
        "Satisfied": 0,
    }
    for t in tickets:
        lbl = t.sentiment_label
        if lbl in sentiment_dist:
            sentiment_dist[lbl] += 1

    # Refunds executed & pending in range
    refunded_orders = db.query(OrderRecord).filter(
        OrderRecord.refunded_inr.isnot(None),
        OrderRecord.refunded_inr > 0,
    ).all()
    exec_count = 0
    exec_total_inr = 0
    for o in refunded_orders:
        ref_dt = _ensure_utc(o.refunded_at or o.placed_at)
        if ref_dt and ref_dt >= cutoff:
            exec_count += 1
            exec_total_inr += int(o.refunded_inr or 0)

    pend_count = 0
    pend_total_inr = 0
    for t in tickets:
        if t.status == "Pending Approval" and t.pending_approval_json:
            try:
                pa = json.loads(t.pending_approval_json)
                if pa.get("actionType") == "refund":
                    pend_count += 1
                    pend_total_inr += int(pa.get("amountInr") or 0)
            except Exception:
                pass

    open_gaps_count = db.query(KnowledgeGap).filter(KnowledgeGap.status == "open").count()

    # Tickets per day series
    day_buckets: Dict[str, Dict[str, Any]] = {}
    for offset in range(days_span - 1, -1, -1):
        d = (now_utc - timedelta(days=offset)).date()
        key = d.isoformat()
        day_buckets[key] = {
            "date": key,
            "label": d.strftime("%b %d"),
            "count": 0,
            "resolved": 0,
        }
    for t in tickets:
        c_at = _ensure_utc(t.created_at)
        if c_at:
            d_key = c_at.date().isoformat()
            if d_key not in day_buckets:
                day_buckets[d_key] = {
                    "date": d_key,
                    "label": c_at.strftime("%b %d"),
                    "count": 0,
                    "resolved": 0,
                }
            day_buckets[d_key]["count"] += 1
            if t.status == "Resolved":
                day_buckets[d_key]["resolved"] += 1

    tickets_per_day = [day_buckets[k] for k in sorted(day_buckets.keys())]

    return {
        "range": rk,
        "totalTickets": total_tickets,
        "resolvedCount": resolved_count,
        "aiResolvedWithoutHumanCount": ai_only_resolved,
        "aiResolutionRate": ai_resolution_rate,
        "escalationRate": escalation_rate,
        "avgFirstResponseAiSeconds": avg_frt_ai_sec,
        "avgFirstResponseAiMinutes": avg_frt_ai_min,
        "avgFirstResponseHumanSeconds": avg_frt_human_sec,
        "avgFirstResponseHumanMinutes": avg_frt_human_min,
        "avgResolutionTimeHours": avg_resolution_hours,
        "slaMetCount": sla_met_count,
        "slaBreachedCount": sla_breached_count,
        "slaMetPct": sla_met_pct,
        "csatAverage": csat_avg,
        "csatCount": csat_count,
        "csatDistribution": csat_dist,
        "ticketsByTopic": tickets_by_topic,
        "sentimentDistribution": sentiment_dist,
        "refundsExecuted": {
            "count": exec_count,
            "totalInr": exec_total_inr,
        },
        "refundsPending": {
            "count": pend_count,
            "totalInr": pend_total_inr,
        },
        "openKnowledgeGapsCount": open_gaps_count,
        "ticketsPerDay": tickets_per_day,
    }
