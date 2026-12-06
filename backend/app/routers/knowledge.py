import os
import shutil
import uuid
import base64
import logging
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File, Form, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.entities import (
    User, KnowledgeArticle, KnowledgeArticleVersion, KnowledgeGap, CompanyPolicy, utc_now
)
from app.config import BACKEND_DIR
from app.schemas.api_schemas import (
    CreateKbRequest, UpdateKbRequest, UploadPdfKbRequest,
    CreateCompanyPolicyRequest, UpdateCompanyPolicyRequest
)
from app.services.state_service import (
    build_state, serialize_knowledge_article, serialize_company_policy, _iso_utc
)
from app.services.kb_gaps import auto_resolve_open_gaps, serialize_kb_gap
from app.routers.deps import require_admin, get_current_user
from app.rag.chroma import chroma_mgr
from app.rag.chunker import chunk_page_text
from app.rag.ingestion import (
    ingest_pdf_file,
    run_full_ingestion,
    POLICIES_DIR,
    ensure_initial_version_snapshot,
    create_article_version_snapshot,
    index_pdf_article_content,
    load_manifest,
    save_manifest,
)
from app.rag.retriever import retrieve_detailed, Citation
from app.services.llm.factory import get_llm_provider

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["knowledge"])

MAX_PDF_SIZE_BYTES = 15 * 1024 * 1024  # 15 MB

def _serialize_version(v: KnowledgeArticleVersion) -> Dict[str, Any]:
    return {
        "id": v.id,
        "articleId": v.article_id,
        "version": int(v.version),
        "title": v.title,
        "category": v.category,
        "summary": v.summary,
        "content": v.content,
        "pdfFileName": v.pdf_file_name,
        "pdfStoredPath": v.pdf_stored_path,
        "pdfSizeBytes": v.pdf_size_bytes,
        "createdAt": _iso_utc(v.created_at),
        "createdBy": v.created_by,
        "changeNote": v.change_note,
    }


def _index_manual_article_chunks(art: KnowledgeArticle):
    """Sync a manual or edited article to ChromaDB with its active version number."""
    try:
        llm = get_llm_provider()
        chunks = chunk_page_text(art.content, page_number=1, default_section=art.title)
        if not chunks:
            chunks = [{"text": art.content, "page_number": 1, "section": art.title}]

        chunk_texts = [c["text"] for c in chunks]
        embeddings = llm.embed_batch(chunk_texts)

        ver_num = int(getattr(art, "version", 1) or 1)
        fname = art.pdf_file_name or "manual"
        src_type = art.source_type or "manual"
        chunk_ids = []
        metadatas = []
        for idx, chunk in enumerate(chunks):
            cid = f"{art.id}_v{ver_num}_p1_{idx}"
            chunk_ids.append(cid)
            metadatas.append({
                "article_id": art.id,
                "title": art.title,
                "file_name": fname,
                "page_number": 1,
                "section": str(chunk.get("section", art.title)),
                "chunk_index": idx,
                "category": art.category,
                "source_type": src_type,
                "version": ver_num,
            })

        chroma_mgr.delete_by_article_id(art.id)
        if art.pdf_file_name:
            chroma_mgr.delete_by_file_name(art.pdf_file_name)
        chroma_mgr.upsert_chunks(
            ids=chunk_ids,
            embeddings=embeddings,
            documents=chunk_texts,
            metadatas=metadatas
        )
    except Exception as e:
        logger.error(f"Failed to sync article {art.id} to Chroma: {e}")

@router.post("/kb")
def create_kb(
    payload: CreateKbRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    kb_id = f"KB-{uuid.uuid4().hex[:4].upper()}"
    now = utc_now()
    art = KnowledgeArticle(
        id=kb_id,
        title=payload.title,
        category=payload.category,
        summary=payload.summary,
        content=payload.content,
        source_type="manual",
        pdf_file_name=None,
        pdf_stored_path=None,
        pdf_size_bytes=None,
        version=1,
        updated_at=now
    )
    db.add(art)
    db.commit()
    db.refresh(art)

    create_article_version_snapshot(
        db, art, created_by=user.name, change_note="Created manual rule", bump_version=False
    )
    _index_manual_article_chunks(art)
    auto_resolve_open_gaps(db)

    return {"state": build_state(user, db)}

@router.put("/kb/{kb_id}")
def update_kb(
    kb_id: str,
    payload: UpdateKbRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    art = db.query(KnowledgeArticle).filter(KnowledgeArticle.id == kb_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Knowledge article not found.")

    ensure_initial_version_snapshot(db, art, created_by=user.name)

    if payload.title is not None:
        art.title = payload.title
    if payload.category is not None:
        art.category = payload.category
    if payload.summary is not None:
        art.summary = payload.summary
    if payload.content is not None:
        art.content = payload.content

    art.updated_at = utc_now()
    db.commit()
    db.refresh(art)

    create_article_version_snapshot(
        db, art, created_by=user.name, change_note="Edited article", bump_version=True
    )
    _index_manual_article_chunks(art)
    auto_resolve_open_gaps(db)

    return {"state": build_state(user, db)}

@router.delete("/kb/{kb_id}")
def delete_kb(
    kb_id: str,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    art = db.query(KnowledgeArticle).filter(KnowledgeArticle.id == kb_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Knowledge article not found.")

    chroma_mgr.delete_by_article_id(art.id)
    if art.pdf_file_name:
        chroma_mgr.delete_by_file_name(art.pdf_file_name)

    db.query(KnowledgeArticleVersion).filter(
        KnowledgeArticleVersion.article_id == art.id
    ).delete(synchronize_session=False)
    db.delete(art)
    db.commit()

    return {"state": build_state(user, db)}

@router.post("/kb/upload-pdf")
async def upload_pdf_kb(
    request: Request,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """
    Accepts either multipart form-data (file upload) or JSON with pdfBase64.
    Validates magic bytes (%PDF-), size <= 15MB, runs ingestion, returns article & stats.
    """
    content_type = request.headers.get("content-type", "")
    pdf_bytes = b""
    file_name = "uploaded_policy.pdf"
    title_hint: Optional[str] = None
    category_hint: Optional[str] = None

    if "multipart/form-data" in content_type:
        form = await request.form()
        uploaded_file = form.get("file")
        if not uploaded_file or not hasattr(uploaded_file, "read"):
            raise HTTPException(status_code=400, detail="Missing 'file' in multipart form data.")
        file_name = uploaded_file.filename or file_name
        title_hint = str(form.get("title") or "").strip() or None
        category_hint = str(form.get("category") or "").strip() or None
        pdf_bytes = await uploaded_file.read()
    else:
        try:
            body = await request.json()
            payload = UploadPdfKbRequest(**body)
            file_name = payload.fileName
            title_hint = payload.title
            category_hint = payload.category
            # Handle potential data URL prefix
            b64_str = payload.pdfBase64
            if "," in b64_str:
                b64_str = b64_str.split(",", 1)[1]
            pdf_bytes = base64.b64decode(b64_str)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Invalid JSON payload or base64: {str(e)}")

    # 1. Validate file size <= 15MB
    if len(pdf_bytes) > MAX_PDF_SIZE_BYTES:
        raise HTTPException(status_code=413, detail="PDF file size exceeds maximum limit of 15MB.")

    # 2. Validate PDF magic bytes (%PDF-)
    if not pdf_bytes.startswith(b"%PDF-"):
        raise HTTPException(status_code=400, detail="Invalid PDF file format. Missing %PDF- signature.")

    # 3. Archive previous version PDF if filename already exists before overwriting
    os.makedirs(POLICIES_DIR, exist_ok=True)
    safe_name = os.path.basename(file_name)
    if not safe_name.lower().endswith(".pdf"):
        safe_name += ".pdf"
    target_path = os.path.join(POLICIES_DIR, safe_name)

    existing_art = db.query(KnowledgeArticle).filter(KnowledgeArticle.pdf_file_name == safe_name).first()
    if existing_art:
        ensure_initial_version_snapshot(db, existing_art, created_by=user.name)

    with open(target_path, "wb") as f:
        f.write(pdf_bytes)

    # 4. Ingest file into SQLite, record version, and update ChromaDB
    try:
        article = ingest_pdf_file(
            target_path,
            db_session=db,
            force=True,
            created_by=user.name,
            change_note=f"Uploaded PDF ({safe_name})",
            create_version_on_force=True,
            title_override=title_hint,
            category_override=category_hint,
        )
        if not article:
            raise HTTPException(status_code=500, detail="Failed to ingest PDF policy.")
    except Exception as e:
        logger.error(f"Ingestion failed for {safe_name}: {e}")
        raise HTTPException(status_code=500, detail=f"PDF ingestion error: {str(e)}")

    auto_resolve_open_gaps(db)

    import pymupdf
    doc = pymupdf.open(target_path)
    page_count = len(doc)

    manifest = load_manifest()
    chunk_count = manifest.get(safe_name, {}).get("chunks_count", page_count * 2)

    return {
        "article": serialize_knowledge_article(article),
        "stats": {
            "pages": page_count,
            "chunks": chunk_count
        },
        "state": build_state(user, db)
    }


@router.get("/kb/gaps")
def list_kb_gaps(
    status: Optional[str] = Query(None, description="Filter by status: open, resolved, dismissed, or all"),
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """Admin/agent endpoint returning logged unanswered knowledge gaps sorted by count DESC, last_seen DESC."""
    query = db.query(KnowledgeGap)
    if status and status != "all":
        query = query.filter(KnowledgeGap.status == status)
    gaps = query.order_by(KnowledgeGap.count.desc(), KnowledgeGap.last_seen.desc()).all()
    return {
        "gaps": [serialize_kb_gap(g) for g in gaps]
    }


@router.post("/kb/gaps/{gap_id}/dismiss")
def dismiss_kb_gap(
    gap_id: str,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """Admin/agent endpoint to dismiss an open knowledge gap."""
    gap = db.query(KnowledgeGap).filter(KnowledgeGap.id == gap_id).first()
    if not gap:
        raise HTTPException(status_code=404, detail="Knowledge gap not found.")
    gap.status = "dismissed"
    gap.last_seen = utc_now()
    db.commit()
    db.refresh(gap)
    return {
        "gap": serialize_kb_gap(gap)
    }


@router.get("/kb/{kb_id}/versions")
def list_kb_versions(
    kb_id: str,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """Returns immutable version history for a knowledge article ordered newest first."""
    art = db.query(KnowledgeArticle).filter(KnowledgeArticle.id == kb_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Knowledge article not found.")
    ensure_initial_version_snapshot(db, art, created_by="system")
    versions = (
        db.query(KnowledgeArticleVersion)
        .filter(KnowledgeArticleVersion.article_id == kb_id)
        .order_by(KnowledgeArticleVersion.version.desc())
        .all()
    )
    return {
        "articleId": art.id,
        "currentVersion": int(getattr(art, "version", 1) or 1),
        "versions": [_serialize_version(v) for v in versions],
    }


@router.post("/kb/{kb_id}/rollback/{version}")
def rollback_kb_version(
    kb_id: str,
    version: int,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """Rolls back a KB article to a specific historical version and re-indexes ChromaDB cleanly."""
    art = db.query(KnowledgeArticle).filter(KnowledgeArticle.id == kb_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Knowledge article not found.")

    target = (
        db.query(KnowledgeArticleVersion)
        .filter(
            KnowledgeArticleVersion.article_id == kb_id,
            KnowledgeArticleVersion.version == version,
        )
        .first()
    )
    if not target:
        raise HTTPException(status_code=404, detail=f"Version v{version} not found for article {kb_id}.")

    art.title = target.title
    art.category = target.category
    art.summary = target.summary
    art.content = target.content
    art.version = target.version
    art.updated_at = utc_now()

    if art.source_type == "pdf" and art.pdf_file_name:
        os.makedirs(POLICIES_DIR, exist_ok=True)
        active_pdf_path = os.path.join(POLICIES_DIR, art.pdf_file_name)
        ver_pdf_abs = os.path.join(BACKEND_DIR, target.pdf_stored_path) if target.pdf_stored_path else None
        if ver_pdf_abs and os.path.exists(ver_pdf_abs) and os.path.abspath(ver_pdf_abs) != os.path.abspath(active_pdf_path):
            shutil.copy2(ver_pdf_abs, active_pdf_path)
        art.pdf_stored_path = os.path.relpath(active_pdf_path, BACKEND_DIR)
        art.pdf_size_bytes = os.path.getsize(active_pdf_path) if os.path.exists(active_pdf_path) else target.pdf_size_bytes

    db.commit()
    db.refresh(art)

    if art.source_type == "pdf" and art.pdf_file_name:
        active_pdf_path = os.path.join(POLICIES_DIR, art.pdf_file_name)
        manifest = load_manifest()
        if os.path.exists(active_pdf_path):
            index_pdf_article_content(art, active_pdf_path, art.pdf_file_name, manifest=manifest)
        else:
            _index_manual_article_chunks(art)
    else:
        _index_manual_article_chunks(art)

    auto_resolve_open_gaps(db)

    versions = (
        db.query(KnowledgeArticleVersion)
        .filter(KnowledgeArticleVersion.article_id == kb_id)
        .order_by(KnowledgeArticleVersion.version.desc())
        .all()
    )
    return {
        "article": serialize_knowledge_article(art),
        "versions": [_serialize_version(v) for v in versions],
        "state": build_state(user, db),
    }

@router.get("/kb/{kb_id}/pdf")
def download_pdf_kb(
    kb_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    art = db.query(KnowledgeArticle).filter(KnowledgeArticle.id == kb_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found.")

    if art.source_type != "pdf" or not art.pdf_file_name:
        raise HTTPException(status_code=404, detail="Article is not an uploaded PDF.")

    candidate_paths = [
        os.path.join(POLICIES_DIR, art.pdf_file_name),
        os.path.join(BACKEND_DIR, art.pdf_stored_path) if art.pdf_stored_path else None
    ]
    
    found_path = None
    for p in candidate_paths:
        if p and os.path.exists(p):
            found_path = p
            break

    if not found_path:
        raise HTTPException(status_code=404, detail=f"PDF file {art.pdf_file_name} not found on server disk.")

    return FileResponse(
        path=found_path,
        media_type="application/pdf",
        filename=art.pdf_file_name
    )

@router.get("/kb/citations")
def get_kb_citations(
    query: str = Query(..., min_length=1, description="Search query string"),
    k: int = Query(4, ge=1, le=10, description="Number of citations to retrieve"),
    user: User = Depends(get_current_user)
):
    """
    Search grounded knowledge chunks with citation references and similarity scores.
    """
    res = retrieve_detailed(query=query, k=k)
    return {
        "query": res["query"],
        "normalizedQuery": res["normalized_query"],
        "detectedLanguage": res["detected_language"],
        "answerable": res["answerable"],
        "confidence": res["top_score"],
        "citations": [
            {
                "articleId": c.article_id,
                "title": c.title,
                "fileName": c.file_name,
                "pageNumber": c.page_number,
                "section": c.section,
                "snippet": c.snippet,
                "score": c.score
            }
            for c in res["citations"]
        ]
    }

@router.post("/kb/reindex")
def reindex_kb(
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    """Admin-only endpoint to re-run full ingestion."""
    run_full_ingestion(force=True)
    return {
        "message": "Reindexing complete",
        "totalChunks": chroma_mgr.count(),
        "state": build_state(user, db)
    }

@router.post("/company-policies")
def create_company_policy(
    payload: CreateCompanyPolicyRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    pol_id = f"POL-{uuid.uuid4().hex[:4].upper()}"
    now = utc_now()
    pol = CompanyPolicy(
        id=pol_id,
        title=payload.title,
        summary=payload.summary,
        content=payload.content,
        enabled_for_automation=payload.enabledForAutomation if payload.enabledForAutomation is not None else True,
        updated_at=now
    )
    db.add(pol)
    db.commit()
    db.refresh(pol)

    return {"state": build_state(user, db)}

@router.put("/company-policies/{pol_id}")
def update_company_policy(
    pol_id: str,
    payload: UpdateCompanyPolicyRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    pol = db.query(CompanyPolicy).filter(CompanyPolicy.id == pol_id).first()
    if not pol:
        raise HTTPException(status_code=404, detail="Policy not found.")

    if payload.title is not None:
        pol.title = payload.title
    if payload.summary is not None:
        pol.summary = payload.summary
    if payload.content is not None:
        pol.content = payload.content
    if payload.enabledForAutomation is not None:
        pol.enabled_for_automation = payload.enabledForAutomation

    pol.updated_at = utc_now()
    db.commit()

    return {"state": build_state(user, db)}

@router.delete("/company-policies/{pol_id}")
def delete_company_policy(
    pol_id: str,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    pol = db.query(CompanyPolicy).filter(CompanyPolicy.id == pol_id).first()
    if not pol:
        raise HTTPException(status_code=404, detail="Policy not found.")

    db.delete(pol)
    db.commit()

    return {"state": build_state(user, db)}
