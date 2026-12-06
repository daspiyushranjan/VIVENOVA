import json
import math
import uuid
import logging
from typing import Optional, List, Dict, Any
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.entities import KnowledgeGap, utc_now
from app.rag.retriever import retrieve_detailed
from app.services.llm.factory import get_llm_provider

logger = logging.getLogger("deskpilot.kb_gaps")

GAP_SIMILARITY_THRESHOLD = 0.82


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _clean_text(text: str) -> str:
    return " ".join((text or "").strip().split())


def serialize_kb_gap(gap: KnowledgeGap) -> Dict[str, Any]:
    def _iso(dt):
        if not dt:
            return ""
        if dt.tzinfo is None:
            from datetime import timezone
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()

    return {
        "id": gap.id,
        "question": gap.question,
        "normalizedQuestion": gap.normalized_question,
        "language": gap.language,
        "ticketId": gap.ticket_id,
        "firstSeen": _iso(gap.first_seen),
        "lastSeen": _iso(gap.last_seen),
        "count": gap.count,
        "status": gap.status,
    }


def log_knowledge_gap(
    question: str,
    normalized_question: Optional[str] = None,
    language: str = "english",
    ticket_id: Optional[str] = None,
    db: Optional[Session] = None,
) -> Optional[KnowledgeGap]:
    """
    Logs an unanswerable question to `kb_gaps`, grouping semantically similar open gaps
    via embedding cosine similarity (falling back to exact normalized text match).
    Never raises — logging must never break a customer reply.
    """
    q_clean = _clean_text(question)
    if not q_clean or len(q_clean) < 3:
        return None

    norm_clean = _clean_text(normalized_question or q_clean)
    close_db = False
    if db is None:
        db = SessionLocal()
        close_db = True

    try:
        q_emb: Optional[List[float]] = None
        try:
            llm = get_llm_provider()
            q_emb = llm.embed_text(norm_clean or q_clean)
        except Exception as emb_err:
            logger.debug(f"Gap embedding fallback to exact normalized match: {emb_err}")

        open_gaps = db.query(KnowledgeGap).filter(KnowledgeGap.status == "open").all()
        matched_gap: Optional[KnowledgeGap] = None
        best_sim = 0.0

        for existing in open_gaps:
            # Exact case-insensitive normalized or raw match first
            if (
                existing.normalized_question.strip().lower() == norm_clean.lower()
                or existing.question.strip().lower() == q_clean.lower()
            ):
                matched_gap = existing
                best_sim = 1.0
                break

            # Semantic similarity grouping if embeddings are available
            if q_emb:
                existing_emb = None
                if existing.embedding_json:
                    try:
                        existing_emb = json.loads(existing.embedding_json)
                    except Exception:
                        existing_emb = None
                if existing_emb is None:
                    try:
                        llm = get_llm_provider()
                        existing_emb = llm.embed_text(existing.normalized_question or existing.question)
                        existing.embedding_json = json.dumps(existing_emb)
                    except Exception:
                        existing_emb = None
                if existing_emb:
                    sim = _cosine_similarity(q_emb, existing_emb)
                    if sim >= GAP_SIMILARITY_THRESHOLD and sim > best_sim:
                        best_sim = sim
                        matched_gap = existing

        now = utc_now()
        if matched_gap:
            matched_gap.count = (matched_gap.count or 1) + 1
            matched_gap.last_seen = now
            if ticket_id:
                matched_gap.ticket_id = ticket_id
            db.commit()
            db.refresh(matched_gap)
            return matched_gap

        gap = KnowledgeGap(
            id=f"GAP-{uuid.uuid4().hex[:6].upper()}",
            question=q_clean,
            normalized_question=norm_clean,
            language=(language or "english").lower(),
            ticket_id=ticket_id,
            embedding_json=json.dumps(q_emb) if q_emb else None,
            first_seen=now,
            last_seen=now,
            count=1,
            status="open",
        )
        db.add(gap)
        db.commit()
        db.refresh(gap)
        return gap
    except Exception as e:
        logger.warning(f"Knowledge gap logging skipped due to error: {e}")
        try:
            db.rollback()
        except Exception:
            pass
        return None
    finally:
        if close_db:
            db.close()


def auto_resolve_open_gaps(db: Optional[Session] = None) -> int:
    """
    Re-runs retrieval on all open knowledge gaps and automatically marks any
    that are now answerable as 'resolved'.
    Returns count of newly resolved gaps.
    """
    close_db = False
    if db is None:
        db = SessionLocal()
        close_db = True

    resolved_count = 0
    try:
        open_gaps = db.query(KnowledgeGap).filter(KnowledgeGap.status == "open").all()
        for gap in open_gaps:
            try:
                res = retrieve_detailed(gap.question, k=4)
                if res.get("answerable"):
                    gap.status = "resolved"
                    gap.last_seen = utc_now()
                    resolved_count += 1
            except Exception as ge:
                logger.warning(f"Auto-resolve check failed for gap {gap.id}: {ge}")
        if resolved_count > 0:
            db.commit()
        return resolved_count
    except Exception as e:
        logger.warning(f"auto_resolve_open_gaps error: {e}")
        return resolved_count
    finally:
        if close_db:
            db.close()
