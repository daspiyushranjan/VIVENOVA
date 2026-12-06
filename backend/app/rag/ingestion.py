import os
import shutil
import hashlib
import json
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
import pymupdf
from pydantic import BaseModel, Field

from app.config import settings, BACKEND_DIR
from app.rag.chunker import chunk_page_text
from app.rag.chroma import chroma_mgr
from app.services.llm.factory import get_llm_provider
from app.database import SessionLocal
from app.models.entities import KnowledgeArticle, utc_now

logger = logging.getLogger(__name__)

POLICIES_DIR = os.path.join(BACKEND_DIR, "data", "policies")
MANIFEST_PATH = os.path.join(POLICIES_DIR, "manifest.json")

VALID_CATEGORIES = [
    "Orders & Shipping",
    "Returns & Exchanges",
    "Payments & Refunds",
    "Escalation",
    "General Policy"
]

class PolicyMetadata(BaseModel):
    title: str = Field(description="Official title of the policy document")
    category: str = Field(description="One of: Orders & Shipping, Returns & Exchanges, Payments & Refunds, Escalation, General Policy")
    summary: str = Field(description="1 to 2 sentence concise summary of key rules/purpose")

def compute_file_hash(file_path: str) -> str:
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()

def load_manifest() -> Dict[str, Any]:
    if os.path.exists(MANIFEST_PATH):
        try:
            with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

def save_manifest(manifest: Dict[str, Any]):
    os.makedirs(POLICIES_DIR, exist_ok=True)
    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

def extract_pdf_pages(pdf_path: str) -> List[Tuple[int, str]]:
    """
    Extracts text per page using PyMuPDF.
    If page text is <20 chars (scanned), falls back to Gemini vision.
    """
    doc = pymupdf.open(pdf_path)
    pages: List[Tuple[int, str]] = []
    
    for i, page in enumerate(doc):
        page_num = i + 1
        text = page.get_text().strip()
        if len(text) < 20:
            logger.info(f"Page {page_num} of {pdf_path} has low text ({len(text)} chars). Trying Gemini multimodal fallback.")
            try:
                llm = get_llm_provider()
                pix = page.get_pixmap()
                img_bytes = pix.tobytes("png")
                # Fallback extraction using Gemini if client is available
                from google.genai import types
                res = llm.client.models.generate_content(
                    model=llm.model,
                    contents=[
                        types.Part.from_bytes(data=img_bytes, mime_type="image/png"),
                        "Transcribe all text from this policy document page exactly as written. Do not add conversational commentary."
                    ]
                )
                text = (res.text or "").strip()
            except Exception as e:
                logger.warning(f"Vision fallback failed for page {page_num}: {e}")
        pages.append((page_num, text))
    return pages

def extract_metadata_llm(sample_text: str, file_name: str) -> Tuple[str, str, str]:
    """
    Extracts title, category, and 1-2 sentence summary using Gemini structured output.
    Falls back gracefully if LLM call fails.
    """
    clean_title = file_name.replace(".pdf", "").replace("_", " ").title()
    try:
        llm = get_llm_provider()
        prompt = (
            f"You are a policy ingestion agent. Analyze the following policy document excerpt:\n\n"
            f"{sample_text[:2500]}\n\n"
            f"Allowed categories: {', '.join(VALID_CATEGORIES)}.\n"
            f"Return the exact title, the most fitting category, and a clear 1 to 2 sentence summary."
        )
        data = llm.generate_structured(prompt=prompt, response_schema=PolicyMetadata)
        title = getattr(data, "title", clean_title) or clean_title
        category = getattr(data, "category", "General Policy")
        if category not in VALID_CATEGORIES:
            category = "General Policy"
        summary = getattr(data, "summary", sample_text[:280].strip()) or sample_text[:280].strip()
        return title, category, summary
    except Exception as e:
        logger.warning(f"Metadata extraction fallback for {file_name}: {e}")
        return clean_title, "General Policy", sample_text[:280].strip()

def ingest_pdf_file(
    file_path: str,
    db_session = None,
    force: bool = False
) -> Optional[KnowledgeArticle]:
    """
    Ingests a single PDF file into SQLite and ChromaDB. Idempotent based on SHA-256.
    """
    os.makedirs(POLICIES_DIR, exist_ok=True)
    file_name = os.path.basename(file_path)
    stored_path = os.path.join(POLICIES_DIR, file_name)
    
    # If source is outside POLICIES_DIR, copy it
    if os.path.abspath(file_path) != os.path.abspath(stored_path):
        shutil.copy2(file_path, stored_path)

    file_hash = compute_file_hash(stored_path)
    file_size = os.path.getsize(stored_path)
    manifest = load_manifest()

    close_db = False
    if db_session is None:
        db_session = SessionLocal()
        close_db = True

    try:
        # Check idempotency
        existing_manifest = manifest.get(file_name)
        existing_article = db_session.query(KnowledgeArticle).filter(
            KnowledgeArticle.pdf_file_name == file_name
        ).first()

        if not force and existing_manifest and existing_manifest.get("sha256") == file_hash and existing_article:
            logger.info(f"Skipping unchanged PDF {file_name} (hash: {file_hash[:8]})")
            return existing_article

        logger.info(f"Processing PDF {file_name}...")
        pages = extract_pdf_pages(stored_path)
        full_content = "\n\n".join([f"--- Page {p} ---\n{t}" for p, t in pages if t])
        
        # Extract title, category, summary
        title, category, summary = extract_metadata_llm(full_content, file_name)

        # Chunk pages
        all_chunks = []
        for page_num, page_text in pages:
            if not page_text:
                continue
            chunks = chunk_page_text(page_text, page_number=page_num, default_section=title)
            all_chunks.extend(chunks)

        if not all_chunks and full_content:
            all_chunks = [{"text": full_content[:800], "page_number": 1, "section": title}]

        # Create or update KnowledgeArticle in SQLite
        if not existing_article:
            # Generate next article id KB-PDF-01 etc
            existing_count = db_session.query(KnowledgeArticle).filter(
                KnowledgeArticle.source_type == "pdf"
            ).count()
            article_id = f"KB-PDF-{existing_count + 1:02d}"
            existing_article = KnowledgeArticle(
                id=article_id,
                title=title,
                category=category,
                summary=summary,
                content=full_content,
                source_type="pdf",
                pdf_file_name=file_name,
                pdf_stored_path=os.path.relpath(stored_path, BACKEND_DIR),
                pdf_size_bytes=file_size,
                updated_at=utc_now()
            )
            db_session.add(existing_article)
        else:
            existing_article.title = title
            existing_article.category = category
            existing_article.summary = summary
            existing_article.content = full_content
            existing_article.pdf_size_bytes = file_size
            existing_article.pdf_stored_path = os.path.relpath(stored_path, BACKEND_DIR)
            existing_article.updated_at = utc_now()

        db_session.commit()
        db_session.refresh(existing_article)

        # Embed and upsert to ChromaDB
        llm = get_llm_provider()
        chunk_texts = [c["text"] for c in all_chunks]
        logger.info(f"Embedding {len(chunk_texts)} chunks for {file_name}...")
        embeddings = llm.embed_batch(chunk_texts)

        chunk_ids = []
        metadatas = []
        for idx, (chunk, emb) in enumerate(zip(all_chunks, embeddings)):
            cid = f"{existing_article.id}_p{chunk['page_number']}_{idx}"
            chunk_ids.append(cid)
            metadatas.append({
                "article_id": existing_article.id,
                "title": existing_article.title,
                "file_name": file_name,
                "page_number": int(chunk["page_number"]),
                "section": str(chunk.get("section", title)),
                "chunk_index": idx,
                "category": existing_article.category,
                "source_type": "pdf"
            })

        # Remove previous chunks for this file
        chroma_mgr.delete_by_file_name(file_name)
        chroma_mgr.upsert_chunks(
            ids=chunk_ids,
            embeddings=embeddings,
            documents=chunk_texts,
            metadatas=metadatas
        )

        manifest[file_name] = {
            "sha256": file_hash,
            "article_id": existing_article.id,
            "chunks_count": len(chunk_ids),
            "updated_at": str(utc_now())
        }
        save_manifest(manifest)
        logger.info(f"Successfully ingested {file_name} -> {existing_article.id} with {len(chunk_ids)} chunks.")
        return existing_article

    finally:
        if close_db:
            db_session.close()

def index_manual_articles(db_session = None):
    """
    Indexes manual articles (e.g. KB-01..KB-04) into ChromaDB.
    """
    close_db = False
    if db_session is None:
        db_session = SessionLocal()
        close_db = True

    try:
        articles = db_session.query(KnowledgeArticle).filter(
            KnowledgeArticle.source_type == "manual"
        ).all()
        llm = get_llm_provider()

        for art in articles:
            chunks = chunk_page_text(art.content, page_number=1, default_section=art.title)
            if not chunks:
                chunks = [{"text": art.content, "page_number": 1, "section": art.title}]

            chunk_texts = [c["text"] for c in chunks]
            embeddings = llm.embed_batch(chunk_texts)

            chunk_ids = []
            metadatas = []
            for idx, chunk in enumerate(chunks):
                cid = f"{art.id}_p1_{idx}"
                chunk_ids.append(cid)
                metadatas.append({
                    "article_id": art.id,
                    "title": art.title,
                    "file_name": "manual",
                    "page_number": 1,
                    "section": str(chunk.get("section", art.title)),
                    "chunk_index": idx,
                    "category": art.category,
                    "source_type": "manual"
                })

            chroma_mgr.delete_by_article_id(art.id)
            chroma_mgr.upsert_chunks(
                ids=chunk_ids,
                embeddings=embeddings,
                documents=chunk_texts,
                metadatas=metadatas
            )
            logger.info(f"Indexed manual article {art.id} ({art.title}) with {len(chunk_ids)} chunks.")
    finally:
        if close_db:
            db_session.close()

def run_full_ingestion(source_dir: Optional[str] = None, force: bool = False):
    """
    Scans source_dir (or default Knowledge/ directory), ingests all PDFs,
    removes deleted PDFs, and indexes manual articles.
    """
    root_dir = Path(BACKEND_DIR).parent
    knowledge_dir = source_dir or os.path.join(root_dir, "Knowledge")
    
    if not os.path.exists(knowledge_dir):
        logger.warning(f"Knowledge directory {knowledge_dir} does not exist.")
        return

    pdf_files = [f for f in os.listdir(knowledge_dir) if f.lower().endswith(".pdf")]
    logger.info(f"Found {len(pdf_files)} PDF policies in {knowledge_dir}")

    db = SessionLocal()
    try:
        for pdf_name in sorted(pdf_files):
            pdf_path = os.path.join(knowledge_dir, pdf_name)
            ingest_pdf_file(pdf_path, db_session=db, force=force)

        # Index manual articles
        index_manual_articles(db_session=db)

        # Clean up deleted files from manifest
        os.makedirs(POLICIES_DIR, exist_ok=True)
        manifest = load_manifest()
        stored_files = set(os.listdir(POLICIES_DIR))
        to_delete = []
        for fname in manifest:
            if fname not in stored_files:
                to_delete.append(fname)

        for fname in to_delete:
            logger.info(f"Cleaning up deleted PDF from Chroma: {fname}")
            chroma_mgr.delete_by_file_name(fname)
            art = db.query(KnowledgeArticle).filter(KnowledgeArticle.pdf_file_name == fname).first()
            if art:
                db.delete(art)
                db.commit()
            del manifest[fname]
        if to_delete:
            save_manifest(manifest)

    finally:
        db.close()
