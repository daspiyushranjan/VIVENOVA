import hashlib
import json
import math
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import pytest

from app.database import SessionLocal
from app.models.entities import (
    User, Customer, OrderRecord, Ticket, Message, TicketEvent,
    KnowledgeArticle, KnowledgeArticleVersion, KnowledgeGap,
    AgentPolicyConfig, utc_now,
)
from app.services.llm.base import LLMProvider
from app.services.llm.factory import set_llm_provider
from app.services.agent.policy_rules import (
    RefundReasonCode, validate_refund_eligibility, validate_reply_citations,
)
from app.services.agent.tools import ToolContext, issue_order_refund, close_ticket
from app.services.analytics import compute_analytics
from app.services.kb_gaps import log_knowledge_gap, auto_resolve_open_gaps
from app.services.triage import TriageLLMOutput
from app.services.copilot import CopilotSuggestionOutput
from app.rag.chroma import chroma_mgr
from app.rag.retriever import _embed_single_cached, _normalize_query_cached


_STOPWORDS_3072 = {"do", "you", "for", "with", "on", "and", "the", "of", "to", "in", "is", "are", "a", "an", "my"}


def _hash_vec_3072(text: str):
    """Deterministic unit-norm 3072-dim bag-of-words projection matching Gemini embedding dimensionality."""
    vec = [0.0] * 3072
    tokens = [w.strip(".,?!:;\"'()₹").lower() for w in (text or "").split()]
    tokens = [w for w in tokens if len(w) >= 3 and w not in _STOPWORDS_3072]
    if not tokens:
        vec[0] = 1.0
        return vec
    for tok in tokens:
        h = int(hashlib.sha256(tok.encode("utf-8")).hexdigest(), 16)
        vec[h % 3072] += 1.0
        vec[(h >> 12) % 3072] += 0.5
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


class Loop7FakeLLM(LLMProvider):
    """Offline fake LLM provider used across all Loop 7 pytest suites (never touches Gemini)."""

    def generate_chat(self, messages, system_instruction=None) -> str:
        return "Fake Loop 7 reply."

    def generate_structured(self, prompt: str, response_schema=None, system_instruction=None):
        schema_name = getattr(response_schema, "__name__", "")
        if schema_name == "CopilotSuggestionOutput":
            return CopilotSuggestionOutput(
                suggestedReply="Hi, reviewed your case per [Threadora_Order_Cancellation_Policy.pdf, p. 1].",
                confidence=90,
                groundedSourcesUsed=1,
            )
        if schema_name == "PolicyMetadata":
            return SimpleNamespace(
                title="Uploaded Test PDF Policy",
                category="General Policy",
                summary="Test policy PDF summary.",
            )
        return TriageLLMOutput(
            topic="Order status",
            priority="P3",
            sentimentScore=65,
            sentimentLabel="Neutral",
            sentimentReason="Routine check.",
            triageSummary="Customer inquiry.",
        )

    def embed_text(self, text: str):
        return _hash_vec_3072(text)

    def embed_batch(self, texts):
        return [_hash_vec_3072(t) for t in texts]

    async def stream_chat(self, messages, system_instruction=None):
        yield "fake"

    def generate_agent_content(self, contents, config):
        return SimpleNamespace(
            candidates=[SimpleNamespace(content=None)],
            function_calls=None,
            text="Processed with policy grounding.",
        )


@pytest.fixture
def fake_llm():
    _embed_single_cached.cache_clear()
    _normalize_query_cached.cache_clear()
    provider = Loop7FakeLLM()
    set_llm_provider(provider)
    yield provider
    set_llm_provider(None)
    _embed_single_cached.cache_clear()
    _normalize_query_cached.cache_clear()


@pytest.fixture
def db():
    session = SessionLocal()
    yield session
    session.close()


def _make_sample_pdf_bytes(body_text: str) -> bytes:
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), body_text)
    data = doc.tobytes()
    doc.close()
    return data


# ==============================================================================
# PART A: Table-Driven Refund Eligibility & Citation Validator
# ==============================================================================

ELIGIBILITY_MATRIX = [
    # (reason_code, order_status, payment_status, placed_hours_ago, items_json, expected_eligible)
    ("cancel_before_shipping", "Confirmed", "Paid", 5, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', True),
    ("cancel_before_shipping", "Packed · Ships Today", "Paid", 12, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', True),
    ("cancel_before_shipping", "Payment Pending", "Payment Deducted (Pending Sync)", 2, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', True),
    ("cancel_before_shipping", "Shipped", "Paid", 24, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', False),
    ("cancel_before_shipping", "Delivered", "Paid", 48, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', False),
    ("duplicate_charge", "Confirmed", "Duplicate Charge", 6, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', True),
    ("duplicate_charge", "Confirmed", "Paid", 6, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', False),
    ("payment_deducted_failed", "Payment Pending", "Payment Deducted (Pending Sync)", 1, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', True),
    ("payment_deducted_failed", "Shipped", "Paid", 1, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', False),
    ("damaged_or_defective_48h", "Delivered", "Paid", 12, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', True),
    ("damaged_or_defective_48h", "Delivered", "Paid", 72, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', False),
    ("damaged_or_defective_48h", "Shipped", "Paid", 12, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', False),
    ("return_approved_received", "Return Received", "Paid", 120, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', True),
    ("return_approved_received", "Return Label Sent", "Paid", 120, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', False),
    ("return_approved_received", "Delivered", "Paid", 120, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', False),
    ("made_up_reason", "Confirmed", "Paid", 2, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', False),
    (None, "Confirmed", "Paid", 2, '[{"productId":"PRD-101","name":"Knit","size":"M","quantity":1,"priceInr":1800}]', False),
    ("cancel_before_shipping", "Confirmed", "Paid", 2, "[]", False),
]


@pytest.mark.parametrize(
    "reason_code,order_status,payment_status,hours_ago,items_json,expected_eligible",
    ELIGIBILITY_MATRIX,
)
def test_refund_eligibility_matrix(
    reason_code, order_status, payment_status, hours_ago, items_json, expected_eligible
):
    now = datetime.now(timezone.utc)
    fake_order = OrderRecord(
        id="#VN-TEST",
        customer_id="CUS-101",
        customer_email="rohan.m@example.com",
        customer_name="Rohan Mehta",
        total_inr=1800,
        payment_status=payment_status,
        order_status=order_status,
        placed_at=now - timedelta(hours=hours_ago),
        items_json=items_json,
    )
    res = validate_refund_eligibility(fake_order, reason_code, now=now)
    assert res["eligible"] is expected_eligible
    assert res["citation"].startswith("[") and ".pdf" in res["citation"]


def test_tool_refund_shipped_blocked_even_within_limit(db):
    """Paid + Shipped order (#VN-2848) MUST be blocked deterministically by policy_rules."""
    order = db.query(OrderRecord).filter(OrderRecord.id == "#VN-2848").first()
    assert order is not None
    assert order.payment_status == "Paid"
    assert order.order_status == "Shipped"

    cust = db.query(Customer).filter(Customer.id == "CUS-103").first()
    cfg = db.query(AgentPolicyConfig).first()
    ctx = ToolContext(db=db, ticket_id="VN-TEST-SHP", customer_id="CUS-103", customer=cust, ticket=None, policy_config=cfg)

    res, status, _ = issue_order_refund(
        ctx,
        orderId="#VN-2848",
        amountInr=1850,
        reason="Customer changed mind after shipping",
        reasonCode="cancel_before_shipping",
    )
    assert status == "blocked"
    assert res["executed"] is False
    assert "Threadora_Order_Cancellation_Policy.pdf" in res.get("policyCitation", "")
    assert res.get("allowedAlternative")


def test_citation_validator_strips_fabricated_and_normalizes_valid():
    retrieved = [
        {"fileName": "Threadora_Order_Cancellation_Policy.pdf", "title": "Cancellation Policy", "pageNumber": 1},
        {"fileName": "Threadora_Warranty_Policy.pdf", "title": "Warranty Policy", "pageNumber": 2},
    ]
    text = (
        "You can cancel before shipping [Threadora_Order_Cancellation_Policy.pdf]. "
        "Note [Made_Up_Super_Policy.pdf, p. 4] and [Threadora_Warranty_Policy.pdf, p. 99] do not exist."
    )
    cleaned, stripped = validate_reply_citations(text, retrieved)
    assert "[Threadora_Order_Cancellation_Policy.pdf, p. 1]" in cleaned
    assert "Made_Up_Super_Policy.pdf" not in cleaned
    assert "p. 99" not in cleaned
    assert len(stripped) == 2


# ==============================================================================
# PART B: Close Ticket Tool, Resolution Attribution & CSAT
# ==============================================================================

def test_close_ticket_guardrails_and_csat_flow(client, customer_token, admin_token, db):
    cust = db.query(Customer).filter(Customer.id == "CUS-101").first()
    cfg = db.query(AgentPolicyConfig).first()
    now = utc_now()
    tid = f"VN-CSAT-{uuid.uuid4().hex[:4].upper()}"
    ticket = Ticket(
        id=tid,
        subject="Close test",
        topic="Order status",
        order_id="#VN-2841",
        customer_id="CUS-101",
        customer_name="Rohan Mehta",
        customer_email="rohan.m@example.com",
        priority="P3",
        priority_label="Normal",
        status="Pending Approval",
        sla_due_at=now + timedelta(hours=24),
        pending_approval_json=json.dumps({"id": "APR-X", "actionType": "refund", "orderId": "#VN-2841", "amountInr": 3450}),
        created_at=now,
        updated_at=now,
    )
    db.add(ticket)
    db.add(Message(id=f"M-{uuid.uuid4().hex[:6]}", ticket_id=tid, role="customer", author_name="Rohan Mehta", body="Can you check?", created_at=now))
    db.commit()
    db.refresh(ticket)

    ctx = ToolContext(db=db, ticket_id=tid, customer_id="CUS-101", customer=cust, ticket=ticket, policy_config=cfg)
    # 1. Blocked while pending approval
    r1, st1, _ = close_ticket(ctx, customerConfirmed=True)
    assert st1 == "blocked"

    # 2. Clear approval, still blocked if customer has NOT confirmed solved
    ticket.pending_approval_json = None
    ticket.status = "AI Handled"
    db.commit()
    r2, st2, _ = close_ticket(ctx, customerConfirmed=True)
    assert st2 == "blocked"

    # 3. Customer confirms solved -> succeeds & sets resolved_by='ai'
    db.add(Message(id=f"M-{uuid.uuid4().hex[:6]}", ticket_id=tid, role="customer", author_name="Rohan Mehta", body="Thanks, everything is resolved now!", created_at=now + timedelta(seconds=10)))
    db.commit()
    db.refresh(ticket)
    r3, st3, _ = close_ticket(ctx, customerConfirmed=True, resolutionSummary="Customer confirmed resolution.")
    assert st3 == "completed"
    assert r3["closed"] is True
    assert r3["resolvedBy"] == "ai"
    db.refresh(ticket)
    assert ticket.status == "Resolved"
    assert ticket.resolved_by == "ai"
    assert ticket.resolved_at is not None

    # 4. CSAT validation rules
    # Admin cannot rate
    r_adm = client.post(
        f"/api/tickets/{tid}/csat",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"score": 5},
    )
    assert r_adm.status_code == 403

    # Other customer (Ava) cannot rate Rohan's ticket
    ava_login = client.post("/api/auth/login", json={"email": "ava.k@example.com", "password": "customer123"})
    ava_tok = ava_login.json()["token"]
    r_ava = client.post(
        f"/api/tickets/{tid}/csat",
        headers={"Authorization": f"Bearer {ava_tok}"},
        json={"score": 5},
    )
    assert r_ava.status_code == 403

    # Score bounds (0 / 6 -> 422) and comment > 500 chars -> 422
    assert client.post(f"/api/tickets/{tid}/csat", headers={"Authorization": f"Bearer {customer_token}"}, json={"score": 0}).status_code == 422
    assert client.post(f"/api/tickets/{tid}/csat", headers={"Authorization": f"Bearer {customer_token}"}, json={"score": 6}).status_code == 422
    assert client.post(f"/api/tickets/{tid}/csat", headers={"Authorization": f"Bearer {customer_token}"}, json={"score": 5, "comment": "a" * 501}).status_code == 422

    # Valid submission succeeds
    r_ok = client.post(
        f"/api/tickets/{tid}/csat",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"score": 5, "comment": "Super helpful!"},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["ticket"]["csatScore"] == 5

    # Second rating on same ticket blocked (409)
    r_dup = client.post(
        f"/api/tickets/{tid}/csat",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"score": 4},
    )
    assert r_dup.status_code == 409

    # Cleanup
    db.delete(ticket)
    db.commit()


def test_csat_blocked_on_unresolved_and_human_attribution(client, customer_token, admin_token, db):
    """Unresolved ticket returns 400 on CSAT; PATCH Resolve attributes resolvedBy='human'."""
    now = utc_now()
    tid = f"VN-HUM-{uuid.uuid4().hex[:4].upper()}"
    db.add(Ticket(
        id=tid, subject="Human attr", topic="General", customer_id="CUS-101",
        customer_name="Rohan Mehta", customer_email="rohan.m@example.com",
        priority="P3", priority_label="Normal", status="Open",
        sla_due_at=now + timedelta(hours=24), created_at=now, updated_at=now,
    ))
    db.commit()

    # Open ticket rejects CSAT
    r_open = client.post(
        f"/api/tickets/{tid}/csat",
        headers={"Authorization": f"Bearer {customer_token}"},
        json={"score": 4},
    )
    assert r_open.status_code == 400

    # Admin resolves -> resolvedBy == 'human'
    r_patch = client.patch(
        f"/api/tickets/{tid}",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"status": "Resolved"},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["ticket"]["resolvedBy"] == "human"
    assert r_patch.json()["ticket"]["resolvedAt"]

    tk = db.query(Ticket).filter(Ticket.id == tid).first()
    if tk:
        db.delete(tk)
        db.commit()


# ==============================================================================
# PART C: Analytics Endpoint & Inbox Summary Parity
# ==============================================================================

def test_analytics_matches_independent_computation_and_role_guard(client, admin_token, customer_token, db):
    # Role guard: customer gets 403
    r_cust = client.get("/api/analytics?range=7d", headers={"Authorization": f"Bearer {customer_token}"})
    assert r_cust.status_code == 403

    r_adm = client.get("/api/analytics?range=30d", headers={"Authorization": f"Bearer {admin_token}"})
    assert r_adm.status_code == 200
    data = r_adm.json()

    # Independent SQLite check over last 30 days
    cutoff = utc_now() - timedelta(days=30)
    all_t = [t for t in db.query(Ticket).all() if t.created_at.replace(tzinfo=timezone.utc) >= cutoff]
    expected_total = len(all_t)
    expected_resolved = sum(1 for t in all_t if t.status == "Resolved")
    expected_csat_scores = [t.csat_score for t in all_t if t.csat_score is not None]
    expected_csat_avg = round(sum(expected_csat_scores) / len(expected_csat_scores), 2) if expected_csat_scores else None
    expected_ai_only = sum(
        1 for t in all_t
        if t.status == "Resolved" and t.resolved_by == "ai" and not any(m.role == "admin" for m in (t.messages or []))
    )
    expected_ai_rate = round((expected_ai_only / expected_resolved) * 100.0, 1) if expected_resolved else 0.0

    assert data["totalTickets"] == expected_total
    assert data["resolvedCount"] == expected_resolved
    assert data["csatCount"] == len(expected_csat_scores)
    assert data["csatAverage"] == expected_csat_avg
    assert data["aiResolutionRate"] == expected_ai_rate
    assert expected_total >= 60  # includes 60 historical seeded tickets

    # Parity check: Inbox state.analyticsSummary uses exact same compute_analytics('today')
    state_res = client.get("/api/state", headers={"Authorization": f"Bearer {admin_token}"}).json()
    today_res = client.get("/api/analytics?range=today", headers={"Authorization": f"Bearer {admin_token}"}).json()
    summary = state_res["state"]["analyticsSummary"]
    assert summary["aiResolutionRateToday"] == today_res["aiResolutionRate"]
    assert summary["resolvedToday"] == today_res["resolvedCount"]
    assert summary["totalToday"] == today_res["totalTickets"]


# ==============================================================================
# PART D: Knowledge Gaps Grouping, Auto-Resolve & Role Protection
# ==============================================================================

def test_kb_gaps_grouping_auto_resolve_and_roles(client, admin_token, customer_token, db, fake_llm):
    # Role guard
    assert client.get("/api/kb/gaps", headers={"Authorization": f"Bearer {customer_token}"}).status_code == 403
    assert client.post("/api/kb/gaps/GAP-NOPE/dismiss", headers={"Authorization": f"Bearer {customer_token}"}).status_code == 403

    q1 = "Do you offer eco friendly gift wrapping for birthday orders?"
    q2 = "Do you offer eco friendly gift wrapping on orders?"

    g1 = log_knowledge_gap(q1, normalized_question=q1, language="english", ticket_id="VN-GAP-1", db=db)
    assert g1 is not None
    assert g1.count == 1
    g2 = log_knowledge_gap(q2, normalized_question=q2, language="english", ticket_id="VN-GAP-2", db=db)
    assert g2 is not None
    assert g2.id == g1.id
    assert g2.count == 2

    # Admin lists gaps sorted by count
    list_res = client.get("/api/kb/gaps", headers={"Authorization": f"Bearer {admin_token}"})
    assert list_res.status_code == 200
    assert any(item["id"] == g1.id and item["count"] == 2 for item in list_res.json()["gaps"])

    # Create article answering gift wrapping -> auto-resolves the open gap cleanly!
    created_kb_id = None
    try:
        kb_res = client.post(
            "/api/kb",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={
                "title": "Eco friendly gift wrapping for birthday orders",
                "category": "General Policy",
                "summary": "Gift wrapping costs ₹99 per order.",
                "content": "Threadora offers eco friendly gift wrapping with a handwritten note for ₹99 on birthday and regular orders.",
            },
        )
        assert kb_res.status_code == 200
        kb_list = kb_res.json()["state"]["knowledgeBase"]
        created_kb_id = next(a["id"] for a in kb_list if "Eco friendly gift wrapping" in a["title"])

        db.expire_all()
        refreshed_gap = db.query(KnowledgeGap).filter(KnowledgeGap.id == g1.id).first()
        assert refreshed_gap is not None
        assert refreshed_gap.status == "resolved"
    finally:
        if created_kb_id:
            chroma_mgr.delete_by_article_id(created_kb_id)
            client.delete(f"/api/kb/{created_kb_id}", headers={"Authorization": f"Bearer {admin_token}"})
        gap_row = db.query(KnowledgeGap).filter(KnowledgeGap.id == g1.id).first()
        if gap_row:
            db.delete(gap_row)
            db.commit()


# ==============================================================================
# PART E: KB Versioning & Rollback
# ==============================================================================

def test_kb_versioning_and_rollback_only_latest_indexed(client, admin_token, db, fake_llm):
    created_id = None
    try:
        # 1. Create v1 manual article
        r1 = client.post(
            "/api/kb",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={
                "title": "Festive Exchange Window Rule",
                "category": "Returns & Exchanges",
                "summary": "v1 summary",
                "content": "ALPHA_UNIQUE_V1 festive exchanges remain open for 21 days from delivery.",
            },
        )
        assert r1.status_code == 200
        art_v1 = next(a for a in r1.json()["state"]["knowledgeBase"] if a["title"] == "Festive Exchange Window Rule")
        created_id = art_v1["id"]
        assert art_v1["version"] == 1

        # 2. Edit to v2
        r2 = client.put(
            f"/api/kb/{created_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={
                "content": "BETA_UNIQUE_V2 festive exchanges remain open for 30 days from delivery.",
            },
        )
        assert r2.status_code == 200
        art_v2 = next(a for a in r2.json()["state"]["knowledgeBase"] if a["id"] == created_id)
        assert art_v2["version"] == 2

        # Verify ONLY v2 chunks exist in ChromaDB
        v2_chunks = chroma_mgr.collection.get(where={"article_id": created_id})
        docs_joined = " ".join(v2_chunks.get("documents", []))
        metas = v2_chunks.get("metadatas", [])
        assert "BETA_UNIQUE_V2" in docs_joined
        assert "ALPHA_UNIQUE_V1" not in docs_joined
        assert all(m.get("version") == 2 for m in metas)

        # Versions history lists both v2 and v1
        vers_res = client.get(f"/api/kb/{created_id}/versions", headers={"Authorization": f"Bearer {admin_token}"})
        assert vers_res.status_code == 200
        vers_nums = [v["version"] for v in vers_res.json()["versions"]]
        assert vers_nums == [2, 1]

        # 3. Rollback to v1 -> restores v1 content & replaces ChromaDB chunks
        rb_res = client.post(f"/api/kb/{created_id}/rollback/1", headers={"Authorization": f"Bearer {admin_token}"})
        assert rb_res.status_code == 200
        assert rb_res.json()["article"]["version"] == 1

        rb_chunks = chroma_mgr.collection.get(where={"article_id": created_id})
        rb_docs = " ".join(rb_chunks.get("documents", []))
        rb_metas = rb_chunks.get("metadatas", [])
        assert "ALPHA_UNIQUE_V1" in rb_docs
        assert "BETA_UNIQUE_V2" not in rb_docs
        assert all(m.get("version") == 1 for m in rb_metas)
    finally:
        if created_id:
            chroma_mgr.delete_by_article_id(created_id)
            client.delete(f"/api/kb/{created_id}", headers={"Authorization": f"Bearer {admin_token}"})


def test_pdf_versioning_and_rollback_keeps_old_pdf_and_chunks(client, admin_token, db, fake_llm):
    """Uploading the same PDF filename twice creates v2, retains old PDF file, and rollback restores v1 chunks."""
    import os
    from app.rag.ingestion import POLICIES_DIR, load_manifest, save_manifest

    fname = "Loop7_Temp_Versioning_Test.pdf"
    created_id = None
    try:
        pdf_v1 = _make_sample_pdf_bytes("Threadora Policy PDF Version One. Clause: Return tags must remain intact.")
        res1 = client.post(
            "/api/kb/upload-pdf",
            headers={"Authorization": f"Bearer {admin_token}"},
            files={"file": (fname, pdf_v1, "application/pdf")},
        )
        assert res1.status_code == 200
        art1 = res1.json()["article"]
        created_id = art1["id"]
        assert art1["version"] == 1

        pdf_v2 = _make_sample_pdf_bytes("Threadora Policy PDF Version Two. Clause: Extended 30 day tag grace period.")
        res2 = client.post(
            "/api/kb/upload-pdf",
            headers={"Authorization": f"Bearer {admin_token}"},
            files={"file": (fname, pdf_v2, "application/pdf")},
        )
        assert res2.status_code == 200
        art2 = res2.json()["article"]
        assert art2["version"] == 2

        v2_chunks = chroma_mgr.collection.get(where={"article_id": created_id})
        assert any("Version Two" in d for d in v2_chunks.get("documents", []))
        assert not any("Version One" in d for d in v2_chunks.get("documents", []))

        # Rollback to v1 restores v1 PDF text and ChromaDB chunks
        rb = client.post(f"/api/kb/{created_id}/rollback/1", headers={"Authorization": f"Bearer {admin_token}"})
        assert rb.status_code == 200
        assert rb.json()["article"]["version"] == 1
        rb_chunks = chroma_mgr.collection.get(where={"article_id": created_id})
        assert any("Version One" in d for d in rb_chunks.get("documents", []))
        assert not any("Version Two" in d for d in rb_chunks.get("documents", []))
    finally:
        if created_id:
            chroma_mgr.delete_by_article_id(created_id)
            chroma_mgr.delete_by_file_name(fname)
            client.delete(f"/api/kb/{created_id}", headers={"Authorization": f"Bearer {admin_token}"})
        fpath = os.path.join(POLICIES_DIR, fname)
        if os.path.exists(fpath):
            os.remove(fpath)
        ver_dir = os.path.join(POLICIES_DIR, "versions")
        if os.path.exists(ver_dir):
            for vf in os.listdir(ver_dir):
                if fname in vf:
                    os.remove(os.path.join(ver_dir, vf))
        m = load_manifest()
        if fname in m:
            del m[fname]
            save_manifest(m)
