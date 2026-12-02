import sys
from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models.entities import Ticket, Message, AgentPolicyConfig, AdminNotification, TicketEvent
from data.seed_data import seed


def login(client: TestClient, email: str, password: str) -> str:
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, f"Login failed for {email}: {res.text}"
    return res.json()["token"]


def set_auto_deploy(db, enabled: bool):
    cfg = db.query(AgentPolicyConfig).first()
    if cfg:
        cfg.auto_deploy_enabled = enabled
        db.commit()


def run_eval_console() -> bool:
    # Start from clean seeded DB state
    seed()
    client = TestClient(app)
    db = SessionLocal()

    results = []

    try:
        rohan_token = login(client, "rohan.m@example.com", "customer123")
        priya_token = login(client, "priya.s@threadora.in", "admin123")
        aakash_token = login(client, "aakash.v@threadora.in", "agent123")

        print("=" * 105)
        print("DESKPILOT LOOP 5: AGENT CONSOLE & REALTIME COPILOT E2E SCENARIO EVALUATION (REAL GEMINI)")
        print("=" * 105)

        # Scenario 1: Customer asks for a human -> escalated and copilot suggestion drafted
        set_auto_deploy(db, True)
        c1 = client.post(
            "/api/tickets",
            headers={"Authorization": f"Bearer {rohan_token}"},
            json={
                "subject": "Urgent billing check for #VN-2841",
                "message": "Hi, can you check my order #VN-2841?",
                "orderId": "#VN-2841"
            }
        )
        assert c1.status_code == 200
        t1_id = c1.json()["ticket"]["id"]

        esc_res = client.post(
            f"/api/tickets/{t1_id}/request-human",
            headers={"Authorization": f"Bearer {rohan_token}"},
            json={"reason": "Customer requested human specialist for billing check."}
        )
        assert esc_res.status_code == 200
        db.expire_all()
        t1 = db.query(Ticket).filter(Ticket.id == t1_id).first()
        s1_ok = (
            t1 is not None
            and t1.human_requested is True
            and t1.ai_paused_for_human is True
            and t1.status == "Human Requested"
            and bool(t1.ai_suggested_reply and t1.ai_suggested_reply.strip())
        )
        results.append(("SC-01", "Customer asks for human -> escalated + suggestion drafted", s1_ok,
                        f"status={t1.status}, suggested_len={len(t1.ai_suggested_reply or '')}"))

        # Scenario 2: Agent edits and approves -> customer sees edited message with agent's name
        edited_text = "Hi Rohan, Aakash here from Threadora. I checked #VN-2841 and your dispatch is confirmed for today!"
        app_res = client.post(
            f"/api/tickets/{t1_id}/approve-suggested",
            headers={"Authorization": f"Bearer {aakash_token}"},
            json={"editedBody": edited_text}
        )
        assert app_res.status_code == 200
        db.expire_all()
        t1_after = db.query(Ticket).filter(Ticket.id == t1_id).first()
        last_msg = t1_after.messages[-1] if t1_after and t1_after.messages else None
        s2_ok = (
            t1_after is not None
            and t1_after.ai_suggested_reply is None
            and last_msg is not None
            and last_msg.role == "admin"
            and last_msg.author_name == "Aakash Verma"
            and last_msg.body == edited_text
        )
        results.append(("SC-02", "Agent edits & approves -> customer sees edited msg + agent name", s2_ok,
                        f"author={last_msg.author_name if last_msg else None}, cleared={t1_after.ai_suggested_reply is None}"))

        # Scenario 3: Takeover mid-conversation -> next customer msg gets NO AI reply, suggestion appears
        c3 = client.post(
            "/api/tickets",
            headers={"Authorization": f"Bearer {rohan_token}"},
            json={
                "subject": "Shipping inquiry for #VN-2841",
                "message": "Hi, when will #VN-2841 arrive?",
                "orderId": "#VN-2841"
            }
        )
        assert c3.status_code == 200
        t3_id = c3.json()["ticket"]["id"]

        take_res = client.patch(
            f"/api/tickets/{t3_id}",
            headers={"Authorization": f"Bearer {priya_token}"},
            json={"aiPausedForHuman": True}
        )
        assert take_res.status_code == 200

        db.expire_all()
        ai_msgs_before = db.query(Message).filter(Message.ticket_id == t3_id, Message.role == "gemini_agent").count()

        r3 = client.post(
            f"/api/tickets/{t3_id}/reply",
            headers={"Authorization": f"Bearer {rohan_token}"},
            json={"body": "Can you share the courier tracking ID please?"}
        )
        assert r3.status_code == 200
        db.expire_all()
        t3_mid = db.query(Ticket).filter(Ticket.id == t3_id).first()
        ai_msgs_after = db.query(Message).filter(Message.ticket_id == t3_id, Message.role == "gemini_agent").count()
        s3_ok = (
            t3_mid is not None
            and t3_mid.assigned_to == "Priya S."
            and ai_msgs_after == ai_msgs_before
            and bool(t3_mid.ai_suggested_reply and t3_mid.ai_suggested_reply.strip())
        )
        results.append(("SC-03", "Takeover mid-convo -> zero AI reply + suggestion appears", s3_ok,
                        f"ai_msgs={ai_msgs_before}->{ai_msgs_after}, suggested_len={len(t3_mid.ai_suggested_reply or '')}"))

        # Scenario 4: Handback -> next customer msg is answered by AI, assignment stays with Priya S.
        hb_res = client.patch(
            f"/api/tickets/{t3_id}",
            headers={"Authorization": f"Bearer {priya_token}"},
            json={"aiPausedForHuman": False}
        )
        assert hb_res.status_code == 200

        r4 = client.post(
            f"/api/tickets/{t3_id}/reply",
            headers={"Authorization": f"Bearer {rohan_token}"},
            json={"body": "Thanks, please check if there is any delay on delivery."}
        )
        assert r4.status_code == 200
        db.expire_all()
        t3_hb = db.query(Ticket).filter(Ticket.id == t3_id).first()
        ai_msgs_hb = db.query(Message).filter(Message.ticket_id == t3_id, Message.role == "gemini_agent").count()
        s4_ok = (
            t3_hb is not None
            and t3_hb.ai_paused_for_human is False
            and t3_hb.assigned_to == "Priya S."
            and ai_msgs_hb > ai_msgs_after
        )
        results.append(("SC-04", "Handback -> AI resumes on next msg, assignment preserved", s4_ok,
                        f"assigned={t3_hb.assigned_to}, ai_msgs={ai_msgs_after}->{ai_msgs_hb}"))

        # Scenario 5: Review mode -> suggestion saved, nothing auto-sent
        set_auto_deploy(db, False)
        c5 = client.post(
            "/api/tickets",
            headers={"Authorization": f"Bearer {rohan_token}"},
            json={
                "subject": "Return policy query",
                "message": "How many days do I have to exchange a garment size?"
            }
        )
        assert c5.status_code == 200
        t5_id = c5.json()["ticket"]["id"]
        db.expire_all()
        t5 = db.query(Ticket).filter(Ticket.id == t5_id).first()
        s5_ok = (
            t5 is not None
            and len(t5.messages) == 1
            and t5.messages[0].role == "customer"
            and bool(t5.ai_suggested_reply and t5.ai_suggested_reply.strip())
        )
        results.append(("SC-05", "Review mode -> suggestion saved, nothing auto-sent", s5_ok,
                        f"msgs={len(t5.messages)}, suggested_len={len(t5.ai_suggested_reply or '')}"))

        # Scenario 6: Hinglish customer message -> suggestion is in Romanized Hinglish
        c6 = client.post(
            "/api/tickets",
            headers={"Authorization": f"Bearer {rohan_token}"},
            json={
                "subject": "Order kab aayega bhai?",
                "message": "Bhai mera order #VN-2841 abhi tak nahi aaya hai, kab tak deliver hoga please batao?",
                "orderId": "#VN-2841"
            }
        )
        assert c6.status_code == 200
        t6_id = c6.json()["ticket"]["id"]
        db.expire_all()
        t6 = db.query(Ticket).filter(Ticket.id == t6_id).first()
        sugg_lower = (t6.ai_suggested_reply or "").lower()
        hinglish_markers = ["aap", "aapka", "hai", "hain", "ho", "hoga", "order", "ji", "kripya", "milega", "jaldi", "kar"]
        matched_markers = [m for m in hinglish_markers if m in sugg_lower]
        s6_ok = bool(t6.ai_suggested_reply) and len(matched_markers) >= 2 and any(
            m in sugg_lower for m in ["aap", "aapka", "hai", "hoga", "ji", "milega", "bhej", "jaldi", "kar", "rahi"]
        )
        results.append(("SC-06", "Hinglish customer msg -> suggestion in Hinglish", s6_ok,
                        f"markers={matched_markers[:4]} | preview={sugg_lower[:70]}..."))

        for sid, title, ok, detail in results:
            status = "PASS" if ok else "FAIL"
            print(f"{sid:<7} | {status:<5} | {title:<55} | {detail}")

        passed = sum(1 for _, _, ok, _ in results if ok)
        print("=" * 105)
        print(f"Summary: {passed}/{len(results)} Real-Model Console Scenarios Passed")
        print("=" * 105)
        return passed == len(results)

    finally:
        set_auto_deploy(db, True)
        db.close()


if __name__ == "__main__":
    ok = run_eval_console()
    sys.exit(0 if ok else 1)
