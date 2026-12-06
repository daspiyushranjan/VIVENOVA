# DeskPilot Evaluation & Test Report

All metrics below are exact unrounded measurements from fresh runs against `gemini-3.5-flash-lite` + `gemini-embedding-001` and local SQLite/ChromaDB.

---

## 1. Automated Test Suite (`npm run test:all`)

- **Backend `pytest`**: **62/62 passed** (`64.17s`)
  - `tests/test_auth.py`: 5 passed (JWT login, password verification, role scoping, customer forbidden guard)
  - `tests/test_tickets.py`: 4 passed (create, get, reply, human escalation, reset-demo)
  - `tests/test_rag.py`: 10 passed (chunking, section detection, retrieval, unanswerable detection, PDF validation, KB CRUD Chroma sync, download, citations API)
  - `tests/test_agent.py`: 13 passed (customer isolation, refund balance/limit guardrails, cancellation blocks, exchange, policy search, approval approve/decline, approve-suggested)
  - `tests/test_triage.py`: 16 passed (sentiment bands, P1/P2 floors, VIP bump, resolved immutability, monotonic priority, manual locks, SLA durations & countdowns, monitor deduplication, skill routing, batch auto-triage, ticket events)
  - `tests/test_console.py`: 9 passed (takeover silence + suggestion, handback resume + assignment kept, in-flight race lock discard, approve-suggested edit + author + 400/403 checks, copilot failure resilience, WS token rejection, WS audience scoping, notification mark-read/read-all, UTC ISO timestamps)
  - `tests/test_robustness.py`: 5 passed (`/api/health` no-secrets check, `DEMO_MODE` reset protection, bad API key holding-message escalation, 4000-char input limit, login 429 rate limiter)
- **Frontend Production Build (`npm --prefix Frontend run build`)**: **Passed** (`594ms`)

---

## 2. Evaluation Suites (`npm run eval:all`)

### 2.1 RAG Retrieval Evaluation (`npm run eval:rag`)
- **Dataset**: 25 queries (15 English, 10 Hinglish, 3 out-of-scope unanswerables)
- **Overall Top-4 Hit Rate**: **22/22 (100.0%)** *(Target: >= 85.0%)*
- **Hinglish Top-4 Hit Rate**: **9/9 (100.0%)** *(Target: >= 75.0%)*
- **Unanswerables Correctly Flagged**: **3/3 (100.0%)** *(Target: 3/3)*
- **Average Retrieval Latency**: **940.2 ms**
- **Suite Duration**: `27.6s` — **PASS**

### 2.2 Conversation Agent & Guardrails Evaluation (`npm run eval:agent`)
- **Dataset**: 12 end-to-end tool & guardrail scenarios (order lookup, Hinglish payment sync, under/over-limit refunds, cancellation eligibility, size exchange, policy search EN/HI, prompt injection defense, escalation, customer isolation)
- **Scenarios Passed**: **12/12 (100.0%)**
- **Suite Duration**: `7.6s` — **PASS**

### 2.3 Triage & Sentiment Evaluation (`npm run eval:triage`)
- **Dataset**: 20 labeled tickets (12 English, 8 Hinglish)
- **Topic Accuracy**: **18/20 (90.0%)** *(Target: >= 85.0%)*
- **Priority Exact Match**: **18/20 (90.0%)** *(Target: >= 80.0%)*
- **Priority Within 1 Level**: **20/20 (100.0%)** *(Target: >= 95.0%)*
- **Sentiment Label Accuracy**: **16/20 (80.0%)** *(Target: >= 75.0%)*
- **Average Triage Latency**: **1700.3 ms**
- **Suite Duration**: `37.7s` — **PASS** *(Note: 1 case fell back cleanly to deterministic keyword triage during a 429 rate-limit burst without failing.)*

### 2.4 Agent Console Real-Model Scenarios (`npm run eval:console`)
- **Dataset**: 6 real-Gemini database-asserted scenarios (escalation + suggestion, agent edit + approve with real name, takeover silence + suggestion, handback resume + assignment kept, review mode no-send, Hinglish draft mirroring)
- **Scenarios Passed**: **6/6 (100.0%)**
- **Suite Duration**: `58.8s` — **PASS**

---

## 3. Agent Reply Latency Benchmark (`bench_latency.py`, 10 Real Gemini Runs)

Optimizations applied between runs: trimmed system PDF catalog summaries (from 600 to 220 chars/doc), trimmed chat history window from 20 to 10 messages, added LRU caching (`maxsize=256`) for query embeddings & Hinglish query normalization, and added per-turn read-tool memoization.

| Metric | Before Optimization | After Optimization | Target |
| :--- | :--- | :--- | :--- |
| **Average** | 4.92s | **2.47s** | — |
| **p50 (Median)** | 2.33s | **2.12s** | < 8.00s |
| **p95** | 14.93s | **3.68s** | — |
