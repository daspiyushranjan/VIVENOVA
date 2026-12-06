import json
import os
from pathlib import Path
from datetime import datetime, timezone, timedelta
from app.database import SessionLocal, init_db
from app.services.auth_service import hash_password
from app.services.sla import calculate_sla_due_at
from app.models.entities import (
    User, Customer, Product, OrderRecord, Ticket, Message,
    AgentTrace, KnowledgeArticle, KnowledgeArticleVersion, KnowledgeGap,
    IdempotencyLog, CompanyPolicy, AdminNotification, AgentPolicyConfig, TicketEvent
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
        db.query(IdempotencyLog).delete()
        db.query(TicketEvent).delete()
        db.query(AgentTrace).delete()
        db.query(Message).delete()
        db.query(AdminNotification).delete()
        db.query(Ticket).delete()
        db.query(OrderRecord).delete()
        db.query(User).delete()
        db.query(Customer).delete()
        db.query(Product).delete()
        db.query(KnowledgeGap).delete()
        existing_pdf_ids = [
            row[0]
            for row in db.query(KnowledgeArticle.id).filter(KnowledgeArticle.source_type == "pdf").all()
        ]
        if existing_pdf_ids:
            db.query(KnowledgeArticleVersion).filter(~KnowledgeArticleVersion.article_id.in_(existing_pdf_ids)).delete(synchronize_session=False)
        else:
            db.query(KnowledgeArticleVersion).delete()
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
            placed_dt = parse_iso(o.get("placedAt"))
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
                refunded_at=placed_dt if o.get("refundedInr") else None,
                placed_at=placed_dt,
                items_json=json.dumps(o.get("items", []))
            )
            db.add(db_order)

        # Extra live Paid + Shipped order for Meera Patel (testing post-dispatch refund denial)
        db.add(OrderRecord(
            id="#VN-2848",
            customer_id="CUS-103",
            customer_email="meera.p@example.com",
            customer_name="Meera Patel",
            total_inr=1850,
            payment_status="Paid",
            order_status="Shipped",
            tracking_code="BD-8829901-IN",
            refunded_inr=None,
            refund_reason=None,
            refunded_at=None,
            placed_at=now - timedelta(days=3),
            items_json=json.dumps([{
                "productId": "PRD-104",
                "name": "Everyday Canvas Market Tote",
                "size": "One Size",
                "quantity": 1,
                "priceInr": 1850
            }])
        ))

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
                resolved_at=updated_at if t.get("status") == "Resolved" else None,
                resolved_by=("ai" if t.get("status") == "Resolved" and not t.get("humanRequested") else ("human" if t.get("status") == "Resolved" else None)),
                is_historical=False,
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

        # 6. Seed Knowledge Base Articles + v1 snapshots
        for kb in raw_state.get("knowledgeBase", []):
            kb_updated = parse_iso(kb.get("updatedAt"))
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
                version=1,
                updated_at=kb_updated
            )
            db.add(db_kb)
            db.add(KnowledgeArticleVersion(
                id=f"KBVER-{kb['id']}-V1",
                article_id=kb["id"],
                version=1,
                title=kb["title"],
                category=kb["category"],
                summary=kb["summary"],
                content=kb["content"],
                pdf_stored_path=kb.get("pdfStoredFile"),
                pdf_file_name=kb.get("pdfFileName"),
                pdf_size_bytes=kb.get("pdfSizeBytes"),
                created_at=kb_updated,
                created_by="system",
                change_note="Initial seeded article"
            ))

        # 6b. Seed 60 Historical Resolved Tickets (last 14 days) + 10 Historical Refunded Orders for Analytics
        _seed_historical_analytics(db, now)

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


def _seed_historical_analytics(db, now: datetime):
    """
    Seeds 60 historical resolved tickets spanning the last 14 days (marked is_historical=True)
    and 10 historical refunded orders so the Analytics dashboard displays realistic metrics
    while keeping the live inbox uncluttered.
    """
    topics = [
        "Order status",
        "Billing & Refunds",
        "Returns & Exchanges",
        "Shipping & Delivery",
        "Warranty & Quality",
        "Payments & Checkout",
    ]
    sentiments = [
        ("Satisfied", 84),
        ("Neutral", 62),
        ("Frustrated", 41),
        ("Critical", 22),
    ]
    customers_pool = [
        ("CUS-101", "Rohan Mehta", "rohan.m@example.com"),
        ("CUS-102", "Ava Kapoor", "ava.k@example.com"),
        ("CUS-103", "Meera Patel", "meera.p@example.com"),
        ("CUS-104", "Vikram Singh", "vikram.s@example.com"),
        ("CUS-105", "Kabir Joshi", "kabir.j@example.com"),
    ]
    agents_pool = ["Priya S.", "Ananya R.", "Aakash Verma", "Neha Sharma"]
    csat_comments = [
        "Super quick resolution in Hinglish!",
        "Payment issue sorted within seconds.",
        "Helpful size exchange guidance.",
        "Had to wait a bit for supervisor approval, otherwise fine.",
        "Clear policy explanation and polite agent.",
        None,
    ]
    # 4 tickets today + 56 across days 1..13 = 60 historical resolved tickets
    day_offsets = [0, 0, 0, 0] + [1 + (i % 13) for i in range(56)]
    today_midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)

    for idx, day_off in enumerate(day_offsets):
        seq = idx + 1
        cust_id, cust_name, cust_email = customers_pool[idx % len(customers_pool)]
        topic = topics[idx % len(topics)]
        s_label, s_base = sentiments[idx % len(sentiments)]
        is_ai_resolved = (idx % 3 != 2)  # ~67% AI resolved, ~33% human resolved
        priority = "P1" if s_label == "Critical" else ("P2" if idx % 3 == 0 else "P3")
        p_label = "Urgent" if priority == "P1" else ("High" if priority == "P2" else "Normal")

        if day_off == 0:
            # Put today's historical tickets after UTC midnight and strictly before now
            span_mins = max(15, int((now - today_midnight).total_seconds() // 60))
            created_at = today_midnight + timedelta(minutes=(idx * 7) % span_mins)
        else:
            created_at = now - timedelta(days=day_off, hours=(idx * 3) % 16, minutes=(idx * 11) % 50)

        sla_due_at = calculate_sla_due_at(created_at, priority)
        is_breached = (idx % 8 == 7)  # ~12.5% SLA breaches
        if is_breached:
            resolved_at = sla_due_at + timedelta(minutes=25 + (idx % 4) * 10)
        else:
            res_mins = 12 + (idx % 5) * 8 if is_ai_resolved else 35 + (idx % 4) * 15
            resolved_at = min(now - timedelta(minutes=1), created_at + timedelta(minutes=res_mins))

        csat_score = None
        csat_comment = None
        csat_at = None
        if idx % 5 != 4:  # 48 out of 60 rated
            csat_score = [5, 5, 4, 4, 3, 5, 4, 2, 5, 1][idx % 10]
            csat_comment = csat_comments[idx % len(csat_comments)]
            csat_at = resolved_at + timedelta(minutes=5)

        t_id = f"HIST-{seq:03d}"
        db.add(Ticket(
            id=t_id,
            subject=f"{topic} inquiry #{seq:03d}",
            topic=topic,
            order_id=None,
            customer_id=cust_id,
            customer_name=cust_name,
            customer_email=cust_email,
            priority=priority,
            priority_label=p_label,
            status="Resolved",
            sla_due_at=sla_due_at,
            assigned_to="DeskPilot AI" if is_ai_resolved else agents_pool[idx % len(agents_pool)],
            sentiment_score=s_base,
            sentiment_label=s_label,
            sentiment_reason=f"Historical ticket triage ({s_label})",
            human_requested=not is_ai_resolved and (idx % 6 == 2),
            human_requested_reason="Escalated to billing/policy specialist" if (not is_ai_resolved and idx % 6 == 2) else None,
            ai_paused_for_human=False,
            resolved_at=resolved_at,
            resolved_by="ai" if is_ai_resolved else "human",
            csat_score=csat_score,
            csat_comment=csat_comment,
            csat_at=csat_at,
            is_historical=True,
            created_at=created_at,
            updated_at=resolved_at,
        ))

        db.add(Message(
            id=f"HMSG-{seq:03d}-1",
            ticket_id=t_id,
            role="customer",
            author_name=cust_name,
            body=f"Historical support request regarding {topic.lower()}.",
            created_at=created_at,
        ))
        if is_ai_resolved:
            db.add(Message(
                id=f"HMSG-{seq:03d}-2",
                ticket_id=t_id,
                role="gemini_agent",
                author_name="DeskPilot AI",
                body="Resolved automatically using Threadora policies.",
                created_at=created_at + timedelta(seconds=3 + (idx % 4)),
            ))
        else:
            db.add(Message(
                id=f"HMSG-{seq:03d}-2",
                ticket_id=t_id,
                role="gemini_agent",
                author_name="DeskPilot AI",
                body="Routing your request to a specialist for review.",
                created_at=created_at + timedelta(seconds=3),
            ))
            db.add(Message(
                id=f"HMSG-{seq:03d}-3",
                ticket_id=t_id,
                role="admin",
                author_name=agents_pool[idx % len(agents_pool)],
                body="Reviewed and resolved your request.",
                created_at=created_at + timedelta(minutes=8 + (idx % 12)),
            ))

    # 10 Historical Refunded Orders over the last 14 days (scoped to dedicated historical customer so live personas stay clean)
    hist_cust_id = "CUS-HIST-1"
    hist_cust_name = "Historical Orders Archive"
    hist_cust_email = "archive.orders@example.com"
    if not db.query(Customer).filter(Customer.id == hist_cust_id).first():
        db.add(Customer(
            id=hist_cust_id,
            name=hist_cust_name,
            email=hist_cust_email,
            segment="Returning",
            orders_count=10,
            lifetime_value_inr=19898,
            last_order_label="Archived",
            address="Archived Historical Records",
            created_at=now - timedelta(days=30),
        ))

    refund_amounts = [1450, 1850, 2100, 1299, 3450, 2850, 999, 1850, 2400, 1650]
    for r_idx, amt in enumerate(refund_amounts):
        placed_dt = now - timedelta(days=r_idx + 1, hours=4)
        refund_dt = now - timedelta(days=r_idx, hours=2) if r_idx > 0 else (now - timedelta(minutes=20))
        db.add(OrderRecord(
            id=f"#HIST-{2900 + r_idx}",
            customer_id=hist_cust_id,
            customer_email=hist_cust_email,
            customer_name=hist_cust_name,
            total_inr=amt,
            payment_status="Refunded",
            order_status="Refunded",
            tracking_code=None,
            refunded_inr=amt,
            refund_reason="Historical pre-dispatch cancellation / duplicate refund",
            refunded_at=refund_dt,
            placed_at=placed_dt,
            items_json=json.dumps([{
                "productId": "PRD-101",
                "name": "Threadora Apparel Item",
                "size": "M",
                "quantity": 1,
                "priceInr": amt,
            }]),
        ))

if __name__ == "__main__":
    seed()
