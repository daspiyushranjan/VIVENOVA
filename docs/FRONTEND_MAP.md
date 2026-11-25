# DeskPilot Frontend Map & Reconnaissance

## 1. Stack and Run Instructions

- **Framework**: React 19 (`react` ^19.0.1, `react-dom` ^19.0.1)
- **Language**: TypeScript (`typescript` ^7.0.2 / ES2022)
- **Build Tool**: Vite 8 (`vite` ^8.3.0) with `@vitejs/plugin-react`
- **Styling / UI**: Tailwind CSS v4 (`@tailwindcss/vite` ^4.3.3, `tailwindcss` ^4.3.3), Lucide React icons (`lucide-react` ^0.546.0), Motion (`motion` ^12.23.24)
- **Routing**: Internal state-based routing via `App.tsx` (`viewMode: 'website' | 'admin'`, `activeTab: 'inbox' | 'policies' | 'automation' | 'orders'`), no `react-router` dependency.
- **State Management**: React `useState` & `useCallback` in `App.tsx`, maintaining a unified `DeskState` object synced via `/api/state` with background polling (every 5s for admin). Auth token cached in `localStorage` under `threadora_deskpilot_token`.
- **Existing Run Command**:
  ```bash
  cd Frontend
  bun install # or npm install
  npm run dev # currently launches "tsx server.ts" on port 3000
  ```
  *(In future loops, the frontend will be served via standard Vite `npm run build` or Vite dev server proxying `/api` to the FastAPI backend).*

---

## 2. Screen & Component Mapping

| Screen / Component | File Path | Product Area | What It Shows | Mock / Hardcoded Data Used | Real API Endpoints Needed |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Storefront Homepage & Catalog** | `Frontend/src/components/StorefrontWebsite.tsx` | Context / Store | Product grid (Knitwear, Linen, Jackets, Bags), hero banner, shopping bag drawer, order placement modal. | Initial product catalog (4 items: PRD-101 to PRD-104), sizes, pricing. | `GET /api/state`, `POST /api/orders` |
| **Customer Order History** | `Frontend/src/components/StorefrontWebsite.tsx` | Context / Store | Customer's placed orders, delivery status badges, payment status, tracking numbers (`#VN-2841`, etc.). | Hardcoded demo orders in state (`#VN-2841`, `#VN-2846`, etc.). | `GET /api/state` (or `GET /api/orders`) |
| **Customer Support Chat Drawer** | `Frontend/src/components/StorefrontWebsite.tsx` | 2. Conversation Brain & 3. Ticketing | Floating support widget, new ticket form (Order #, Topic, Subject, Message), conversation message history, AI response tool-chips, "Request Human Specialist" escalation button. | Hardcoded initial tickets (VN-3842 Rohan Mehta, etc.), static topic list. | `POST /api/tickets`, `POST /api/tickets/{id}/reply`, `POST /api/tickets/{id}/request-human`, `GET /api/state` |
| **Store Policies (Customer View)** | `Frontend/src/components/StorefrontWebsite.tsx` | 1. Knowledge Base | Accordion/drawer of company policies (Shipping, Refunds, Exchanges, Warranty) for customer reading. | Hardcoded articles from state. | `GET /api/state` (or `GET /api/company-policies`) |
| **Agent Console: Inbox & Queue** | `Frontend/src/components/DeskPilotAdmin.tsx` | 4. Agent Console & 3. Ticketing | 3-pane dashboard: Left list of tickets with Priority chips (P1, P2, P3), Status badges, SLA timers ("in 45m"), Sentiment tags (Critical, Neutral, Satisfied). Filter by status/priority. "Auto-triage all tickets with Gemini" button. | Seeded tickets in `verve-desk-state.json`, hardcoded SLA countdown strings. | `GET /api/state` (or `GET /api/tickets`), `POST /api/tickets/auto-triage`, `PATCH /api/tickets/{id}` |
| **Agent Console: Conversation View** | `Frontend/src/components/DeskPilotAdmin.tsx` | 4. Agent Console & 2. Conversation Brain | Middle pane of active ticket: message bubbles (customer, gemini_agent, admin), tool summary badges, agent reasoning trace steps (collapsible trace with tool execution timing), agent reply editor, quick canned responses. | Seed messages, static quick snippets array (`quickSnippets`). | `POST /api/tickets/{id}/reply`, `GET /api/tickets/{id}/messages` |
| **Agent Console: Copilot & Customer Inspector** | `Frontend/src/components/DeskPilotAdmin.tsx` | 4. Agent Console | Right pane of active ticket: Customer profile & LTV, Order detail card, AI Suggested Reply card with Confidence % and Grounded Sources count, "Approve & send" button, Human Takeover toggle, High-value refund approval card. | Static customer profiles (LTV, segment), suggested reply text. | `POST /api/tickets/{id}/approve-suggested`, `POST /api/tickets/{id}/run-ai`, `POST /api/tickets/{id}/approval`, `POST /api/tickets/{id}/analyze-sentiment` |
| **Policy & Knowledge Management** | `Frontend/src/components/DeskPilotAdmin.tsx` | 1. Knowledge Base | PDF upload drag-and-drop zone ("Upload & Read PDF with Gemini"), extracted knowledge article list, company policy list, delete/edit article buttons. | Initial KB articles (KB-01 to KB-04) in state. | `POST /api/kb`, `POST /api/kb/upload-pdf`, `GET /api/kb/{id}/pdf`, `PUT /api/kb/{id}`, `DELETE /api/kb/{id}`, `POST /api/company-policies`, `PUT /api/company-policies/{id}`, `DELETE /api/company-policies/{id}` |
| **Automation & Agent Config** | `Frontend/src/components/DeskPilotAdmin.tsx` | 3. Ticketing & 4. Agent Console | Auto-deploy toggle (Autonomous vs Review Mode), auto-refund limit slider (₹0 - ₹10,000), Gemini reasoning depth (LOW, MEDIUM, HIGH), Brand voice editor, Escalation rules editor. | Hardcoded policy defaults in `state.policy`. | `PUT /api/policy` |
| **Admin Notifications Drawer** | `Frontend/src/components/DeskPilotAdmin.tsx` | 4. Agent Console | Header notification bell showing urgent/critical ticket alerts (e.g., Sentiment < 20 or human requested), mark as read, mark all read. | In-memory notifications in state. | `POST /api/notifications/{id}/read`, `POST /api/notifications/read-all` |
| **Login / Register Modal** | `Frontend/src/components/LoginModal.tsx` | Auth | Authentication modal for customer and admin/agent accounts. 1-click demo login buttons for Priya S., Rohan Mehta, Ava Kapoor, Meera Patel. | `DEMO_ACCOUNTS` array with prefilled credentials. | `POST /api/auth/login`, `POST /api/auth/register` |

---

## 3. Direct LLM or External Calls to Move to Backend

> **Key Finding**: In `Frontend/src/`, there are **NO direct browser-to-Gemini SDK calls**! All Gemini SDK usage was isolated inside `Frontend/server/agent.ts` and `Frontend/server.ts`. 

The external calls and AI operations currently implemented in `Frontend/server/agent.ts` that will be replaced by the FastAPI backend include:
1. `Frontend/server/agent.ts`: Lines 26–41 – `GoogleGenAI` initialization with `process.env.GEMINI_API_KEY`.
2. `Frontend/server/agent.ts`: Lines 342, 697 – Gemini chat agent loop calling `gemini-4-hydrogen` with tool declarations (`lookup_customer_profile`, `lookup_order`, `search_store_policy`, `read_policy_pdf`, `sync_pending_payment`, `issue_order_refund`, `initiate_exchange_or_return`, `request_human_assistance`).
3. `Frontend/server/agent.ts`: Line 836 – Gemini sentiment analysis prompt calling `gemini-4-hydrogen` to return structured JSON (`sentimentScore`, `sentimentLabel`, `sentimentReason`).
4. `Frontend/server/agent.ts`: Line 924 – Gemini auto-triage classifier evaluating priority (P1/P2/P3), topic, and initial triage summary.
5. `Frontend/server/agent.ts`: PDF parsing with Gemini multimodal file processing for uploaded policy documents.

---

## 4. Environment Variables Expected

- `GEMINI_API_KEY`: API key for Google Gemini model calls (backend).
- `SESSION_SECRET`: Used in Express for HMAC token signing; will become `JWT_SECRET` in FastAPI backend.
- `PORT`: Currently defaults to 3000 in `Frontend/server.ts`. Backend will run on 8000; Vite dev on 3000/5173.
- `VITE_API_BASE_URL`: Frontend configuration to point API client requests to `http://localhost:8000` (defaults to empty string for relative proxying).

---

## 5. Issues & Risks Found

1. **Internal Gemini Model Name (`gemini-4-hydrogen`)**:
   - `server/agent.ts` calls `model: 'gemini-4-hydrogen'`. This is an experimental internal AI Studio checkpoint name and will throw a 404/400 error on standard public Gemini API keys unless redirected to `gemini-2.5-flash` or `gemini-1.5-flash`.
2. **Monolithic State Sync Pattern**:
   - Every mutation in `App.tsx` calls an endpoint and expects the full updated `{ state: DeskState }` in return. In addition, `App.tsx` sets a 5-second polling timer (`setInterval(() => refreshStateQuietly(), 5000)`). The backend must support returning `{ state: DeskState }` (or provide equivalent payload shapes) while introducing WebSockets for instant realtime updates.
3. **Hardcoded Agent Identity**:
   - The UI contains hardcoded strings referencing `Priya S.` (e.g., "Assigned to Priya S.", "Priya S. to Approve & send", "escalated to Priya S."). The backend seed script must include Priya S. (`priya.s@threadora.in`) as an agent/admin to match the UI perfectly.
4. **Token Handling & Session Format**:
   - The frontend currently uses an HMAC SHA-256 string (`base64url(payload).base64url(sig)`), expecting `{ token: string, user: AuthUser, state: DeskState }` from `/api/auth/login`. FastAPI's standard JWT must match the claims structure `{ id, name, email, role, customerId }` so the frontend token parser does not break.
5. **Role System Discrepancy**:
   - Frontend `UserRole` type is `'admin' | 'customer'`. The hackathon requirement specifies 3 roles: `admin`, `agent`, `customer`. To maintain full compatibility without touching the UI, both `admin` and `agent` will be mapped to the admin desk view (`user.role === 'admin' || user.role === 'agent'`).
