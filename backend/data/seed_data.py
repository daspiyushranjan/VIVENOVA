import json
import os
from pathlib import Path
from datetime import datetime, timezone, timedelta
from app.database import SessionLocal, init_db
from app.services.auth_service import hash_password
from app.services.sla import calculate_sla_due_at
from app.models.entities import (
    User, Customer, Product, OrderRecord, Ticket, Message,
    AgentTrace, KnowledgeArticle, CompanyPolicy,
    AdminNotification, AgentPolicyConfig, TicketEvent
)

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent
STATE_FILE = ROOT_DIR / "reference" / "express-original" / "data" / "verve-desk-state.json"

def parse_iso(iso_str: str) -> datetime:
    if not iso_str:
        return datetime.now(timezone.utc)
    try:
        # Handle trailing Z
        clean = iso_str.replace("Z", "+00:00")
        return datetime.fromisoformat(clean)
    except Exception:
        return datetime.now(timezone.utc)

def seed():
    init_db()
    db = SessionLocal()

    try:
        # Clean existing tables
        db.query(TicketEvent).delete()
        db.query(AgentTrace).delete()
        db.query(Message).delete()
        db.query(AdminNotification).delete()
        db.query(Ticket).delete()
        db.query(OrderRecord).delete()
        db.query(User).delete()
        db.query(Customer).delete()
        db.query(Product).delete()
        db.query(KnowledgeArticle).filter(KnowledgeArticle.source_type == "manual").delete()
        db.query(CompanyPolicy).delete()
        db.query(AgentPolicyConfig).delete()
        db.commit()

        # Load reference state JSON
        if not STATE_FILE.exists():
            raise FileNotFoundError(f"State file not found at {STATE_FILE}")

        with open(STATE_FILE, "r", encoding="utf-8") as f:
            raw_state = json.load(f)

        now = datetime.now(timezone.utc)

        # 1. Seed Users (Demo Accounts from LoginModal.tsx + Agents)
        demo_users = [
            {
                "id": "USR-ADMIN-1",
                "name": "Priya S.",
                "email": "priya.s@threadora.in",
                "password": "admin123",
                "role": "admin",
                "customer_id": None
            },
            {
                "id": "USR-AGENT-1",
                "name": "Ananya R.",
                "email": "ananya.r@threadora.in",
                "password": "agent123",
                "role": "agent",
                "customer_id": None
            },
            {
                "id": "USR-AGENT-2",
                "name": "Aakash Verma",
                "email": "aakash.v@threadora.in",
                "password": "agent123",
                "role": "agent",
                "customer_id": None
            },
            {
                "id": "USR-AGENT-3",
                "name": "Neha Sharma",
                "email": "neha.s@threadora.in",
                "password": "agent123",
                "role": "agent",
                "customer_id": None
            },
            {
                "id": "USR-CUS-101",
                "name": "Rohan Mehta",
                "email": "rohan.m@example.com",
                "password": "customer123",
                "role": "customer",
                "customer_id": "CUS-101"
            },
            {
                "id": "USR-CUS-102",
                "name": "Ava Kapoor",
                "email": "ava.k@example.com",
                "password": "customer123",
                "role": "customer",
                "customer_id": "CUS-102"
            },
            {
                "id": "USR-CUS-103",
                "name": "Meera Patel",
                "email": "meera.p@example.com",
                "password": "customer123",
                "role": "customer",
                "customer_id": "CUS-103"
            },
            {
                "id": "USR-CUS-104",
                "name": "Vikram Singh",
                "email": "vikram.s@example.com",
                "password": "customer123",
                "role": "customer",
                "customer_id": "CUS-104"
            },
            {
                "id": "USR-CUS-105",
                "name": "Kabir Joshi",
                "email": "kabir.j@example.com",
                "password": "customer123",
                "role": "customer",
                "customer_id": "CUS-105"
            }
        ]

        for u in demo_users:
            db_user = User(
                id=u["id"],
                name=u["name"],
                email=u["email"],
                password_hash=hash_password(u["password"]),
                role=u["role"],
                customer_id=u["customer_id"],
                created_at=now
            )
            db.add(db_user)

        # 2. Seed Customers
        for c in raw_state.get("customers", []):
            db_cust = Customer(
                id=c["id"],
                name=c["name"],
                email=c["email"],
                segment=c.get("segment", "New"),
                orders_count=c.get("ordersCount", 0),
                lifetime_value_inr=c.get("lifetimeValueInr", 0),
                last_order_label=c.get("lastOrderLabel", "None"),
                address=c.get("address", ""),
                created_at=now
            )
            db.add(db_cust)

        # 3. Seed Products
        for p in raw_state.get("products", []):
            db_prod = Product(
                id=p["id"],
                sku=p["sku"],
                name=p["name"],
                category=p["category"],
                price_inr=p["priceInr"],
                description=p["description"],
                fabric=p.get("fabric", ""),
                sizes_json=json.dumps(p.get("sizes", ["S", "M", "L", "XL"])),
                image_url=p["imageUrl"],
                in_stock=p.get("inStock", True)
            )
            db.add(db_prod)

        # 4. Seed Orders
        for o in raw_state.get("orders", []):
            db_order = OrderRecord(
                id=o["id"],
                customer_id=o["customerId"],
                customer_email=o["customerEmail"],
                customer_name=o["customerName"],
                total_inr=o["totalInr"],
                payment_status=o["paymentStatus"],
                order_status=o["orderStatus"],
                tracking_code=o.get("trackingCode"),
                refunded_inr=o.get("refundedInr"),
                refund_reason=o.get("refundReason"),
                placed_at=parse_iso(o.get("placedAt")),
                items_json=json.dumps(o.get("items", []))
            )
            db.add(db_order)

        # 5. Seed Tickets & Messages
        for t in raw_state.get("tickets", []):
            created_at = parse_iso(t.get("createdAt"))
            updated_at = parse_iso(t.get("updatedAt"))

            # Calculate dynamic SLA due time
            # P1: +1h, P2: +4h, P3: +24h
            priority = t.get("priority", "P3")
            if t.get("status") == "Resolved":
                sla_due_at = updated_at
            else:
                sla_due_at = calculate_sla_due_at(created_at, priority)

            db_ticket = Ticket(
                id=t["id"],
                subject=t["subject"],
                topic=t.get("topic", "General inquiry"),
                order_id=t.get("orderId"),
                customer_id=t["customerId"],
                customer_name=t["customerName"],
                customer_email=t["customerEmail"],
                priority=priority,
                priority_label=t.get("priorityLabel", "Normal"),
                status=t.get("status", "Open"),
                sla_due_at=sla_due_at,
                assigned_to=t.get("assignedTo", "Priya S."),
                sentiment_score=t.get("sentimentScore"),
                sentiment_label=t.get("sentimentLabel"),
                sentiment_reason=t.get("sentimentReason"),
                human_requested=t.get("humanRequested", False),
                human_requested_reason=t.get("humanRequestedReason"),
                ai_paused_for_human=t.get("aiPausedForHuman", False),
                ai_suggested_reply=t.get("aiSuggestedReply"),
                ai_suggested_confidence=t.get("aiSuggestedConfidence"),
                ai_grounded_sources=t.get("aiGroundedSources", 0),
                pending_approval_json=json.dumps(t["pendingApproval"]) if t.get("pendingApproval") else None,
                created_at=created_at,
                updated_at=updated_at
            )
            db.add(db_ticket)

            # Messages
            for m in t.get("messages", []):
                tool_chips = json.dumps(m["toolChips"]) if m.get("toolChips") else None
                db_msg = Message(
                    id=m["id"],
                    ticket_id=t["id"],
                    role=m["role"],
                    author_name=m["authorName"],
                    body=m["body"],
                    tool_chips_json=tool_chips,
                    created_at=parse_iso(m.get("createdAt"))
                )
                db.add(db_msg)

            # Agent Traces
            for tr in t.get("agentTrace", []):
                db_trace = AgentTrace(
                    id=tr["id"],
                    ticket_id=t["id"],
                    step_number=tr["stepNumber"],
                    tool_name=tr["toolName"],
                    arguments_json=json.dumps(tr.get("arguments", {})),
                    result_json=json.dumps(tr.get("result", {})),
                    status=tr.get("status", "completed"),
                    duration_ms=tr.get("durationMs", 0),
                    timestamp=parse_iso(tr.get("timestamp"))
                )
                db.add(db_trace)

        # 6. Seed Knowledge Base Articles
        for kb in raw_state.get("knowledgeBase", []):
            db_kb = KnowledgeArticle(
                id=kb["id"],
                title=kb["title"],
                category=kb["category"],
                summary=kb["summary"],
                content=kb["content"],
                source_type=kb.get("sourceType", "manual"),
                pdf_file_name=kb.get("pdfFileName"),
                pdf_stored_path=kb.get("pdfStoredFile"),
                pdf_size_bytes=kb.get("pdfSizeBytes"),
                updated_at=parse_iso(kb.get("updatedAt"))
            )
            db.add(db_kb)

        # 7. Seed Company Policies
        for cp in raw_state.get("companyPolicies", []):
            db_cp = CompanyPolicy(
                id=cp["id"],
                title=cp["title"],
                summary=cp["summary"],
                content=cp["content"],
                enabled_for_automation=cp.get("enabledForAutomation", True),
                updated_at=parse_iso(cp.get("updatedAt"))
            )
            db.add(db_cp)

        # 8. Seed Admin Notifications
        for n in raw_state.get("notifications", []):
            db_notif = AdminNotification(
                id=n["id"],
                ticket_id=n["ticketId"],
                customer_name=n["customerName"],
                severity=n["severity"],
                title=n["title"],
                reason=n["reason"],
                sentiment_score=n.get("sentimentScore"),
                read=n.get("read", False),
                created_at=parse_iso(n.get("createdAt"))
            )
            db.add(db_notif)

        # 9. Seed Agent Policy Config
        pol = raw_state.get("policy", {})
        db_pol = AgentPolicyConfig(
            id=1,
            auto_deploy_enabled=pol.get("autoDeployEnabled", True),
            auto_refund_limit_inr=2500,
            thinking_level=pol.get("thinkingLevel", "HIGH"),
            brand_voice=pol.get("brandVoice", "Empathetic, clear, concise, fluent in English and Hinglish"),
            escalation_rules=pol.get("escalationRules", "Escalate on billing disputes or customer request")
        )
        db.add(db_pol)

        db.commit()
        print("Successfully seeded DeskPilot database with demo state!")

    except Exception as e:
        db.rollback()
        raise e
    finally:
        db.close()

if __name__ == "__main__":
    seed()
