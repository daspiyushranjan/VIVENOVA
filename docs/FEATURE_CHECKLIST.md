# DeskPilot Feature Checklist & Honest Audit

Status Legend: **Built** (fully implemented & tested) | **Partial** (core path works, minor scope gaps) | **Missing** (not implemented in v1)

---

## 1. Knowledge Base
| Capability | Status | Details & Evidence |
| :--- | :--- | :--- |
| Import & index policy PDFs | **Built** | `npm run ingest` + `POST /api/kb/upload-pdf` (PyMuPDF per-page extraction + Gemini multimodal scanned-page fallback + SHA-256 manifest idempotency into ChromaDB). |
| Grounded citations | **Built** | `backend/app/rag/retriever.py` returns `[file_name, page_number, section, score]` citations enforced in agent & copilot prompts. |
| PDF download / viewing | **Built** | `GET /api/kb/{id}/pdf` streams stored PDFs; Admin Policies tab shows file name, size, and `View PDF`. |
| KB versioning | **Missing** | Re-uploading the same filename overwrites the article & chunks cleanly rather than retaining `v1`/`v2` historical versions. |
| Knowledge-gap tracking UI | **Partial** | `retrieve_detailed()` flags `answerable: false` (< `0.63` confidence / out-of-scope) and offers human escalation, but unanswered questions are not persisted into a `kb_gaps` admin table. |

---

## 2. Conversation Brain
| Capability | Status | Details & Evidence |
| :--- | :--- | :--- |
| Clarifies & collects details | **Built** | Multi-turn Gemini tool loop (`backend/app/services/agent/agent.py`) checks customer orders and asks 1 clarifying question listing options when order ID is ambiguous. |
| English & Hinglish fluency | **Built** | Detects Romanized Hinglish (`eval_rag` 100%, `eval_console` Hinglish scenario pass) and mirrors customer's language naturally without switching to Devanagari. |
| Prompt injection defense | **Built** | System instructions treat customer text as untrusted data; tools bind `customer_id` strictly from authenticated ticket context in Python. |
| Token-by-token streaming | **Missing** | `chat.stream_chunk` is marked `[LATER]`; complete messages deliver live via WebSocket `message.created`. |

---

## 3. Ticketing
| Capability | Status | Details & Evidence |
| :--- | :--- | :--- |
| AI triage (topic, priority, sentiment) | **Built** | `backend/app/services/triage.py` combines structured Gemini classification with code-enforced priority floors (payment deducted >= P2, sentiment < 20 >= P1, VIP bump) and manual lock flags. |
| Dynamic SLA timers & alerts | **Built** | `sla.py` + background `sla_monitor.py` (30s sweep) emit deduplicated 80% warning & 100% breach alerts; frontend runs local 30s countdowns with UTC ISO timestamps. |
| Skill-based agent routing | **Built** | `routing.py` assigns escalated tickets by skill matrix (`Priya S.`, `Aakash Verma`, `Neha Sharma`) and lowest active P1/P2 load, logged in `ticket_events`. |

---

## 4. Actions (With Guardrails in Code)
| Capability | Status | Details & Evidence |
| :--- | :--- | :--- |
| Order lookup & customer isolation | **Built** | `tools.py` ignores model-supplied customer overrides; cross-customer lookups/refunds are blocked in code. |
| Payment sync (`Payment Deducted`) | **Built** | `sync_pending_payment` reconciles pending gateway sync orders to `Paid` / `Confirmed`. |
| Refund execution + approval cap | **Built** | Refunds `<= ₹2,500` execute autonomously; `> ₹2,500` create `Pending Approval` gates re-validated server-side on `POST /api/tickets/{id}/approval`. |
| Cancel, exchange, warranty claim | **Built** | Policy-checked cancellation (blocks dispatched/delivered), 14-day size exchange/return label generation, and warranty replacement tracking. |

---

## 5. Agent Console & Realtime Copilot
| Capability | Status | Details & Evidence |
| :--- | :--- | :--- |
| Grounded suggested replies | **Built** | `copilot.py` drafts suggestions with confidence % and source count on review mode, human pause, escalation, or `Draft AI` click; never auto-sends. |
| Edit, Approve & Send | **Built** | `POST /api/tickets/{id}/approve-suggested` validates non-empty body, posts as `admin` with real agent name, clears draft, broadcasts live. |
| Live takeover, handback & race lock | **Built** | `PATCH /api/tickets/{id}` + per-ticket `asyncio.Lock` + pre-save DB re-check discards in-flight AI replies if human takes over mid-run. |
| Realtime WebSocket + Bell alerts | **Built** | JWT-authenticated `/ws`, customer-isolated audience scoping, 300ms debounced quiet refresh, exponential backoff reconnect, live Notification Bell. |

---

## 6. Admin & Analytics
| Capability | Status | Details & Evidence |
| :--- | :--- | :--- |
| Live inbox filtering & urgency sort | **Built** | Sorts by sentiment urgency or SLA breach deadline; full-text search across ID, customer, subject, topic. |
| Automation settings & policy CRUD | **Built** | Toggle Autonomous vs. Review mode, edit `autoRefundLimitInr`, `brandVoice`, `escalationRules`, manage Company Policies & PDFs. |
| Resolution rate / CSAT / gap charts | **Missing** | Individual ticket sentiment scores and operational `ticket_events` audit logs are implemented, but aggregate KPI dashboards (`AI resolution rate`, CSAT trends, KB gap reports) were not built in v1. |
