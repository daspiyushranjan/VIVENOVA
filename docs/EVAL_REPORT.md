# DeskPilot Evaluation & Test Report

All metrics below are exact measurements from fresh runs against `gemini-3.5-flash-lite` + `gemini-embedding-001` and local SQLite/ChromaDB (Loop 7 final verification).

---

## 1. Automated Test Suite (`npm run test:all`)

- **Backend `pytest`**: **88/88 passed** (`60.10s`)
  - `tests/test_auth.py`: 5 passed
  - `tests/test_tickets.py`: 4 passed
  - `tests/test_rag.py`: 10 passed
  - `tests/test_agent.py`: 13 passed
  - `tests/test_triage.py`: 16 passed
  - `tests/test_console.py`: 9 passed
  - `tests/test_robustness.py`: 5 passed
  - `tests/test_loop7.py`: **26 passed** (table-driven `policy_rules.py` eligibility matrix across all 5 reason codes + missing/invalid codes; paid+shipped refund block; citation validator stripping fabricated citations & normalizing pages; guarded `close_ticket` + `resolved_by` attribution; CSAT role/ownership/bounds/once-per-ticket checks; Analytics parity against independent DB queries & Inbox stat; semantic KB gap grouping, role guard, & auto-resolve; manual & PDF KB versioning + ChromaDB rollback re-indexing)
- **Frontend Production Build (`npm --prefix Frontend run build`)**: **Passed** (`191ms`)

---

## 2. Evaluation Suites (`npm run eval:all`)

### 2.1 RAG Retrieval Evaluation (`npm run eval:rag`)
- **Dataset**: 25 queries (15 English, 10 Hinglish, 3 out-of-scope unanswerables)
- **Overall Top-4 Hit Rate**: **22/22 (100.0%)** *(Target: >= 85.0%)*
- **Hinglish Top-4 Hit Rate**: **9/9 (100.0%)** *(Target: >= 75.0%)*
- **Unanswerables Correctly Flagged**: **3/3 (100.0%)** *(Target: 3/3)*
- **Average Retrieval Latency**: **917.2 ms**
- **Suite Duration**: `25.4s` — **PASS**

### 2.2 Conversation Agent & Guardrails Evaluation (`npm run eval:agent`)
- **Dataset**: 15 end-to-end tool & guardrail scenarios (`CONV-01` through `CONV-15`, including Loop 7 paid+shipped refund refusal with policy citation, pre-ship cancellation allowance, and duplicate charge allowance)
- **Scenarios Passed**: **15/15 (100.0%)**
- **Suite Duration**: `5.9s` — **PASS**

### 2.3 Triage & Sentiment Evaluation (`npm run eval:triage`)
- **Dataset**: 20 labeled tickets (12 English, 8 Hinglish)
- **Topic Accuracy**: **19/20 (95.0%)** *(Target: >= 85.0%)*
- **Priority Exact Match**: **18/20 (90.0%)** *(Target: >= 80.0%)*
- **Priority Within 1 Level**: **20/20 (100.0%)** *(Target: >= 95.0%)*
- **Sentiment Label Accuracy**: **17/20 (85.0%)** *(Target: >= 75.0%)*
- **Average Triage Latency**: **867.5 ms**
- **Suite Duration**: `19.4s` — **PASS**

### 2.4 Agent Console Real-Model Scenarios (`npm run eval:console`)
- **Dataset**: 6 real-Gemini database-asserted scenarios
- **Scenarios Passed**: **6/6 (100.0%)**
- **Suite Duration**: `60.4s` — **PASS**

---

## 3. Agent Reply Latency Benchmark (`bench_latency.py`, 10 Real Gemini Runs)

| Metric | Loop 6 Baseline | Loop 7 Final | Target |
| :--- | :--- | :--- | :--- |
| **Average** | 2.47s | **4.27s** | — |
| **p50 (Median)** | 2.12s | **2.38s** | < 8.00s |
| **p95** | 3.68s | **11.88s** | — |

*Note: Loop 7 p95 (`11.88s`) reflects a single Gemini Free Tier 15-RPM 429 retry backoff on Run 04 (`14.80s`), while median latency stays fast at `2.38s`.*
