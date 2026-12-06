import sys
import time
import math
from app.database import SessionLocal
from app.models.entities import Ticket, Message, AgentPolicyConfig, utc_now
from app.services.agent.agent import run_deskpilot_agent
from data.seed_data import seed

QUERIES = [
    "Hi, where is my order #VN-2841?",
    "What is your size exchange policy window?",
    "Mera order #VN-2846 pending kyun dikha raha hai?",
    "Do you offer free shipping across India?",
    "Can I cancel an order after it has been shipped?",
    "What is the warranty coverage on fabric or stitching defects?",
    "How long do UPI refunds take?",
    "Size M se L mein exchange ho sakta hai?",
    "What are your customer support hours?",
    "Check status of #VN-2841 please.",
]


def percentile(sorted_vals, pct):
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)


def run_benchmark():
    seed()
    db = SessionLocal()
    latencies = []
    try:
        cfg = db.query(AgentPolicyConfig).first()
        if cfg:
            cfg.auto_deploy_enabled = True
            db.commit()

        print("=" * 75)
        print("DESKPILOT AGENT LATENCY BENCHMARK (10 REAL GEMINI RUNS)")
        print("=" * 75)

        for i, q in enumerate(QUERIES, 1):
            t = Ticket(
                id=f"VN-BENCH-{i}",
                subject=f"Bench query {i}",
                topic="Order status",
                order_id="#VN-2841",
                customer_id="CUS-101",
                customer_name="Rohan Mehta",
                customer_email="rohan.m@example.com",
                priority="P3",
                priority_label="Normal",
                status="Open",
                sla_due_at=utc_now(),
                assigned_to="DeskPilot AI",
                created_at=utc_now(),
                updated_at=utc_now(),
            )
            db.add(t)
            db.add(Message(
                id=f"MSG-BENCH-{i}",
                ticket_id=t.id,
                role="customer",
                author_name="Rohan Mehta",
                body=q,
                created_at=utc_now(),
            ))
            db.commit()

            t0 = time.perf_counter()
            run_deskpilot_agent(t.id, db=db)
            dt = time.perf_counter() - t0
            latencies.append(dt)
            print(f"Run {i:02d}/10 | {dt:6.2f}s | {q}")
            # Gentle 2s spacing to keep within Gemini Free Tier 15 RPM
            if i < len(QUERIES):
                time.sleep(2.0)

        sorted_lat = sorted(latencies)
        p50 = percentile(sorted_lat, 50)
        p95 = percentile(sorted_lat, 95)
        avg = sum(latencies) / len(latencies)

        print("=" * 75)
        print(f"Samples: {len(latencies)} | Avg: {avg:.2f}s | p50: {p50:.2f}s | p95: {p95:.2f}s")
        print("=" * 75)
    finally:
        db.close()


if __name__ == "__main__":
    run_benchmark()
