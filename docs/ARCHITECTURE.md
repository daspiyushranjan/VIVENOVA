# DeskPilot System Architecture

## 1. Architectural Decisions & Rationale

### 1.1 Backend Framework: Python FastAPI
- **Decision**: Python 3.11+ with FastAPI, Pydantic v2, and Uvicorn.
- **Reason**: FastAPI provides high-throughput asynchronous execution, native WebSocket support, automatic OpenAPI/Swagger documentation, and seamless integration with Python's AI/vector ecosystem (ChromaDB, Google GenAI SDK, LangChain/LlamaIndex primitives).

### 1.2 Relational Database: SQLite via SQLAlchemy
- **Decision**: SQLite local database file (`backend/data/deskpilot.db`) using SQLAlchemy 2.0 ORM with schema creation via `Base.metadata.create_all()` (skipping Alembic migrations for hackathon speed).
- **Reason**: SQLite requires zero external server setup, runs out of the box on all operating systems, and effortlessly satisfies the concurrency and data volume of a 4-hour hackathon prototype without network latency.

### 1.3 Vector Database: Local ChromaDB (Disk Persisted)
- **Decision**: ChromaDB running locally in embedded persistent mode (`backend/chroma_db/`), storing chunks, embeddings, and metadata citations.
- **Reason**: Pure local execution, no cloud vendor dependency or Supabase configuration, with zero-cost embedding storage and instant cosine similarity retrieval.

### 1.4 LLM & Embedding Abstraction: Swappable Interface & GEMINI_MODEL
- **Decision**: All model interactions are routed through a single abstract base class (`LLMProvider`) implementing `generate_chat()`, `generate_structured()`, `embed_text()`, and `stream_chat()`. Model name is configured dynamically via the `GEMINI_MODEL` environment variable (never hardcoded), loaded from backend `.env`.
- **Reason**: Enables default integration with Gemini models dynamically via `GEMINI_API_KEY` and `GEMINI_MODEL`, while allowing hot-swapping to OpenAI, Anthropic, or Ollama in under 5 minutes without touching business logic.

### 1.5 Realtime Synchronization: WebSockets (`/ws`)
- **Decision**: Native FastAPI WebSocket manager broadcasting ticket updates, new messages, urgent escalations, and AI suggested replies.
- **Reason**: Delivers sub-10ms push notifications to the agent console and customer chat, replacing frontend polling while maintaining fallback HTTP polling compatibility.

### 1.6 Execution & Process Management
- **Decision**: A root `package.json` with `npm run dev` (or a cross-platform PowerShell/Bash runner script) launches both backend (Uvicorn on port 8000) and frontend (Vite on port 3000) concurrently.
- **Reason**: Provides a true one-command developer workflow satisfying hackathon judging requirements.

---

## 2. Backend Directory Structure (`backend/`)

```
desk-pilot/
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                  # FastAPI app entry point, CORS, exception handlers
│   │   ├── config.py                # Pydantic BaseSettings, reading .env
│   │   ├── database.py              # SQLAlchemy engine, session maker, base model
│   │   ├── models/                  # SQLAlchemy ORM models
│   │   │   ├── __init__.py
│   │   │   ├── user.py              # User & Customer models
│   │   │   ├── ticket.py            # Ticket, Message, AgentTrace models
│   │   │   ├── knowledge.py         # KnowledgeArticle, CompanyPolicy models
│   │   │   ├── order.py             # OrderRecord & Product models
│   │   │   └── notification.py      # AdminNotification & AgentPolicyConfig
│   │   ├── schemas/                 # Pydantic request/response validation schemas
│   │   │   ├── __init__.py
│   │   │   ├── auth.py
│   │   │   ├── ticket.py
│   │   │   ├── knowledge.py
│   │   │   ├── state.py
│   │   │   └── order.py
│   │   ├── routers/                 # API route handlers
│   │   │   ├── __init__.py
│   │   │   ├── auth.py              # /api/auth/*
│   │   │   ├── state.py             # /api/state, /api/reset-demo
│   │   │   ├── tickets.py           # /api/tickets/*
│   │   │   ├── knowledge.py         # /api/kb/*, /api/company-policies/*
│   │   │   ├── orders.py            # /api/orders/*
│   │   │   └── websocket.py         # /ws connection & event router
│   │   ├── services/                # Core business logic
│   │   │   ├── __init__.py
│   │   │   ├── auth_service.py      # JWT hashing, issuance, verification
│   │   │   ├── ticket_service.py    # Ticket creation, reply flow, SLA calculations
│   │   │   ├── realtime.py          # WebSocket ConnectionManager & broadcast
│   │   │   └── llm/                 # Swappable LLM provider
│   │   │       ├── __init__.py
│   │   │       ├── base.py          # Abstract LLMProvider interface
│   │   │       ├── gemini.py        # Gemini implementation
│   │   │       └── factory.py       # Provider selector
│   │   └── rag/                     # Prepared for Loop 2 (ChromaDB + Indexing)
│   │       └── __init__.py
│   ├── chroma_db/                   # Prepared directory for ChromaDB vector storage
│   ├── data/
│   │   ├── deskpilot.db             # SQLite database file
│   │   ├── policies/                # PDF documents directory
│   │   └── seed_data.py             # Database seeder matching frontend mock state
│   ├── tests/                       # Pytest test suite
│   │   ├── conftest.py
│   │   ├── test_auth.py
│   │   └── test_tickets.py
│   ├── .env.example
│   ├── requirements.txt
│   └── README.md
├── docs/                            # Architectural specifications
├── Frontend/                        # Existing React 19 UI
└── package.json                     # Root orchestrator for 1-command startup
```

---

## 3. Build Order for Subsequent Loops

### Loop 1: Foundation (Current Loop)
- **Goal**: Working backend skeleton, SQLite database, auth (JWT + roles), seed script matching frontend demo data, core REST endpoints, WebSocket channel, and one-command run script.
- **Frontend Screens Wired**:
  - `LoginModal.tsx` (real JWT login for Priya S., Rohan Mehta, etc.)
  - `StorefrontWebsite.tsx` (product listing, order history, loading tickets from API)
  - `DeskPilotAdmin.tsx` (inbox ticket listing, viewing ticket thread)

### Loop 2: Knowledge Base & RAG
- **Goal**: ChromaDB vector store, PDF policy text extractor, chunking pipeline, semantic search with citations, and file download.
- **Frontend Screens Wired**:
  - `DeskPilotAdmin.tsx` -> "Policies" Tab (PDF file upload, reading with AI, article list)
  - `StorefrontWebsite.tsx` -> Store Policies drawer

### Loop 3: Conversation Brain (Hinglish & Detail Collection)
- **Goal**: Multi-turn dialogue agent with Gemini tool-use, clarification questioning, order details extraction, English + Hinglish fluency, and grounded citation generation.
- **Frontend Screens Wired**:
  - `StorefrontWebsite.tsx` -> Support Chat Drawer (live AI replies, tool execution chips, citations)

### Loop 4: Autonomous Ticketing & Triage
- **Goal**: Auto-triage pipeline: dynamic priority classification (P1/P2/P3), topic tagging, sentiment analysis (0–100 score + label), SLA deadline calculation, and agent routing.
- **Frontend Screens Wired**:
  - `DeskPilotAdmin.tsx` -> "Auto-triage all tickets with Gemini" button
  - Ticket priority badges & SLA countdown indicators in Left Inbox

### Loop 5: Agent Console & Realtime Copilot
- **Goal**: Copilot features: AI suggested reply generation with confidence %, human takeover/handback toggles, and live WebSocket push for incoming customer messages.
- **Frontend Screens Wired**:
  - `DeskPilotAdmin.tsx` -> "AI Suggested Reply" card with "Approve & send"
  - Realtime customer message streaming without manual page refresh
  - Admin notification bell for critical sentiment (< 20)

### Loop 6: Polish & Demo Verification
- **Goal**: End-to-end rehearsal: clean empty states, seed reset endpoint, performance tuning, and 1-command demo package.
- **Frontend Screens Wired**:
  - Full end-to-end storefront to agent console live workflow.
