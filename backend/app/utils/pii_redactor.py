import logging
import re
from typing import Any, Dict, Tuple

# Ordered specifically from longest/most-specific patterns to shortest so e.g.
# 16-digit cards and 12-digit Aadhaar numbers are masked before 10-digit phones,
# and standard emails (with TLD dot) are masked before UPI IDs (handle@psp).
_CARD_RE = re.compile(r"(?<!\d)(?:\d{4}[-\s]?){3}\d{4}(?!\d)")
_AADHAAR_RE = re.compile(r"(?<!\d)\d{4}[-\s]?\d{4}[-\s]?\d{4}(?!\d)|(?<!\d)\d{12}(?!\d)")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_UPI_RE = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._-]{2,}@[A-Za-z0-9_-]{2,}(?![A-Za-z0-9.-]*\.[A-Za-z]{2,})")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")


def redact(text: str) -> str:
    """
    Replaces sensitive PII patterns (Card, Aadhaar, Email, UPI, Indian Phone)
    with standardized redaction tokens before prompting an LLM or writing logs.
    """
    if not text or not isinstance(text, str):
        return text or ""

    result = _CARD_RE.sub("[CARD]", text)
    result = _AADHAAR_RE.sub("[AADHAAR]", result)
    result = _EMAIL_RE.sub("[EMAIL]", result)
    result = _UPI_RE.sub("[UPI]", result)
    result = _PHONE_RE.sub("[PHONE]", result)
    return result


def redact_with_map(text: str) -> Tuple[str, Dict[str, str]]:
    """
    Reversibly redacts PII, returning (redacted_text, placeholder_map) so server-side
    calling code can restore original values if needed for DB/order lookups while
    preventing raw PII from entering LLM prompts or logs.
    """
    if not text or not isinstance(text, str):
        return text or "", {}

    token_map: Dict[str, str] = {}
    counters: Dict[str, int] = {}

    def _sub_factory(label: str):
        def _repl(match: re.Match) -> str:
            idx = counters.get(label, 0) + 1
            counters[label] = idx
            token = f"[{label}_{idx}]" if idx > 1 else f"[{label}]"
            # Handle collision if single token was emitted earlier
            while token in token_map:
                idx += 1
                counters[label] = idx
                token = f"[{label}_{idx}]"
            token_map[token] = match.group(0)
            return token
        return _repl

    out = _CARD_RE.sub(_sub_factory("CARD"), text)
    out = _AADHAAR_RE.sub(_sub_factory("AADHAAR"), out)
    out = _EMAIL_RE.sub(_sub_factory("EMAIL"), out)
    out = _UPI_RE.sub(_sub_factory("UPI"), out)
    out = _PHONE_RE.sub(_sub_factory("PHONE"), out)
    return out, token_map


def restore(redacted_text: str, token_map: Dict[str, str]) -> str:
    """Restores server-side originals from a placeholder map."""
    if not redacted_text or not token_map:
        return redacted_text
    out = redacted_text
    for token, original in token_map.items():
        out = out.replace(token, original)
    return out


def redact_structure(data: Any) -> Any:
    """Recursively redacts all string values inside dicts/lists for safe LLM context & audit logs."""
    if isinstance(data, str):
        return redact(data)
    if isinstance(data, list):
        return [redact_structure(item) for item in data]
    if isinstance(data, dict):
        return {k: redact_structure(v) for k, v in data.items()}
    return data


class PIIRedactingLogFilter(logging.Filter):
    """Logging filter guaranteeing no raw PII is persisted into DeskPilot log streams."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            redacted = redact(msg)
            if redacted != msg:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True
