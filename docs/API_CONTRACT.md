# DeskPilot API Contract (REST & WebSocket)

> **Source of Truth**: Any modifications to backend endpoints or payloads must be updated in this document first. All frontend requests directly map to this specification.

---

## 1. Authentication & Roles

Roles:
- `admin`: Full administrative access (policies, automation settings, triage, inbox, orders).
- `agent`: Support specialist (inbox, replies, approvals, takeover).
- `customer`: Storefront access (view customer's own orders, tickets, and conversations).

### 1.1 POST /api/auth/login [MVP]
Authenticate an existing user with email and password.

- **Request**:
  ```json
  {
    "email": "priya.s@threadora.in",
    "password": "admin123"
  }
  ```
- **Response (200 OK)**:
  ```json
  {
    "token": "eyJhbGciOi...",
    "user": {
      "id": "USR-ADMIN-1",
      "name": "Priya S.",
      "email": "priya.s@threadora.in",
      "role": "admin",
      "customerId": null
    },
    "state": { ...DeskState... }
  }
  ```
- **Error (401 Unauthorized)**:
  ```json
  { "error": "Invalid email or password." }
  ```

### 1.2 POST /api/auth/register [MVP]
Register a new customer account.

- **Request**:
  ```json
  {
    "name": "Arjun Sharma",
    "email": "arjun.s@example.com",
    "password": "customer123",
    "address": "12 Indiranagar, Bengaluru"
  }
  ```
- **Response (200 OK)**:
  ```json
  {
    "token": "eyJhbGciOi...",
    "user": {
      "id": "USR-CUS-106",
      "name": "Arjun Sharma",
      "email": "arjun.s@example.com",
      "role": "customer",
      "customerId": "CUS-106"
    },
    "state": { ...DeskState... }
  }
  ```

### 1.3 GET /api/auth/me [MVP]
Get current authenticated user profile.
- **Headers**: `Authorization: Bearer <token>`
- **Response (200 OK)**:
  ```json
  {
    "user": {
      "id": "USR-ADMIN-1",
      "name": "Priya S.",
      "email": "priya.s@threadora.in",
      "role": "admin",
      "customerId": null
    }
  }
  ```

---

## 2. Core State & Sync

### 2.1 GET /api/state [MVP]
Fetch the unified desk state scoped to the authenticated user's role.
- **Headers**: `Authorization: Bearer <token>`
- **Response (200 OK)**:
  ```json
  {
    "user": { "id": "USR-ADMIN-1", "name": "Priya S.", "email": "priya.s@threadora.in", "role": "admin" },
    "state": {
      "products": [ ...Product... ],
      "customers": [ ...CustomerProfile... ],
      "orders": [ ...OrderRecord... ],
      "tickets": [ ...Ticket... ],
      "knowledgeBase": [ ...KnowledgeArticle... ],
      "companyPolicies": [ ...CompanyPolicy... ],
      "notifications": [ ...AdminNotification... ],
      "policy": { ...AgentPolicyConfig... },
      "analyticsSummary": {
        "aiResolutionRateToday": 75.0,
        "resolvedToday": 3,
        "totalToday": 4,
        "openKnowledgeGapsCount": 0
      }
    }
  }
  ```
  Note: `tickets` excludes `isHistorical: true` seeded analytics rows so live inbox/storefront views stay focused. `analyticsSummary` is included for `admin` and `agent` roles using the same `compute_analytics()` logic as `/api/analytics`.

---

## 3. Tickets & Agent Console

### 3.1 GET /api/tickets [MVP]
List tickets (admin/agent sees all; customer sees their own).
- **Headers**: `Authorization: Bearer <token>`
- **Query Params (Optional)**: `status`, `priority`, `assignedTo`
- **Response (200 OK)**:
  ```json
  {
    "tickets": [ ...Ticket... ]
  }
  ```

### 3.2 POST /api/tickets [MVP]
Customer creates a new support ticket / conversation.
- **Headers**: `Authorization: Bearer <token>`
- **Request**:
  ```json
  {
    "subject": "Payment deducted, order pending confirmation",
    "message": "Hi, I paid for my order yesterday but never got a confirmation.",
    "orderId": "#VN-2841",
    "topic": "Order status"
  }
  ```
- **Response (200 OK)**:
  ```json
  {
    "ticket": { ...Ticket... },
    "state": { ...DeskState... },
    "agentWarning": null
  }
  ```

### 3.3 GET /api/tickets/{id} [MVP]
Retrieve single ticket details with full message thread and agent trace.
- **Headers**: `Authorization: Bearer <token>`
- **Response (200 OK)**:
  ```json
  {
    "ticket": { ...Ticket... }
  }
  ```

### 3.4 POST /api/tickets/{id}/reply [MVP]
Send a message on a ticket. Can be sent by a customer, agent, or AI.
- **Headers**: `Authorization: Bearer <token>`
- **Request**:
  ```json
  {
    "body": "Could you please confirm the UPI reference number?"
  }
  ```
- **Response (200 OK)**:
  ```json
  {
    "ticket": { ...Ticket... },
    "state": { ...DeskState... },
    "agentWarning": null
  }
  ```

### 3.5 PATCH /api/tickets/{id} [MVP]
Update ticket properties (status, priority, topic, aiPausedForHuman, assignedTo).
- **Headers**: `Authorization: Bearer <token>` (Admin/Agent only)
- **Takeover & Handback Rules (Loop 5)**:
  - `aiPausedForHuman: true` (Takeover): pauses automated AI replies (`ai_paused_for_human = true`), assigns `assignedTo` to the acting agent (`user.name` unless explicitly overridden), and records a `takeover` entry in `ticket_events`.
  - `aiPausedForHuman: false` (Handback): resumes AI auto-replies on the next customer message (`ai_paused_for_human = false`, `human_requested = false`), preserves current `assignedTo`, and records a `handback` entry in `ticket_events`.
- **Request**:
  ```json
  {
    "status": "Resolved",
    "priority": "P2",
    "topic": "Billing & Refunds",
    "aiPausedForHuman": false,
    "assignedTo": "Priya S."
  }
  ```
- **Response (200 OK)**:
  ```json
  {
    "ticket": { ...Ticket... },
    "state": { ...DeskState... }
  }
  ```

### 3.6 POST /api/tickets/{id}/request-human [MVP]
Customer requests human takeover when unsatisfied with automated answers.
- **Headers**: `Authorization: Bearer <token>`
- **Request**:
  ```json
  {
    "reason": "Customer requested human specialist to verify refund status."
  }
  ```
- **Response (200 OK)**:
  ```json
  {
    "ticket": { ...Ticket... },
    "state": { ...DeskState... }
  }
  ```

### 3.7 POST /api/tickets/{id}/run-ai [MVP]
Trigger AI reasoning on ticket (auto reply, copilot draft suggestion, or force send).
- **Headers**: `Authorization: Bearer <token>` (Admin/Agent only)
- **Modes**:
  - `"draft"`: Calls copilot suggestion engine (`generate_suggestion`), saves `aiSuggestedReply`, `aiSuggestedConfidence`, and `aiGroundedSources` without auto-sending, and emits `ticket.ai_typing` + `ticket.ai_suggested`.
  - `"auto"`: Runs autonomous agent unless `aiPausedForHuman` is true (in which case it skips model auto-reply and drafts a copilot suggestion).
  - `"send"`: Forces an autonomous agent reply.
- **Request**:
  ```json
  {
    "mode": "auto"
  }
  ```
- **Response (200 OK)**:
  ```json
  {
    "ticket": { ...Ticket... },
    "state": { ...DeskState... }
  }
  ```

### 3.8 POST /api/tickets/{id}/approve-suggested [MVP]
Agent approves AI-suggested draft with optional manual edits and sends to customer.
- **Headers**: `Authorization: Bearer <token>` (Admin/Agent only)
- **Behavior (Loop 5)**:
  - Uses `editedBody` if provided (rejects empty/whitespace-only bodies with HTTP `400`), otherwise uses saved `aiSuggestedReply`.
  - Appends a message with `role = "admin"` and `authorName = user.name` (the real agent's name).
  - Clears `aiSuggestedReply`, `aiSuggestedConfidence`, and `aiGroundedSources`.
  - Broadcasts `message.created` and `ticket.updated`.
- **Request**:
  ```json
  {
    "editedBody": "Hi Rohan, I confirmed your order is shipping today with tracking BD-8829104-IN."
  }
  ```
- **Response (200 OK)**:
  ```json
  {
    "ticket": { ...Ticket... },
    "state": { ...DeskState... }
  }
  ```

### 3.9 POST /api/tickets/{id}/approval [LATER / MVP Mock]
Approve or decline high-value refund or action proposed by AI.
- **Headers**: `Authorization: Bearer <token>`
- **Request**:
  ```json
  {
    "decision": "approve"
  }
  ```
- **Response (200 OK)**:
  ```json
  {
    "ticket": { ...Ticket... },
    "state": { ...DeskState... }
  }
  ```

### 3.10 POST /api/tickets/{id}/analyze-sentiment [MVP]
Analyze sentiment score (0–100), sentimentLabel ('Critical' | 'Frustrated' | 'Neutral' | 'Satisfied'), and reason.
- **Headers**: `Authorization: Bearer <token>`
- **Response (200 OK)**:
  ```json
  {
    "ticket": { ...Ticket... },
    "state": { ...DeskState... }
  }
  ```

### 3.11 POST /api/tickets/auto-triage [MVP]
Auto-triage all open tickets: sets priority (P1/P2/P3), topic, sentiment, and SLA deadline with hybrid code-enforced floors. Concurrency limit 3. Skips manually locked fields.
- **Headers**: `Authorization: Bearer <token>`
- **Response (200 OK)**:
  ```json
  {
    "processedCount": 3,
    "state": { ...DeskState... }
  }
  ```

### 3.12 GET /api/tickets/{id}/events [MVP - Loop 4]
Retrieve operational event history for a ticket (triage, routing, SLA warnings/breaches, escalations).
- **Headers**: `Authorization: Bearer <token>` (Admin/Agent only)
- **Response (200 OK)**:
  ```json
  {
    "events": [
      {
        "id": "EVT-01",
        "ticketId": "VN-3842",
        "eventType": "triaged",
        "reason": "Auto-triaged: Priority floor P2 applied due to payment deduction.",
        "actor": "gemini",
        "createdAt": "2026-11-28T10:00:00Z"
      }
    ]
  }
  ```

### 3.13 POST /api/tickets/{id}/csat [Loop 7]
Customer submits a 1–5 star CSAT rating once on their own `Resolved` ticket (`resolvedAt` and `resolvedBy: 'ai' | 'human'` are recorded automatically when a ticket resolves via AI `close_ticket`, admin `PATCH`, or supervisor refund approval).
- **Headers**: `Authorization: Bearer <token>` (`customer` role only; ticket owner only)
- **Request**: `{ "score": 5, "comment": "Fast and clear support!" }` (`score` 1..5 required; `comment` max 500 chars)
- **Validation**: `403` for non-customers or other customers' tickets, `400` if status is not `Resolved`, `409` if already rated.
- **Response (200 OK)**: `{ "ticket": { ...Ticket... }, "state": { ...DeskState... } }`

### 3.14 GET /api/analytics?range=today|7d|30d [Loop 7]
Unified analytics endpoint (admin/agent only) computing live and historical KPI metrics from SQLite:
`totalTickets`, `resolvedCount`, `aiResolutionRate` (resolved by AI with zero human messages), `escalationRate`, `avgFirstResponseAiSeconds`/`Minutes`, `avgFirstResponseHumanSeconds`/`Minutes`, `avgResolutionTimeHours`, `slaMetPct`, `slaBreachedCount`, `csatAverage`, `csatCount`, `csatDistribution`, `ticketsByTopic`, `sentimentDistribution`, `refundsExecuted`, `refundsPending`, `openKnowledgeGapsCount`, and `ticketsPerDay`.

---

## 4. Knowledge Base & Policies

### 4.1 POST /api/kb [MVP]
Create manual knowledge base article.
- **Request**:
  ```json
  {
    "title": "UPI Payment Settlement Policy",
    "category": "Payments & Refunds",
    "summary": "Settlement timelines for UPI transactions",
    "content": "UPI settlements take 24-48 hours depending on the acquiring bank."
  }
  ```
- **Response (200 OK)**: `{ "state": { ...DeskState... } }`

### 4.2 PUT /api/kb/{id} [MVP]
Update knowledge base article.
- **Response (200 OK)**: `{ "state": { ...DeskState... } }`

### 4.3 DELETE /api/kb/{id} [MVP]
Delete knowledge base article.
- **Response (200 OK)**: `{ "state": { ...DeskState... } }`

### 4.4 POST /api/kb/upload-pdf [MVP]
Upload policy PDF (supports multipart form-data or JSON with `pdfBase64`) for validation, extraction, chunking, and ChromaDB indexing.
- **Validation**: File size <= 15MB, Magic bytes header `%PDF-`.
- **Request (Multipart)**: `file` (binary PDF), optional `title`, `category`.
- **Request (JSON)**:
  ```json
  {
    "fileName": "Store_Return_Policy_2026.pdf",
    "pdfBase64": "JVBERi0xLjQKJ...",
    "title": "Store Return Policy",
    "category": "Returns & Exchanges"
  }
  ```
- **Response (200 OK)**:
  ```json
  {
    "article": { ...KnowledgeArticle... },
    "stats": {
      "pages": 4,
      "chunks": 8
    },
    "state": { ...DeskState... }
  }
  ```

### 4.5 GET /api/kb/{id}/pdf [MVP]
Download or stream actual stored PDF file from disk via FastAPI `FileResponse`. Returns 404 if not found or if the article is not a PDF.
- **Response (200 OK)**: PDF binary stream `application/pdf`

### 4.6 GET /api/kb/citations [MVP - Loop 2 RAG]
Semantic policy search across ChromaDB vector store with Hinglish-to-English normalization and citation references.
- **Request**: `GET /api/kb/citations?query=size+exchange+window&k=4`
- **Response (200 OK)**:
  ```json
  {
    "query": "size exchange window",
    "normalizedQuery": "14-day garment size exchange window policy",
    "detectedLanguage": "english",
    "answerable": true,
    "confidence": 0.8421,
    "citations": [
      {
        "articleId": "KB-03",
        "title": "14-Day Size Exchange & Return Label Policy",
        "fileName": "Threadora_Warranty_Policy.pdf",
        "pageNumber": 1,
        "section": "2. Warranty Coverage Period",
        "snippet": "Delivered garments within 14 days qualify for a free size exchange.",
        "score": 0.8421
      }
    ]
  }
  ```

### 4.7 POST /api/kb/reindex [MVP - Loop 2 RAG]
Admin endpoint to re-run full ingestion across all policy PDFs in `data/policies/` and sync manual articles.
- **Response (200 OK)**:
  ```json
  {
    "message": "Reindexing complete",
    "totalChunks": 62,
    "state": { ...DeskState... }
  }
  ```

### 4.8 Company Policies Endpoints [MVP]
- `POST /api/company-policies`: Add company policy.
- `PUT /api/company-policies/{id}`: Edit company policy.
- `DELETE /api/company-policies/{id}`: Delete company policy.

### 4.9 Knowledge Gaps Endpoints [Loop 7]
- `GET /api/kb/gaps` (admin/agent): Returns logged unanswerable questions grouped by semantic similarity (`count DESC, lastSeen DESC`).
- `POST /api/kb/gaps/{id}/dismiss` (admin/agent): Marks a knowledge gap as `dismissed`. Creating/updating/uploading KB articles automatically re-runs retrieval on open gaps and marks newly answerable ones as `resolved`.

### 4.10 KB Article Versioning & Rollback [Loop 7]
- `GET /api/kb/{id}/versions` (admin/agent): Returns immutable `kb_article_versions` snapshots (`version`, `title`, `content`, `createdAt`, `createdBy`, `changeNote`).
- `POST /api/kb/{id}/rollback/{version}` (admin/agent): Restores the article content (and archived PDF file if PDF) to that version and replaces ChromaDB chunks so only the active version is indexed.

---

## 5. Orders & Store Operations

### 5.1 POST /api/orders [MVP]
Place a new demo order from storefront bag.
- **Request**:
  ```json
  {
    "items": [
      { "productId": "PRD-101", "size": "M", "quantity": 1 }
    ]
  }
  ```
- **Response (200 OK)**:
  ```json
  {
    "order": { ...OrderRecord... },
    "state": { ...DeskState... }
  }
  ```

### 5.2 POST /api/orders/{order_id}/refund [Loop 8]
Strict admin-only direct refund endpoint (`user.role == "admin"`; `403` for `agent` and `customer`).
- **Headers**: `Authorization: Bearer <token>` (`admin` only)
- **Request**: `{ "idempotency_key": "...", "amountInr": 1299, "reasonCode": "DUPLICATE_CHARGE", "reason": "...", "ticketId": "VN-3844" }` (`idempotency_key` required; missing returns `422`).
- **Behavior**: Checks 24-hour `idempotency_log` cache, validates via `authorize_proposed_action`, and honors `DRY_RUN=true` (`simulated: true`, `[SIMULATED]` log, zero DB writes).

### 5.3 PATCH /api/orders/{order_id} [Loop 8]
Order status/payment/tracking update endpoint (admin/agent only).
- **Request**: `{ "idempotency_key": "...", "orderStatus": "Delivered", "paymentStatus": "Paid", "trackingCode": "..." }` (`idempotency_key` required; missing returns `422`).
- **Behavior**: 24-hour idempotency cache + `DRY_RUN` simulation mode.

### 5.4 POST /api/orders/{order_id}/cancel [Loop 8]
Cancel pre-dispatch order through `action_authorizer` with customer ownership enforcement (`403` on foreign orders) and `DRY_RUN` simulation support.

### 5.5 Loop 8 State & Citation Extensions
- `DeskState.dryRun`: Boolean indicating server `DRY_RUN` mode (`DEMO MODE` badge in UI).
- `TicketMessage.citations` & `Ticket.aiSuggestedCitations`: Optional retrieved source list (`fileName`, `pageNumber`, `section`, `score > 0`).

---

## 6. Admin Policy & Notifications

### 6.1 PUT /api/policy [MVP]
Update automation settings (brand voice, auto-deploy mode, refund limit).
- **Request**:
  ```json
  {
    "autoDeployEnabled": true,
    "autoRefundLimitInr": 2500,
    "thinkingLevel": "HIGH",
    "brandVoice": "Empathetic, clear, concise, fluent in English and Hinglish",
    "escalationRules": "Escalate on billing disputes or customer request"
  }
  ```
- **Response (200 OK)**: `{ "state": { ...DeskState... } }`

### 6.2 POST /api/notifications/{id}/read [MVP]
Mark single urgent notification as read.
- **Response (200 OK)**: `{ "state": { ...DeskState... } }`

### 6.3 POST /api/notifications/read-all [MVP]
Mark all notifications as read.
- **Response (200 OK)**: `{ "state": { ...DeskState... } }`

### 6.4 POST /api/reset-demo [MVP]
Reset DB state to fresh demo seed.
- **Response (200 OK)**: `{ "state": { ...DeskState... } }`

---

## 7. Realtime Channel (WebSocket / SSE)

### 7.1 WebSocket Endpoint: `ws://localhost:8000/ws` [MVP]
Client connects with auth token query param: `ws://localhost:8000/ws?token=<token>`.

- **Authentication & Audience Scoping (Loop 5)**:
  - Tokens are validated on connect; missing, expired, or invalid JWTs are rejected immediately (close code `4001` / HTTP 403).
  - `admin` / `agent` connections receive all events (`message.created`, `ticket.updated`, `ticket.ai_suggested`, `ticket.ai_typing`, `notification.urgent`).
  - `customer` connections ONLY receive ticket-scoped events (`message.created`, `ticket.updated`, `ticket.ai_typing`) for tickets belonging to their own `customerId` or `email`. They never receive another customer's events, `ticket.ai_suggested`, or `notification.urgent`.

#### Realtime Event Types & Payloads:

1. **`message.created`**: Broadcast when a new message is appended to a ticket.
   ```json
   {
     "event": "message.created",
     "data": {
       "ticketId": "VN-3842",
       "message": {
         "id": "MSG-9921",
         "role": "customer",
         "authorName": "Rohan Mehta",
         "body": "Can you check if my order was dispatched?",
         "createdAt": "2026-11-25T00:10:00Z"
       }
     }
   }
   ```

2. **`ticket.updated`**: Broadcast when ticket status, priority, SLA, or assignment changes.
   ```json
   {
     "event": "ticket.updated",
     "data": {
       "ticketId": "VN-3842",
       "ticket": {
         "id": "VN-3842",
         "status": "Human Requested",
         "priority": "P1",
         "priorityLabel": "Urgent",
         "aiPausedForHuman": true,
         "assignedTo": "Priya S."
       }
     }
   }
   ```

3. **`ticket.ai_suggested`**: Broadcast to admin/agent clients when copilot finishes drafting a suggested reply with confidence score and citations.
   ```json
   {
     "event": "ticket.ai_suggested",
     "data": {
       "ticketId": "VN-3842",
       "aiSuggestedReply": "Hi Rohan, order #VN-2841 is scheduled to dispatch this afternoon.",
       "aiSuggestedConfidence": 96,
       "aiGroundedSources": 2,
       "citations": [
         { "fileName": "Threadora_Shipping_and_Delivery_Policy.pdf", "pageNumber": 1, "section": "Dispatch SLA" }
       ]
     }
   }
   ```

4. **`ticket.ai_typing`**: Broadcast around autonomous agent and copilot generation runs (`typing: true` on start, `typing: false` on finish).
   ```json
   {
     "event": "ticket.ai_typing",
     "data": {
       "ticketId": "VN-3842",
       "typing": true
     }
   }
   ```

5. **`notification.urgent`**: Triggered when a critical sentiment (< 20), SLA warning/breach, or human escalation occurs (Admin/Agent only).
   ```json
   {
     "event": "notification.urgent",
     "data": {
       "id": "NOTIF-101",
       "ticketId": "VN-3840",
       "customerName": "Meera Patel",
       "severity": "critical",
       "title": "Critical Escalation: Meera Patel",
       "reason": "Customer requested human billing specialist",
       "sentimentScore": 16,
       "createdAt": "2026-11-25T00:11:00Z"
     }
   }
   ```

6. **`chat.stream_chunk` [LATER]**:
   Streaming AI tokens to the live chat interface.
   ```json
   {
     "event": "chat.stream_chunk",
     "data": {
       "ticketId": "VN-3842",
       "delta": "Your order "
     }
   }
   ```
