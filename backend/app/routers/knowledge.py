import uuid
import base64
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.entities import User, KnowledgeArticle, CompanyPolicy, utc_now
from app.schemas.api_schemas import (
    CreateKbRequest, UpdateKbRequest, UploadPdfKbRequest,
    CreateCompanyPolicyRequest, UpdateCompanyPolicyRequest
)
from app.services.state_service import (
    build_state, serialize_knowledge_article, serialize_company_policy
)
from app.routers.deps import require_admin

router = APIRouter(prefix="/api", tags=["knowledge"])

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
        updated_at=now
    )
    db.add(art)
    db.commit()
    db.refresh(art)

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

    db.delete(art)
    db.commit()

    return {"state": build_state(user, db)}

@router.post("/kb/upload-pdf")
def upload_pdf_kb(
    payload: UploadPdfKbRequest,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    kb_id = f"KB-{uuid.uuid4().hex[:4].upper()}"
    now = utc_now()
    size_bytes = len(payload.pdfBase64) * 3 // 4
    title = payload.title or payload.fileName.replace(".pdf", "").replace("_", " ").title()
    category = payload.category or "General Policy"

    art = KnowledgeArticle(
        id=kb_id,
        title=title,
        category=category,
        summary=f"Extracted policies from {payload.fileName}",
        content=f"Policy rules extracted from {payload.fileName}.\n\nStandard operating procedures apply.",
        source_type="pdf",
        pdf_file_name=payload.fileName,
        pdf_stored_path=f"data/policies/{payload.fileName}",
        pdf_size_bytes=size_bytes,
        updated_at=now
    )
    db.add(art)
    db.commit()
    db.refresh(art)

    return {
        "article": serialize_knowledge_article(art),
        "state": build_state(user, db)
    }

@router.get("/kb/{kb_id}/pdf")
def download_pdf_kb(
    kb_id: str,
    user: User = Depends(require_admin),
    db: Session = Depends(get_db)
):
    art = db.query(KnowledgeArticle).filter(KnowledgeArticle.id == kb_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found.")

    # Return minimal dummy PDF binary for stub
    sample_pdf = b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n3 0 obj<</Type/Page/MediaBox[0 0 612 792]>>endobj\nxref\n0 4\n0000000000 65535 f\n0000000010 00000 n\n0000000053 00000 n\n0000000102 00000 n\ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n149\n%%EOF"
    return Response(
        content=sample_pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{art.pdf_file_name or "policy.pdf"}"'}
    )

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
