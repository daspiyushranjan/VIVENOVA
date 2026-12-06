# DeskPilot Feature Checklist & Honest Audit

Status Legend: **Built** (fully implemented & verified end-to-end) | **Built (Seeded History)** (working UI + DB queries, seeded with 14-day demo history) | **Partial** (core path works with explicit limitations) | **Missing** (not implemented in v2)

---

## 1. Knowledge Base & Versioning
| Capability | Status | Details & Evidence |
| :--- | :--- | :--- |
| Import & index policy PDFs | **Built** | `npm run ingest` + `POST /api/kb/upload-pdf` (PyMuPDF per-page extraction + Gemini multimodal scanned-page fallback + SHA-256 manifest idempotency into ChromaDB). |
| Grounded citations + validator | **Built** | `backend/app/rag/retriever.py` returns `[file_name, page_number, section, score]`; `validate_reply_citations()` in `policy_rules.py` strips fabricated citations and normalizes verified sources to `[file, p. N]`. |
| PDF download / viewing | **Built** | `GET /api/kb/{id}/pdf` streams stored PDFs; Admin Policies tab shows file name, size, and `View PDF`. |
| KB versioning & rollback | **Built** | `kb_article_versions` table stores immutable snapshots + `data/policies/versions/` archives; `v{N}` badges, `GET /api/kb/{id}/versions`, and `POST /api/kb/{id}/rollback/{version}` re-index only the active version in ChromaDB. |
| Knowledge-gap tracking UI | **Built** | `kb_gaps` logs unanswerable questions grouped by semantic similarity (`0.82` cosine threshold / normalized match); Admin Policies tab lists *"Questions we could not answer"* with `Create article` (title prefill, human-authored body) and `Dismiss`, plus auto-resolve on KB save/upload. |

---

## 2. Conversation Brain
| Capability | Status | Details & Evidence |
| :--- | :--- | :--- |
| Clarifies & collects details | **Built** | Multi-turn Gemini tool loop (`backend/app/services/agent/agent.py`) inspects customer orders and asks 1 clarifying question listing options when order ID is ambiguous. |
| English & Hinglish fluency | **Built** | Detects Romanized Hinglish (`eval_rag` 100%, `eval_console` Hinglish scenario pass) and mirrors the customer's language naturally without switching to Devanagari. |
| Guarded AI closure (`close_ticket`) | **Built** | Requires `customerConfirmed=True`, matching customer confirmation phrase, no pending approval, and no human escalation/pause; sets `resolved_by='ai'` & asks for 1–5 CSAT rating. |
| Prompt injection defense | **Built** | System instructions treat customer text as untrusted data; tools bind `customer_id` strictly from authenticated ticket context in Python. |
| Token-by-token streaming | **Missing** | `chat.stream_chunk` is marked `[LATER]` in `docs/API_CONTRACT.md`; full messages deliver live via WebSocket `message.created`. |

---

## 3. Ticketing & CSAT
| Capability | Status | Details & Evidence |
| :--- | :--- | :--- |
| AI triage (topic, priority, sentiment) | **Built** | `backend/app/services/triage.py` combines structured Gemini classification with code-enforced priority floors (payment deducted >= P2, sentiment < 20 >= P1, VIP bump) and manual lock flags. |
| Dynamic SLA timers & alerts | **Built** | `sla.py` + background `sla_monitor.py` (30s sweep) emit deduplicated 80% warning & 100% breach alerts; frontend runs local 30s countdowns with UTC ISO timestamps. |
| Skill-based agent routing | **Built** | `routing.py` assigns escalated tickets by skill matrix (`Priya S.`, `Aakash Verma`, `Neha Sharma`) and lowest active P1/P2 load, logged in `ticket_events`. |
| Resolution attribution & CSAT | **Built** | Tickets record `resolved_at` and `resolved_by` (`ai` vs `human`); `POST /api/tickets/{id}/csat` (customer-only, own ticket, `Resolved` only, once per ticket, 1–5 stars, comment <= 500 chars) + interactive Storefront star prompt. |

---

## 4. Refunds & Store Actions (Policy-Enforced in Code)
| Capability | Status | Details & Evidence |
| :--- | :--- | :--- |
| Order lookup & customer isolation | **Built** | `tools.py` ignores model-supplied customer overrides; cross-customer lookups/refunds are blocked in Python. |
| Payment sync (`Payment Deducted`) | **Built** | `sync_pending_payment` reconciles pending gateway sync orders to `Paid` / `Confirmed`. |
| Deterministic refund eligibility | **Built** | `policy_rules.py` requires a fixed `reason_code` (`cancel_before_shipping`, `duplicate_charge`, `payment_deducted_failed`, `damaged_or_defective_48h`, `return_approved_received`) validated against real DB order/payment/date/item state + cap (`₹2,500`). Paid+Shipped refunds are deterministically blocked with `[Threadora_Order_Cancellation_Policy.pdf, p. 1]`. |
| Cancel, exchange, warranty claim | **Built** | Policy-checked cancellation (blocks dispatched/delivered), size exchange/return label generation, and warranty replacement tracking. |

### Assumptions Where Policy PDFs Are Silent
- **Absent Return & Refund Policy PDFs**: `Threadora_Terms_and_Conditions.pdf` (p. 2) and `Threadora_Order_Cancellation_Policy.pdf` (p. 1–3) reference separate *Threadora Return Policy* and *Threadora Refund Policy* documents not present in `/knowledge/`. Safely, post-delivery "changed mind" refunds and un-received returns (`Delivered` / `Return Label Sent`) are treated as **not eligible** for instant cash refund until marked `Return Received`; customers are offered prepaid return/exchange or human review.
- **Delivery Timestamp Missing**: `OrderRecord` stores `placed_at` without a separate `delivered_at` column; the 48-hour damaged/defective window (from `Shipping_and_Delivery_Policy.pdf, p. 3` & `Product_Information_Document.pdf, p. 4`) uses `placed_at` safely unless an explicit delivery timestamp is added.

---

## 5. Agent Console, Copilot & Analytics
| Capability | Status | Details & Evidence |
| :--- | :--- | :--- |
| Grounded suggested replies | **Built** | `copilot.py` drafts citation-validated suggestions with confidence % and source count; never auto-sends. |
| Edit, Approve & Send | **Built** | `POST /api/tickets/{id}/approve-suggested` posts as `admin` with real agent name and broadcasts live. |
| Live takeover, handback & race lock | **Built** | `PATCH /api/tickets/{id}` + per-ticket `asyncio.Lock` + pre-save DB re-check discards stale in-flight AI replies. |
| Realtime WebSocket + Bell alerts | **Built** | JWT-authenticated `/ws`, customer-isolated audience scoping, exponential backoff reconnect, live Notification Bell. |
| Analytics Dashboard & Sidebar Stat | **Built (Seeded History)** | `GET /api/analytics?range=today|7d|30d` & CSS/SVG Analytics tab (`Tickets per Day`, `Topics`, `Sentiment`, `CSAT` distribution, `AI resolution rate`, SLA, FRT, Refunds, Open Gaps). Sidebar `AI resolution today` calls the exact same `compute_analytics()` service. **Note**: `npm run seed` / `demo:reset` includes 60 historical resolved tickets and 10 historical refunded orders over the past 14 days (`is_historical=True`, hidden from live Inbox) so KPIs and charts are populated on first launch. |
| Security Hardening (Loop 8) | **Built** | Deterministic `action_authorizer` injection guard + DB-state gate, `DRY_RUN` simulation mode (`DEMO MODE` badge), bidirectional PII redactor + log filter, 24h `idempotency_log` (`422` missing key) on direct refund & order update endpoints, strict admin RBAC on `POST /api/orders/{id}/refund`, and confidence routing (`<0.50` risk escalation, `<0.60` uncertainty note, collapsible `Source` citations with score). |
