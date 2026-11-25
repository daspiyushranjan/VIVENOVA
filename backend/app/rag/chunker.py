import re
from typing import List, Dict, Any

def extract_sentences(text: str) -> List[str]:
    """Split text into sentences cleanly, preserving meaning without mid-sentence cuts."""
    text = re.sub(r'\r\n|\r', '\n', text)
    # Split on newlines or sentence endings followed by space/newline
    raw_parts = re.split(r'(?<=[.!?])\s+|\n{2,}', text)
    sentences = []
    for p in raw_parts:
        p_clean = p.strip()
        if p_clean:
            sentences.append(p_clean)
    return sentences

def chunk_page_text(
    page_text: str,
    page_number: int,
    default_section: str = "General",
    min_chunk_size: int = 400,
    max_chunk_size: int = 900,
    overlap_size: int = 120
) -> List[Dict[str, Any]]:
    """
    Chunks a single page's text respecting headings, numbered sections, and sentence boundaries.
    Target chunk size: 500-900 chars with small sentence overlap.
    """
    lines = [l.strip() for l in page_text.split('\n') if l.strip()]
    chunks: List[Dict[str, Any]] = []
    
    current_section = default_section
    current_sentences: List[str] = []
    current_length = 0

    section_pattern = re.compile(r'^(\d+\.\s+[A-Za-z0-9\s,&/()-]+|[A-Z][A-Z\s]{4,30})$')

    for line in lines:
        if not re.match(r'^(page\s+\d+|threadora\s*\|)', line, re.IGNORECASE):
            if section_pattern.match(line):
                if current_length >= min_chunk_size:
                    chunk_text = " ".join(current_sentences).strip()
                    chunks.append({
                        "text": chunk_text,
                        "page_number": page_number,
                        "section": current_section
                    })
                    overlap = []
                    overlap_len = 0
                    for s in reversed(current_sentences):
                        if overlap_len + len(s) < overlap_size:
                            overlap.insert(0, s)
                            overlap_len += len(s)
                        else:
                            break
                    current_sentences = overlap
                    current_length = sum(len(s) + 1 for s in current_sentences)

                current_section = line
                continue

        sentences = extract_sentences(line)
        for sent in sentences:
            sent_len = len(sent)
            if current_length + sent_len > max_chunk_size and current_length >= min_chunk_size:
                chunk_text = " ".join(current_sentences).strip()
                chunks.append({
                    "text": chunk_text,
                    "page_number": page_number,
                    "section": current_section
                })
                overlap = []
                overlap_len = 0
                for s in reversed(current_sentences):
                    if overlap_len + len(s) < overlap_size:
                        overlap.insert(0, s)
                        overlap_len += len(s)
                    else:
                        break
                current_sentences = overlap + [sent]
                current_length = sum(len(s) + 1 for s in current_sentences)
            else:
                current_sentences.append(sent)
                current_length += sent_len + 1

    if current_sentences:
        chunk_text = " ".join(current_sentences).strip()
        if chunk_text:
            # If chunk is very small (<300 chars) and previous chunk exists and can accommodate it, merge
            if len(chunk_text) < 300 and chunks and len(chunks[-1]["text"]) + len(chunk_text) <= 1100:
                chunks[-1]["text"] = chunks[-1]["text"] + " " + chunk_text
            else:
                chunks.append({
                    "text": chunk_text,
                    "page_number": page_number,
                    "section": current_section
                })

    return chunks
