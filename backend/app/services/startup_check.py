import os
import time
import logging
from pathlib import Path
from typing import Dict, Any, Tuple
from sqlalchemy import text

from app.config import settings, BACKEND_DIR
from app.database import SessionLocal
from app.rag.chroma import chroma_mgr
from app.services.llm.factory import get_llm_provider

logger = logging.getLogger("deskpilot.health")

_LLM_PROBE_CACHE: Dict[str, Any] = {
    "checked_at": 0.0,
    "result": None,
}
_PROBE_TTL_SECONDS = 60.0


def _is_placeholder_key(api_key: str) -> bool:
    if not api_key:
        return True
    cleaned = api_key.strip()
    return cleaned in ("", "your_gemini_api_key_here", "REPLACE_ME")


def probe_llm_reachability(force: bool = False) -> Tuple[bool, str]:
    """
    Lightweight cached check verifying Gemini API key and configured model name.
    Never returns or logs secrets.
    """
    now = time.monotonic()
    if not force and _LLM_PROBE_CACHE["result"] is not None and (now - _LLM_PROBE_CACHE["checked_at"]) < _PROBE_TTL_SECONDS:
        return _LLM_PROBE_CACHE["result"]

    if _is_placeholder_key(settings.GEMINI_API_KEY):
        res = (False, "GEMINI_API_KEY is missing or placeholder.")
        _LLM_PROBE_CACHE["checked_at"] = now
        _LLM_PROBE_CACHE["result"] = res
        return res

    try:
        llm = get_llm_provider()
        client = getattr(llm, "client", None)
        if client is None:
            res = (False, "LLM client not initialized.")
        else:
            # Fast metadata call to validate API key & GEMINI_MODEL without generating tokens
            client.models.get(model=settings.GEMINI_MODEL)
            res = (True, "ok")
    except Exception as e:
        err_msg = str(e)
        if "API_KEY_INVALID" in err_msg or "401" in err_msg or "403" in err_msg:
            res = (False, "Invalid GEMINI_API_KEY.")
        elif "404" in err_msg or "not found" in err_msg.lower():
            res = (False, f"Model '{settings.GEMINI_MODEL}' not found.")
        else:
            res = (False, f"LLM probe failed: {type(e).__name__}")

    _LLM_PROBE_CACHE["checked_at"] = now
    _LLM_PROBE_CACHE["result"] = res
    return res


def invalidate_llm_probe_cache() -> None:
    _LLM_PROBE_CACHE["checked_at"] = 0.0
    _LLM_PROBE_CACHE["result"] = None


def get_health_status(probe_llm: bool = True) -> Dict[str, Any]:
    """Builds /api/health diagnostics without exposing any secrets."""
    # 1. Database check
    db_ok = False
    db_error = None
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as e:
        db_error = str(e)
    finally:
        db.close()

    # 2. ChromaDB check
    chroma_ok = False
    chroma_chunks = 0
    chroma_error = None
    try:
        chroma_chunks = chroma_mgr.count()
        chroma_ok = True
    except Exception as e:
        chroma_error = str(e)

    # 3. LLM check
    key_configured = not _is_placeholder_key(settings.GEMINI_API_KEY)
    if probe_llm and key_configured:
        llm_reachable, llm_detail = probe_llm_reachability(force=False)
    elif not key_configured:
        llm_reachable, llm_detail = False, "GEMINI_API_KEY is not configured."
    else:
        llm_reachable, llm_detail = True, "configured (probe skipped)"

    overall = "ok" if (db_ok and chroma_ok and llm_reachable) else "degraded"

    return {
        "status": overall,
        "app": "DeskPilot",
        "version": "1.0.0",
        "demoMode": settings.DEMO_MODE,
        "dryRun": settings.DRY_RUN,
        "models": {
            "chatModel": settings.GEMINI_MODEL,
            "embedModel": settings.GEMINI_EMBED_MODEL,
        },
        "checks": {
            "database": {"ok": db_ok, **({"error": db_error} if db_error else {})},
            "chromadb": {
                "ok": chroma_ok,
                "chunks": chroma_chunks,
                **({"error": chroma_error} if chroma_error else {}),
            },
            "llm": {
                "reachable": llm_reachable,
                "apiKeyConfigured": key_configured,
                "detail": llm_detail,
            },
        },
    }


def run_startup_self_check(probe_network: bool = True) -> None:
    """Prints clear, friendly startup diagnostics for missing keys, wrong models, or missing PDFs."""
    warnings = []

    if _is_placeholder_key(settings.GEMINI_API_KEY):
        warnings.append(
            "GEMINI_API_KEY is missing! Copy backend/.env.example to backend/.env and add your Google AI Studio API key."
        )
    elif probe_network:
        reachable, detail = probe_llm_reachability(force=True)
        if not reachable:
            warnings.append(
                f"Gemini startup check failed ({detail}). Verify GEMINI_API_KEY and GEMINI_MODEL='{settings.GEMINI_MODEL}' in backend/.env."
            )

    root_dir = Path(BACKEND_DIR).parent
    knowledge_dir = root_dir / "Knowledge"
    if not knowledge_dir.exists() or not any(f.lower().endswith(".pdf") for f in os.listdir(knowledge_dir)):
        warnings.append(
            f"No policy PDFs found in '{knowledge_dir}'. Add store policy PDFs and run 'npm run ingest'."
        )

    try:
        chunks = chroma_mgr.count()
        if chunks == 0:
            warnings.append(
                "ChromaDB policy index is empty (0 chunks). Run 'npm run ingest' so RAG answers cite PDF policies."
            )
    except Exception as e:
        warnings.append(f"ChromaDB initialization warning: {e}")

    if warnings:
        print("\n[DeskPilot Startup Self-Check Warnings]")
        for w in warnings:
            print(f"  ! {w}")
        print()
    else:
        print(
            f"[DeskPilot Startup Check] OK — DB ready | ChromaDB ready | "
            f"Model: {settings.GEMINI_MODEL} | Embed: {settings.GEMINI_EMBED_MODEL}"
        )
