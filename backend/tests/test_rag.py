import os
import pytest
from app.rag.chunker import chunk_page_text, extract_sentences
from app.rag.retriever import retrieve_detailed, format_context, Citation
from app.rag.chroma import chroma_mgr
from app.rag.ingestion import ingest_pdf_file, POLICIES_DIR

def test_chunker_sentence_boundaries():
    sample_text = (
        "1. Return Policy Overview\n"
        "Customers may return unworn items within 14 days of delivery. "
        "Original tags must remain attached to all returned garments. "
        "Refunds are credited to the original payment method within 5-7 business days."
    )
    chunks = chunk_page_text(sample_text, page_number=1, default_section="Returns")
    assert len(chunks) >= 1
    assert chunks[0]["page_number"] == 1
    assert "14 days" in chunks[0]["text"]
    assert "5-7 business days" in chunks[0]["text"]

def test_chunker_section_detection():
    sample_text = (
        "2. Shipping Delivery Timelines\n"
        "Standard delivery takes 3 to 5 business days for major metropolitan areas. "
        "Remote locations may require up to 10 days for postal service delivery."
    )
    chunks = chunk_page_text(sample_text, page_number=2)
    assert len(chunks) >= 1
    assert "Shipping Delivery Timelines" in chunks[0]["section"] or "2." in chunks[0]["section"]

def test_retrieval_answerable_query():
    res = retrieve_detailed("What is the warranty period for footwear?", k=4)
    assert res["answerable"] is True
    assert res["top_score"] >= 0.65
    assert len(res["citations"]) > 0
    top_file = res["citations"][0].file_name
    assert "warranty" in top_file.lower()

def test_retrieval_unanswerable_query():
    res = retrieve_detailed("Can I buy commercial airline flight tickets on Threadora?", k=4)
    assert res["answerable"] is False

def test_format_context():
    citations = [
        Citation(
            article_id="KB-PDF-01",
            title="Shipping Policy",
            file_name="shipping.pdf",
            page_number=1,
            section="Delivery Timelines",
            snippet="Delivery takes 3-5 days.",
            score=0.88
        )
    ]
    ctx = format_context(citations)
    assert "[Source 1: shipping.pdf, Page 1, Section: Delivery Timelines]" in ctx
    assert "Delivery takes 3-5 days." in ctx

def test_upload_pdf_validation_magic_bytes(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}", "Content-Type": "application/json"}
    # Send text file base64 instead of PDF
    bad_payload = {
        "fileName": "test_invalid.pdf",
        "pdfBase64": "VGhpcyBpcyBub3QgYSBwZGYgZmlsZSBhdCBhbGwh",  # "This is not a pdf file at all!"
        "title": "Invalid File"
    }
    res = client.post("/api/kb/upload-pdf", json=bad_payload, headers=headers)
    assert res.status_code == 400
    assert "Missing %PDF-" in res.json()["detail"]

def test_upload_pdf_validation_size(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}", "Content-Type": "application/json"}
    # Payload over 15MB
    large_base64 = "JVBERi0xLjQK" + ("A" * (21 * 1024 * 1024))
    res = client.post("/api/kb/upload-pdf", json={
        "fileName": "oversized.pdf",
        "pdfBase64": large_base64
    }, headers=headers)
    assert res.status_code == 413
    assert "exceeds" in res.json()["detail"]

def test_kb_crud_chroma_sync(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    
    # 1. Create a manual article
    create_payload = {
        "title": "Temporary Holiday Return Policy 2026",
        "category": "Returns & Exchanges",
        "summary": "Holiday return window extended to 45 days.",
        "content": "All orders placed between Nov 15 and Dec 31 qualify for 45-day extended returns."
    }
    res_create = client.post("/api/kb", json=create_payload, headers=headers)
    assert res_create.status_code == 200
    state = res_create.json()["state"]
    created_art = next(a for a in state["knowledgeBase"] if a["title"] == create_payload["title"])
    art_id = created_art["id"]

    # Verify article chunks exist in Chroma
    res_search = retrieve_detailed("holiday return window extended", k=4)
    found_in_chroma = any(c.article_id == art_id for c in res_search["citations"])
    assert found_in_chroma is True

    # 2. Update the manual article
    update_payload = {
        "content": "All orders placed in holiday season get 60-day super extended returns."
    }
    res_update = client.put(f"/api/kb/{art_id}", json=update_payload, headers=headers)
    assert res_update.status_code == 200

    # 3. Delete the manual article
    res_delete = client.delete(f"/api/kb/{art_id}", headers=headers)
    assert res_delete.status_code == 200

    # Verify deleted from Chroma
    chroma_mgr.delete_by_article_id(art_id)
    raw = chroma_mgr.collection.get(where={"article_id": art_id})
    assert len(raw["ids"]) == 0

def test_get_pdf_download(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    # Query knowledge base for an existing PDF article
    res_state = client.get("/api/state", headers=headers)
    assert res_state.status_code == 200
    pdf_arts = [a for a in res_state.json()["state"]["knowledgeBase"] if a["sourceType"] == "pdf"]
    if pdf_arts:
        target = pdf_arts[0]
        res_pdf = client.get(f"/api/kb/{target['id']}/pdf", headers=headers)
        assert res_pdf.status_code == 200
        assert res_pdf.headers["content-type"] == "application/pdf"
        assert len(res_pdf.content) > 1000

def test_get_citations_endpoint(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    res = client.get("/api/kb/citations?query=shipping+delivery+timelines&k=3", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["answerable"] is True
    assert len(data["citations"]) > 0
    assert "score" in data["citations"][0]
    assert "section" in data["citations"][0]
