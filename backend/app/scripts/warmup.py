import sys
import time
import uuid

from app.database import init_db, SessionLocal
from app.models.entities import Ticket, Message, AgentPolicyConfig, utc_now
from app.services.startup_check import run_startup_self_check, get_health_status
from app.services.agent.agent import run_deskpilot_agent


def warmup():
    print("=== DeskPilot Warmup ===")
    init_db()
    run_startup_self_check(probe_network=True)
    health = get_health_status(probe_llm=True)
    print(f"Health status: {health['status']} | DB: {health['checks']['database']['ok']} | "
          f"ChromaDB chunks: {health['checks']['chromadb']['chunks']} | "
          f"LLM reachable: {health['checks']['llm']['reachable']}")

    if not health["checks"]["llm"]["reachable"]:
        print("LLM is not reachable — skipping live warmup agent turn.")
        sys.exit(1)

    db = SessionLocal()
    temp_tid = f"VN-WARM-{uuid.uuid4().hex[:4].upper()}"
    try:
        cfg = db.query(AgentPolicyConfig).first()
        if not cfg:
            print("Database appears empty. Run 'npm run seed' first.")
            sys.exit(1)

        t = Ticket(
            id=temp_tid,
            subject="Warmup check",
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
            id=f"MSG-WARM-{uuid.uuid4().hex[:4].upper()}",
            ticket_id=temp_tid,
            role="customer",
            author_name="Rohan Mehta",
            body="What is the status of #VN-2841?",
            created_at=utc_now(),
        ))
        db.commit()

        t0 = time.perf_counter()
        updated = run_deskpilot_agent(temp_tid, options={"forceSend": True}, db=db)
        elapsed = time.perf_counter() - t0
        ai_msgs = [m for m in updated.messages if m.role == "gemini_agent"]
        preview = ai_msgs[-1].body[:100] if ai_msgs else "(no reply)"
        print(f"Warmup agent turn completed in {elapsed:.2f}s -> {preview}...")
    finally:
        # Clean up temporary warmup ticket
        t_del = db.query(Ticket).filter(Ticket.id == temp_tid).first()
        if t_del:
            db.delete(t_del)
            db.commit()
        db.close()

    print("=== Warmup Complete ===")


if __name__ == "__main__":
    warmup()
