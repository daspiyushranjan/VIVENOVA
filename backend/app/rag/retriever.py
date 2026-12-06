import re
import logging
from functools import lru_cache
from typing import List, Dict, Any, Optional, Tuple
from pydantic import BaseModel

from app.rag.chroma import chroma_mgr
from app.services.llm.factory import get_llm_provider
from app.utils.pii_redactor import redact

logger = logging.getLogger(__name__)

# Minimum similarity score (1.0 - cosine_distance) to consider answerable
CONFIDENCE_THRESHOLD = 0.63

# Unequivocally Hindi/Hinglish terms (never ordinary English words like 'the' or 'par')
HINGLISH_KEYWORDS = re.compile(
    r'[\u0900-\u097F]|\b(kab|kya|kyun|kyu|kaise|kitna|kitne|kitni|mera|meri|mere|hoga|hogi|hoge|hain|nahi|nhi|bhejo|bheja|milta|milti|milte|milega|milegi|karo|kare|karna|chahiye|paise|rupaye|wapas|badalna|kharab|shikayat|aadha|poora|aaya|aayega|kat|gaya|lekin|dhone|samay|baat|kaun|kaunsi|kisko|mujhe|aapka|aapko|humko)\b',
    re.IGNORECASE
)

# Common out-of-scope concepts that retail clothing store policies do not answer
OUT_OF_SCOPE_TERMS = {
    'flight', 'flights', 'airline', 'hotel', 'hotels', 'reservation', 'reservations',
    'bitcoin', 'crypto', 'cryptocurrency', 'ethereum', 'recipe', 'chicken', 'naan',
    'cook', 'cooking', 'weather', 'stocks', 'forex'
}

DOMAIN_ROOTS = [
    'ship', 'deliver', 'courier', 'cancel', 'refund', 'return', 'exchange', 'warrant',
    'support', 'hour', 'time', 'privac', 'data', 'card', 'payment', 'charg', 'debit',
    'upi', 'apparel', 'cloth', 'footwear', 'shoe', 'size', 'cotton', 'fabric', 'wash',
    'care', 'order', 'dispatch', 'operat', 'damag', 'working', 'help', 'contact', 'rule',
    'polic'
]

class Citation(BaseModel):
    article_id: str
    title: str
    file_name: str
    page_number: int
    section: str
    snippet: str
    score: float

def detect_language(text: str) -> str:
    """Detect whether text is primarily English or Hindi/Hinglish."""
    if HINGLISH_KEYWORDS.search(text):
        return "hinglish"
    return "english"

@lru_cache(maxsize=256)
def _normalize_query_cached(provider_id: int, query: str) -> str:
    llm = get_llm_provider()
    if id(llm) != provider_id:
        return query
    prompt = (
        f"You are a customer support search query optimizer.\n"
        f"Customer query: \"{query}\"\n"
        f"If this query is in Hindi, Hinglish, or mixed language, rewrite it into a clear, concise English search phrase "
        f"for retail fashion store policies (e.g., shipping, returns, warranty, cancellation, refunds).\n"
        f"If it is already in clear English, return it as-is.\n"
        f"Output ONLY the rewritten English query with no quotes, explanations, or punctuation."
    )
    rewritten = llm.generate_chat([{"role": "user", "content": prompt}])
    cleaned = rewritten.strip().strip('"').strip("'")
    return cleaned if cleaned else query


def normalize_query_llm(query: str) -> str:
    """
    Translates/normalizes a Hindi or Hinglish query to an English search query
    suitable for policy retrieval, using an in-memory LRU cache (with PII redacted).
    """
    safe_q = redact(query.strip())
    try:
        llm = get_llm_provider()
        return _normalize_query_cached(id(llm), safe_q)
    except Exception as e:
        logger.warning(f"Query normalization failed: {e}")
        return safe_q


@lru_cache(maxsize=256)
def _embed_single_cached(provider_id: int, text: str) -> Tuple[float, ...]:
    llm = get_llm_provider()
    vec = llm.embed_text(text)
    return tuple(vec)

def is_answerable(query: str, normalized_query: str, top_score: float, citations: List[Citation]) -> bool:
    """Determine whether the query can be confidently answered from the policy store."""
    if not citations or top_score < CONFIDENCE_THRESHOLD:
        return False

    q_lower = query.lower()
    norm_lower = (normalized_query or "").lower()

    # 1. Out of scope terms check
    for term in OUT_OF_SCOPE_TERMS:
        if re.search(rf'\b{term}\b', q_lower) or re.search(rf'\b{term}\b', norm_lower):
            # If the term is explicitly out of scope and not present in the retrieved chunk, reject
            chunk_text = " ".join(c.snippet.lower() for c in citations)
            if term not in chunk_text:
                return False

    # 2. Domain relevance check
    has_domain = any(r in q_lower or r in norm_lower for r in DOMAIN_ROOTS)
    if has_domain:
        return True

    # 3. Direct high-confidence match against newly authored KB articles / PDFs
    if top_score >= 0.72 and citations:
        stopwords = {
            "what", "when", "where", "which", "does", "have", "your", "this", "that",
            "with", "from", "about", "threadora", "policy", "store", "order", "orders",
            "kya", "hai", "hain", "ke", "ka", "ki", "ko", "me", "mein", "par", "se",
        }
        tokens = [
            w for w in re.findall(r"[a-zA-Z0-9]{4,}", f"{q_lower} {norm_lower}")
            if w not in stopwords
        ]
        top_text = f"{citations[0].title} {citations[0].snippet}".lower()
        if any(tok in top_text for tok in tokens):
            return True

    return False

def retrieve_detailed(query: str, k: int = 4) -> Dict[str, Any]:
    """
    Core retrieval logic:
    1. Detect language.
    2. If Hinglish/Hindi, normalize to English search equivalent.
    3. Embed original query (and normalized query if different).
    4. Search ChromaDB and merge/deduplicate results by highest similarity score.
    5. Evaluate answerability based on top confidence score and domain grounding.
    """
    lang = detect_language(query)
    normalized = query
    queries_to_embed = [query]

    if lang == "hinglish":
        normalized = normalize_query_llm(query)
        if normalized.lower() != query.lower():
            queries_to_embed.append(normalized)

    llm = get_llm_provider()
    try:
        pid = id(llm)
        if len(queries_to_embed) == 1:
            query_embeddings = [list(_embed_single_cached(pid, queries_to_embed[0].strip()))]
        else:
            query_embeddings = [list(_embed_single_cached(pid, q.strip())) for q in queries_to_embed]
    except Exception as e:
        logger.error(f"Embedding failed for query: {e}")
        return {
            "query": query,
            "normalized_query": normalized,
            "detected_language": lang,
            "citations": [],
            "top_score": 0.0,
            "answerable": False
        }

    merged_chunks: Dict[str, Dict[str, Any]] = {}

    for q_emb in query_embeddings:
        raw_res = chroma_mgr.query(q_emb, n_results=k * 2)
        ids = raw_res.get("ids", [[]])[0]
        docs = raw_res.get("documents", [[]])[0]
        metas = raw_res.get("metadatas", [[]])[0]
        distances = raw_res.get("distances", [[]])[0]

        for cid, doc, meta, dist in zip(ids, docs, metas, distances):
            score = round(max(0.0, 1.0 - float(dist)), 4)
            if cid not in merged_chunks or score > merged_chunks[cid]["score"]:
                merged_chunks[cid] = {
                    "id": cid,
                    "document": doc,
                    "metadata": meta,
                    "score": score
                }

    sorted_chunks = sorted(merged_chunks.values(), key=lambda x: x["score"], reverse=True)
    top_chunks = sorted_chunks[:k]

    citations: List[Citation] = []
    for item in top_chunks:
        meta = item["metadata"]
        citations.append(Citation(
            article_id=meta.get("article_id", ""),
            title=meta.get("title", ""),
            file_name=meta.get("file_name", ""),
            page_number=int(meta.get("page_number", 1)),
            section=meta.get("section", ""),
            snippet=item["document"],
            score=item["score"]
        ))

    top_score = citations[0].score if citations else 0.0
    answerable = is_answerable(query, normalized, top_score, citations)

    return {
        "query": query,
        "normalized_query": normalized,
        "detected_language": lang,
        "citations": citations,
        "top_score": top_score,
        "answerable": answerable
    }

def retrieve(query: str, k: int = 4) -> List[Citation]:
    """Standard retriever interface returning list[Citation]."""
    res = retrieve_detailed(query, k=k)
    return res["citations"]

def format_context(citations: List[Citation]) -> str:
    """
    Formats the retrieved chunks into a prompt-ready context block.
    Each chunk labelled with [Source: <file_name>, Page <p>, Section: <s>].
    """
    if not citations:
        return "No relevant policy context found."

    blocks = []
    for idx, c in enumerate(citations, 1):
        source_label = c.file_name if c.file_name and c.file_name != "manual" else c.title
        blocks.append(
            f"[Source {idx}: {source_label}, Page {c.page_number}, Section: {c.section}]\n"
            f"{c.snippet}"
        )
    return "\n\n".join(blocks)
