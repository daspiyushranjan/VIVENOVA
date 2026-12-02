# DeskPilot Data Models & Schemas

This document defines the relational database tables, columns, relations, and enums for SQLite (via SQLAlchemy) to power the FastAPI backend and match the DeskPilot frontend schemas.

---

## 1. Enums

### 1.1 UserRole
- `admin`: Full system control (policies, settings, triage, inbox).
- `agent`: Support desk agent (inbox, suggested replies, human takeover).
- `customer`: Storefront end-user.

### 1.2 TicketPriority
- `P1`: Urgent (SLA: 30 minutes to 1 hour, triggers red banner).
- `P2`: High / Urgent (SLA: 2 hours to 4 hours).
- `P3`: Normal (SLA: 12 hours to 24 hours).

### 1.3 TicketStatus
- `Open`: Newly created or awaiting agent/AI response.
- `AI Handled`: Handled automatically by DeskPilot Gemini agent.
- `Human Requested`: Customer explicitly asked for human takeover or AI escalated.
- `Pending Approval`: AI generated an action (e.g. high-value refund) awaiting agent approval.
- `Resolved`: Conversation completed and closed.

### 1.4 SentimentLabel
- `Critical`: Highly distressed or urgent billing issue (score 0–29).
- `Frustrated`: Annoyed or experiencing delays (score 30–49).
- `Neutral`: Standard transactional inquiry (score 50–74).
- `Satisfied`: Content, polite, or resolved (score 75–100).

### 1.5 MessageAuthorRole
- `customer`: Message sent by the storefront customer.
- `gemini_agent`: Message generated autonomously by AI agent.
- `admin`: Message drafted or sent by a human agent / admin.

### 1.6 KnowledgeCategory
- `Orders & Shipping`
- `Returns & Exchanges`
- `Payments & Refunds`
- `Escalation`
- `General Policy`

---

## 2. Relational Schema & Tables

### 2.1 Table: `users`
Accounts for system login and authentication.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | VARCHAR(64) | PRIMARY KEY | e.g. `USR-ADMIN-1`, `USR-CUS-101` |
| `name` | VARCHAR(128) | NOT NULL | Display name (e.g. "Priya S.", "Rohan Mehta") |
| `email` | VARCHAR(255) | UNIQUE, NOT NULL, INDEX | Login email |
| `password_hash` | VARCHAR(255) | NOT NULL | Hashed password (via bcrypt / passlib) |
| `role` | VARCHAR(32) | NOT NULL | `'admin'`, `'agent'`, `'customer'` |
| `customer_id` | VARCHAR(64) | FOREIGN KEY (`customers.id`), NULLABLE | Linked customer profile if role is customer |
| `created_at` | DATETIME | NOT NULL | ISO timestamp |

---

### 2.2 Table: `customers`
Customer profiles, segments, and lifetime value tracking.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | VARCHAR(64) | PRIMARY KEY | e.g. `CUS-101` |
| `name` | VARCHAR(128) | NOT NULL | Full name |
| `email` | VARCHAR(255) | UNIQUE, NOT NULL, INDEX | Customer email |
| `segment` | VARCHAR(32) | DEFAULT 'New' | `'VIP'`, `'Returning'`, `'New'` |
| `orders_count` | INTEGER | DEFAULT 0 | Count of total placed orders |
| `lifetime_value_inr` | INTEGER | DEFAULT 0 | Sum of total spend in INR |
| `last_order_label` | VARCHAR(64) | DEFAULT 'None' | Relative string e.g. "Yesterday" |
| `address` | TEXT | NULLABLE | Shipping address |
| `created_at` | DATETIME | NOT NULL | Timestamp created |

---

### 2.3 Table: `tickets` (Conversations)
Primary support ticket entity holding conversation state, triage, SLA, and routing.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | VARCHAR(64) | PRIMARY KEY | e.g. `VN-3842` |
| `subject` | VARCHAR(255) | NOT NULL | Ticket title / subject |
| `topic` | VARCHAR(128) | NOT NULL | Category e.g. "Order status", "Billing & Refunds" |
| `order_id` | VARCHAR(64) | NULLABLE, INDEX | Associated order code e.g. `#VN-2841` |
| `customer_id` | VARCHAR(64) | FOREIGN KEY (`customers.id`), NOT NULL | Customer ID |
| `customer_name` | VARCHAR(128) | NOT NULL | Snapshot of customer name |
| `customer_email` | VARCHAR(255) | NOT NULL, INDEX | Snapshot of customer email |
| `priority` | VARCHAR(16) | NOT NULL, DEFAULT 'P3' | `'P1'`, `'P2'`, `'P3'` |
| `priority_label` | VARCHAR(32) | NOT NULL, DEFAULT 'Normal' | `'Urgent'`, `'High'`, `'Normal'` |
| `status` | VARCHAR(32) | NOT NULL, DEFAULT 'Open' | `'Open'`, `'AI Handled'`, `'Human Requested'`, `'Pending Approval'`, `'Resolved'` |
| `sla_due_at` | DATETIME | NOT NULL | Calculated SLA target time (used to dynamically compute `sla_due_label` in responses) |
| `assigned_to` | VARCHAR(128) | NOT NULL, DEFAULT 'Priya S.' | Assigned agent or "DeskPilot AI" |
| `topic_locked` | BOOLEAN | DEFAULT FALSE | Locked against automatic triage overwrite on manual agent change |
| `priority_locked` | BOOLEAN | DEFAULT FALSE | Locked against automatic triage overwrite on manual agent change |
| `triage_summary` | TEXT | NULLABLE | One-line AI triage summary |
| `sla_warning_sent` | BOOLEAN | DEFAULT FALSE | Dedupes 80% SLA warning notification |
| `sla_breached_sent`| BOOLEAN | DEFAULT FALSE | Dedupes 100% SLA breach notification |
| `sentiment_score` | INTEGER | NULLABLE | 0 to 100 emotional distress score |
| `sentiment_label` | VARCHAR(32) | NULLABLE | `'Critical'`, `'Frustrated'`, `'Neutral'`, `'Satisfied'` |
| `sentiment_reason` | TEXT | NULLABLE | AI reason for assigned sentiment score |
| `human_requested` | BOOLEAN | DEFAULT FALSE | Flag when customer or AI requested human |
| `human_requested_reason` | TEXT | NULLABLE | Reason customer escalated |
| `ai_paused_for_human` | BOOLEAN | DEFAULT FALSE | Pauses automated responses for human takeover |
| `ai_suggested_reply` | TEXT | NULLABLE | AI drafted reply waiting for approval |
| `ai_suggested_confidence` | INTEGER | NULLABLE | Confidence percentage (0–100) |
| `ai_grounded_sources` | INTEGER | DEFAULT 0 | Count of policy citations used in draft |
| `pending_approval_json` | TEXT | NULLABLE | JSON encoded action if pending approval |
| `created_at` | DATETIME | NOT NULL | Creation timestamp |
| `updated_at` | DATETIME | NOT NULL | Last activity timestamp |

---

### 2.4 Table: `messages`
Individual chat messages within a ticket thread.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | VARCHAR(64) | PRIMARY KEY | e.g. `MSG-3842-1` |
| `ticket_id` | VARCHAR(64) | FOREIGN KEY (`tickets.id`), NOT NULL, INDEX | Owning ticket |
| `role` | VARCHAR(32) | NOT NULL | `'customer'`, `'gemini_agent'`, `'admin'` |
| `author_name` | VARCHAR(128) | NOT NULL | Display name (e.g. "Rohan", "DeskPilot AI", "Priya S.") |
| `body` | TEXT | NOT NULL | Content in English or Hinglish |
| `tool_chips_json` | TEXT | NULLABLE | JSON array of `{ toolName, label }` chips |
| `created_at` | DATETIME | NOT NULL | Timestamp sent |

---

### 2.5 Table: `agent_traces`
Execution audit trail of agent tools and reasoning steps.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | VARCHAR(64) | PRIMARY KEY | e.g. `TRC-3842-1` |
| `ticket_id` | VARCHAR(64) | FOREIGN KEY (`tickets.id`), NOT NULL, INDEX | Associated ticket |
| `step_number` | INTEGER | NOT NULL | Sequential step index (1, 2, ...) |
| `tool_name` | VARCHAR(128) | NOT NULL | Name of tool called (e.g. `lookup_order`) |
| `arguments_json` | TEXT | NOT NULL | JSON stringified input arguments |
| `result_json` | TEXT | NOT NULL | JSON stringified output result |
| `status` | VARCHAR(32) | NOT NULL | `'completed'`, `'blocked'`, `'failed'` |
| `duration_ms` | INTEGER | DEFAULT 0 | Execution latency in milliseconds |
| `timestamp` | DATETIME | NOT NULL | Execution timestamp |

---

### 2.6 Table: `knowledge_articles` & `citations`
Stores extracted policy text, uploaded PDF references, and chunk citations.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | VARCHAR(64) | PRIMARY KEY | e.g. `KB-01` |
| `title` | VARCHAR(255) | NOT NULL | Article title |
| `category` | VARCHAR(64) | NOT NULL | `KnowledgeCategory` enum |
| `summary` | TEXT | NOT NULL | Concise rule summary |
| `content` | TEXT | NOT NULL | Full markdown / text content |
| `source_type` | VARCHAR(32) | DEFAULT 'manual' | `'manual'` or `'pdf'` |
| `pdf_file_name` | VARCHAR(255) | NULLABLE | Stored file name |
| `pdf_stored_path`| VARCHAR(255) | NULLABLE | Relative path on disk (e.g. `data/policies/return.pdf`) |
| `pdf_size_bytes` | INTEGER | NULLABLE | File size in bytes |
| `updated_at` | DATETIME | NOT NULL | Last updated |

---

### 2.7 Table: `company_policies`
Customer-facing business guidelines visible on the storefront.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | VARCHAR(64) | PRIMARY KEY | e.g. `POL-01` |
| `title` | VARCHAR(255) | NOT NULL | Policy title (e.g. "Delivery Timelines") |
| `summary` | TEXT | NOT NULL | Short summary |
| `content` | TEXT | NOT NULL | Body text |
| `enabled_for_automation` | BOOLEAN | DEFAULT TRUE | Whether agent checks this policy |
| `updated_at` | DATETIME | NOT NULL | Timestamp |

---

### 2.8 Table: `orders` & `order_items`
E-commerce context enabling realistic D2C order resolution.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | VARCHAR(64) | PRIMARY KEY | e.g. `#VN-2841` |
| `customer_id` | VARCHAR(64) | FOREIGN KEY (`customers.id`), NOT NULL | Customer who placed order |
| `customer_email`| VARCHAR(255) | NOT NULL | Customer email |
| `customer_name` | VARCHAR(128) | NOT NULL | Customer name |
| `total_inr` | INTEGER | NOT NULL | Total value in INR |
| `payment_status`| VARCHAR(64) | NOT NULL | `'Paid'`, `'Duplicate Charge'`, `'Payment Deducted (Pending Sync)'`, `'Refunded'` |
| `order_status` | VARCHAR(64) | NOT NULL | `'Payment Pending'`, `'Confirmed'`, `'Packed · Ships Today'`, `'Shipped'`, `'Delivered'`, `'Refunded'` |
| `tracking_code` | VARCHAR(64) | NULLABLE | e.g. `BD-8829104-IN` |
| `refunded_inr` | INTEGER | NULLABLE | Amount refunded in INR |
| `refund_reason` | TEXT | NULLABLE | Reason if refunded |
| `placed_at` | DATETIME | NOT NULL | Order placed timestamp |
| `items_json` | TEXT | NOT NULL | JSON array of `OrderItem` objects |

---

### 2.9 Table: `admin_notifications`
Urgent operational alerts for human specialists.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | VARCHAR(64) | PRIMARY KEY | e.g. `NOTIF-1` |
| `ticket_id` | VARCHAR(64) | FOREIGN KEY (`tickets.id`), NOT NULL | Related ticket |
| `customer_name` | VARCHAR(128) | NOT NULL | Customer name |
| `severity` | VARCHAR(32) | NOT NULL | `'critical'`, `'urgent'` |
| `title` | VARCHAR(255) | NOT NULL | Alert title |
| `reason` | TEXT | NOT NULL | Escalation reason |
| `sentiment_score`| INTEGER | NULLABLE | Triggering sentiment score |
| `read` | BOOLEAN | DEFAULT FALSE | Read state |
| `created_at` | DATETIME | NOT NULL | Notification timestamp |

---

### 2.10 Table: `agent_policy_config`
System-wide automation thresholds and prompt parameters.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | INTEGER | PRIMARY KEY (singleton row) | Value is 1 |
| `auto_deploy_enabled` | BOOLEAN | DEFAULT TRUE | Auto reply vs review mode |
| `auto_refund_limit_inr`| INTEGER | DEFAULT 2500 | Max ₹ for autonomous refund |
| `thinking_level` | VARCHAR(16) | DEFAULT 'HIGH' | `'LOW'`, `'MEDIUM'`, `'HIGH'` |
| `brand_voice` | TEXT | NOT NULL | Tone of voice and language prompt |
| `escalation_rules` | TEXT | NOT NULL | Rules defining when to route to human |

---

### 2.11 Table: `products`
Storefront product catalog items.

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | VARCHAR(64) | PRIMARY KEY | e.g. `PRD-101` |
| `sku` | VARCHAR(64) | NOT NULL | e.g. `VL-MKN-01` |
| `name` | VARCHAR(128) | NOT NULL | e.g. "Charcoal Merino Crewneck" |
| `category` | VARCHAR(64) | NOT NULL | `'Knitwear'`, `'Shirts'`, `'Outerwear'`, `'Accessories'` |
| `price_inr` | INTEGER | NOT NULL | Unit price in INR |
| `description` | TEXT | NOT NULL | Product details |
| `fabric` | VARCHAR(128) | NOT NULL | Fabric info |
| `sizes_json` | TEXT | NOT NULL | JSON array of available sizes `["S", "M", "L", "XL"]` |
| `image_url` | VARCHAR(255) | NOT NULL | Image path |
| `in_stock` | BOOLEAN | DEFAULT TRUE | Inventory status |

---

### 2.12 Table: `ticket_events`
Audit trail of lifecycle and operational transitions on tickets (Loop 4).

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | VARCHAR(64) | PRIMARY KEY | e.g. `EVT-3842-1` |
| `ticket_id` | VARCHAR(64) | FOREIGN KEY (`tickets.id`), NOT NULL, INDEX | Owning ticket |
| `event_type` | VARCHAR(32) | NOT NULL | `'created'`, `'triaged'`, `'routed'`, `'escalated'`, `'takeover'`, `'handback'`, `'sla_warning'`, `'sla_breached'`, `'resolved'` |
| `reason` | TEXT | NULLABLE | Contextual explanation of transition |
| `actor` | VARCHAR(128) | NOT NULL, DEFAULT 'system' | Transition trigger (`'system'`, `'gemini'`, `'agent'`) |
| `created_at` | DATETIME | NOT NULL | Event timestamp |

