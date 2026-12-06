# DeskPilot

**DeskPilot** is an AI-first autonomous customer support desk and storefront concierge built for **Threadora** (an Indian D2C apparel brand). It combines a bilingual English/Hinglish Gemini conversation brain, RAG-grounded store policy citations (ChromaDB + PDFs), deterministic guardrails in Python, hybrid AI triage with live SLA timers, and a real-time human-in-the-loop Agent Console over WebSockets.

---

## Architecture

```mermaid
flowchart LR
    UI["React + Vite Frontend (Port 3000)"] -- "REST /api/*" --> API["FastAPI Backend (Port 8000)"]
    UI <-- "WebSocket /ws?token=..." --> API
    API --> DB["SQLite + SQLAlchemy"]
    API --> VDB["ChromaDB Vector Store"]
    API --> LLM["Google Gemini API (gemini-3.5-flash-lite / embeddings)"]
```

---

## Quick Setup (Under 10 Lines)

```bash
git clone <local-repo> Desk-pilot && cd Desk-pilot
cp backend/.env.example backend/.env
# Edit backend/.env and set GEMINI_API_KEY=<your-google-ai-studio-key>
# Optional: python -c "import secrets; print(secrets.token_hex(32))" -> JWT_SECRET
npm run setup
npm run warmup
npm run dev
```

Open **http://localhost:3000** in two browser windows (Customer Storefront + Admin Console).

---

## Demo Logins

| Role | Name | Email | Password | Scenario |
| :--- | :--- | :--- | :--- | :--- |
| **Admin** | Priya S. | `priya.s@threadora.in` | `admin123` | Support Lead Console, approvals, policy PDFs |
| **Agent** | Aakash Verma | `aakash.v@threadora.in` | `agent123` | Logistics Specialist queue |
| **Customer** | Rohan Mehta | `rohan.m@example.com` | `customer123` | 2 hero orders (`#VN-2841` ₹3,450, `#VN-2846` ₹1,850 pending sync) |
| **Customer** | Ava Kapoor | `ava.k@example.com` | `customer123` | VIP customer, duplicate charge (`#VN-2845`) |
| **Customer** | Meera Patel | `meera.p@example.com` | `customer123` | Human escalation showcase |

---

## Commands: Tests, Evals & Maintenance

| Command | Description |
| :--- | :--- |
| `npm run setup` | Create `backend/.venv`, install Python & Node deps, seed SQLite, ingest `/Knowledge` PDFs |
| `npm run dev` | Start FastAPI (`127.0.0.1:8000`) and Vite (`localhost:3000`) concurrently |
| `npm run warmup` | Run startup self-check, `/api/health`, and one live agent warmup turn |
| `npm run test:all` | Run full `pytest` suite (`backend/tests`) + frontend production build |
| `npm run eval:all` | Run all 4 evaluation suites (`eval:rag`, `eval:agent`, `eval:triage`, `eval:console`) |
| `npm run demo:reset` | Reset SQLite database cleanly back to seeded demo state |

---

## Folder Map

```text
Desk-pilot/
├── Frontend/              # React 19 + Tailwind + Vite storefront & admin console
├── backend/
│   ├── app/
│   │   ├── main.py        # FastAPI app, lifespan SLA monitor, /api/health
│   │   ├── routers/       # auth, state, tickets, orders, knowledge, policy, notifications, ws
│   │   ├── services/      # agent/ (tools, prompts, locks), copilot, triage, sla, routing
│   │   ├── rag/           # PyMuPDF PDF ingestion, chunker, ChromaDB retriever
│   │   └── scripts/       # eval_rag, eval_agent, eval_triage, eval_console, warmup, bench_latency
│   ├── data/              # SQLite DB + policy PDFs + seed_data.py
│   └── tests/             # pytest unit & integration suites
├── Knowledge/             # Source Threadora store policy PDFs
├── docs/                  # API_CONTRACT, DATA_MODELS, ARCHITECTURE, DEMO_SCRIPT, EVAL_REPORT
├── scripts/               # Cross-platform Node setup & eval-all runners
└── reference/             # Original read-only Express prototype
```

---

## Honest Limitations

- **Gemini Free-Tier Rate Limits**: Rapid bursts (>15 RPM on `gemini-3.5-flash-lite`) trigger automatic exponential backoff (`0.8s`/`1.6s`/`3.2s`); if exhausted, tickets gracefully escalate to a human with a holding message.
- **SQLite Concurrency**: Designed for single-node hackathon/demo workloads rather than horizontal multi-worker production scaling.
- **Analytics & Stretch Features**: Basic sentiment scoring and SLA timers are built; full BI dashboards (CSAT survey collection, knowledge-gap trend charts, PDF semantic diffing) are out of scope in v1.
- **Token Streaming**: `chat.stream_chunk` is marked `[LATER]` in `docs/API_CONTRACT.md`; full messages push via WebSocket on completion.
