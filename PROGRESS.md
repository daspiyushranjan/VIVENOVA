# DeskPilot Project Progress Tracker

## Hackathon Sprint Checklist

- [x] **Loop 0: Reconnaissance & Contract Alignment**
  - [x] Full scan of `Frontend/` folder structure, dependencies, and state management
  - [x] Generated `docs/FRONTEND_MAP.md` (screens, components, mock data inventory)
  - [x] Created `docs/API_CONTRACT.md` (REST endpoints, WebSocket events, MVP marks)
  - [x] Created `docs/DATA_MODELS.md` (Relational schema, SQLite models, enums)
  - [x] Created `docs/ARCHITECTURE.md` (Technology decisions, folder layout, build order)
  - [x] Established `AGENTS.md` (Core engineering rules)
  - [x] Self-check validation across all specifications

- [x] **Loop 1: Foundation**
  - [x] Housekeeping: Moved Express server files (`server.ts`, `server/`, `data/`) to `reference/express-original/`
  - [x] Frontend migration: Plain Vite dev server on port 3000 with dev proxy (`/api` -> 8000, `/ws` -> 8000)
  - [x] Documentation alignment: Fixed duplicate blocks, added `products` table, dynamic `sla_due_label`, `GEMINI_MODEL`
  - [x] Backend initialization: FastAPI with SQLite at `backend/data/deskpilot.db` and SQLAlchemy 2.0 ORM
  - [x] Virtualenv & requirements: Python 3.14 compatible dependencies with `bcrypt` password hashing
  - [x] JWT Authentication: Roles `admin`, `agent`, and `customer` with token claims matching frontend `AuthUser`
  - [x] Seed script (`npm run seed`): Populates all demo accounts (Priya S. admin, Rohan Mehta, Ava Kapoor, Meera Patel, Vikram Singh, Kabir Joshi), products, orders, tickets, messages, KB articles, company policies, and notifications
  - [x] State synchronization: Unified `build_state(user, db)` with role-based scoping
  - [x] Core REST endpoints implemented:
    - Auth: `POST /api/auth/login`, `POST /api/auth/register`, `GET /api/auth/me`
    - State: `GET /api/state`, `POST /api/reset-demo`
    - Tickets: `GET /api/tickets`, `POST /api/tickets`, `GET /api/tickets/{id}`, `POST /api/tickets/{id}/reply`, `PATCH /api/tickets/{id}`, `POST /api/tickets/{id}/request-human`
    - Orders: `POST /api/orders`
    - Policies & KB: `POST /api/kb`, `PUT /api/kb/{id}`, `DELETE /api/kb/{id}`, `POST /api/company-policies`, `PUT /api/company-policies/{id}`, `DELETE /api/company-policies/{id}`
    - Notifications: `POST /api/notifications/{id}/read`, `POST /api/notifications/read-all`
  - [x] Stubbed AI endpoints (returning current ticket/state with `agentWarning = "AI not connected yet"`):
    - `POST /api/tickets/{id}/run-ai`
    - `POST /api/tickets/{id}/approve-suggested` (dispatches provided text as admin message)
    - `POST /api/tickets/{id}/analyze-sentiment`
    - `POST /api/tickets/auto-triage`
    - `POST /api/tickets/{id}/approval`
    - `POST /api/kb/upload-pdf`
    - `GET /api/kb/{id}/pdf`
  - [x] Realtime WebSockets: `/ws?token=...` with ConnectionManager broadcasting `message.created`, `ticket.updated`, and `notification.urgent` to live frontend clients
  - [x] LLM Abstraction: `LLMProvider` base class, `GeminiProvider`, factory, and `check_llm.py` verified with working `gemini-3.5-flash-lite` model
  - [x] One-command run: Root `package.json` with `npm run dev` (`start-dev.js`), `npm run seed`, `npm run test:backend`
  - [x] Automated tests: 9/9 pytest tests passing green in `backend/tests/`

- [x] **Loop 2: Knowledge Base & RAG**
  - [x] Vector Database: Persistent ChromaDB collection `policies` at `backend/chroma_db/` with cosine metric and model tracking
  - [x] Embedding Model: Configured `GEMINI_EMBED_MODEL=gemini-embedding-001` (3072 dimensions, batching support, rate-limit backoff)
  - [x] PDF Ingestion Pipeline: `python -m app.scripts.ingest_knowledge` / `npm run ingest`
    - Per-page text extraction with PyMuPDF and fallback to Gemini multimodal vision for scanned pages
    - Structure-aware chunker (`backend/app/rag/chunker.py`): 500–900 chars, sentence-boundary aligned, section heading & page metadata
    - Gemini-powered metadata extraction: title, `KnowledgeCategory` classification, concise 1–2 sentence summary
    - Idempotency: SHA-256 manifest tracking at `backend/data/policies/manifest.json`; skips unchanged files, re-indexes changed, cleans deleted
    - Ingested 7 policy PDFs (`KB-PDF-01` through `KB-PDF-07`) + synchronized 4 manual articles (`KB-01` through `KB-04`)
  - [x] Semantic Retriever (`backend/app/rag/retriever.py`):
    - Multilingual intelligence: detects Hindi/Hinglish and rewrites query into English semantic search phrase
    - Multi-query embedding & deduplicated chunk merging by similarity score (`1.0 - distance`)
    - Out-of-scope & unanswerable detection with domain grounding checks
    - `format_context(citations)` generating prompt-ready citations `[Source N: <file>, Page <p>, Section: <s>]`
  - [x] CLI Interactive Ask Tool: `python -m app.scripts.ask "<question>"` answering strictly from policy context with bracketed citations and language preservation
  - [x] REST API Endpoints:
    - `POST /api/kb/upload-pdf`: accepts multipart form-data or JSON with `pdfBase64`, validates `%PDF-` magic bytes & <= 15MB, runs ingestion
    - `GET /api/kb/{id}/pdf`: streams stored PDF directly from disk via FastAPI `FileResponse`
    - `GET /api/kb/citations?query=...&k=4`: returns citations with scores, confidence, answerable flag, detected language
    - `POST /api/kb`, `PUT /api/kb/{id}`, `DELETE /api/kb/{id}`: immediately syncs manual article chunks in ChromaDB
    - `POST /api/kb/reindex`: admin-only trigger for full re-ingestion
  - [x] Frontend Wiring: Admin Policies tab displays PDF file names and sizes, view/download PDF via `/api/kb/{id}/pdf`, loading spinner during Gemini upload
  - [x] RAG Self-Evaluation Suite (`backend/tests/rag_eval.json` & `python -m app.scripts.eval_rag`):
    - 25 test cases (15 English, 10 Hinglish, 3 unanswerables)
    - Results: Overall top-4 hit rate: 22/22 (100.0%) [Target: >= 85%]
    - Hinglish top-4 hit rate: 9/9 (100.0%) [Target: >= 75%]
    - Unanswerable correctly flagged: 3/3 (100.0%) [Target: 3/3]
    - Average latency: ~1967 ms
  - [x] Automated Tests: 19/19 pytest tests passing green in `backend/tests/` (including 10 new RAG tests)

- [ ] **Loop 3: Conversation Brain**
  - [ ] Multi-turn conversational support agent with Gemini tool-calling
  - [ ] Hinglish language understanding & response generation
  - [ ] Order detail extraction and clarification workflows
  - [ ] Streaming chat responses over WebSocket

- [ ] **Loop 4: Autonomous Ticketing & Triage**
  - [ ] Automated ticket classification (category, P1/P2/P3 priority, sentiment score 0–100)
  - [ ] Dynamic SLA target calculation and timer alerts
  - [ ] Smart ticket routing to agent queues
  - [ ] Wire "Auto-triage with Gemini" button in agent console

- [ ] **Loop 5: Agent Console & Realtime Copilot**
  - [ ] AI Suggested Reply drafting with confidence scoring
  - [ ] 1-click "Approve & send" and reply editing
  - [ ] Live human takeover and handback controls
  - [ ] Realtime message streaming without page refresh

- [ ] **Loop 6: Polish & Demo Verification**
  - [ ] End-to-end user journey verification (storefront customer -> AI triage -> agent takeover)
  - [ ] Seed data reset endpoint testing
  - [ ] Clean empty states and edge-case error handling
  - [ ] Final demo recording & submission rehearsal
