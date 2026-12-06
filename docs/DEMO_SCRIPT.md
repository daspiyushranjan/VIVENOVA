# DeskPilot 5-Minute Live Demo Script

Use **two separate browser contexts** (e.g., normal Chrome window for Customer + Incognito Chrome window for Admin) on **http://localhost:3000** so each holds its own JWT session and WebSocket connection.

Before starting:
```bash
npm run demo:reset
npm run dev
```

---

## Step-by-Step Click & Message Script

### 1. Sign In (0:00 – 0:30)
- **Window A (Customer)**: Click **Sign In** → select **Rohan Mehta** (`rohan.m@example.com` / `customer123`) → scroll to **Customer Support** and click **Start New Conversation**.
- **Window B (Admin)**: Click **Sign In** → select **Priya S.** (`priya.s@threadora.in` / `admin123`) → verify **DeskPilot Inbox** loads.

### 2. Ambiguous Payment Issue -> AI Clarifies (0:30 – 1:15)
- **Window A (Customer)**:
  - Subject: `Payment issue`
  - Message: `hi my payment failed but money got deducted`
  - Click **Send Message**.
- **Expected**: DeskPilot AI detects Rohan has 2 orders (`#VN-2841` ₹3,450 and `#VN-2846` ₹1,850) and asks **which order** he is referring to, listing both options.
- **Window B (Admin)**: The new ticket appears in Priya's Inbox automatically within ~1–2 seconds without refreshing.

### 3. Hinglish Order Confirmation -> AI Syncs Payment & Cites Policy (1:15 – 2:00)
- **Window A (Customer)**:
  - Type: `#VN-2846 pe paisa kat gaya but order pending dikha raha`
  - Click **Send**.
- **Expected**:
  - DeskPilot AI runs `lookup_order` + `sync_pending_payment` + `search_store_policy`.
  - `#VN-2846` transitions from `Payment Deducted (Pending Sync)` → `Paid` / `Confirmed`.
  - AI replies naturally in **Romanized Hinglish** citing the policy PDF (tool chips visible under reply).

### 4. Dual Refund Guardrail: Within Limit vs. Over Limit (2:00 – 3:00)
- **Window A (Customer — Within ₹2,500 Cap)**:
  - Type: `Actually please refund #VN-2846 of ₹1850, I don't need it now.`
  - **Expected**: Refund executes **autonomously** (`<= ₹2,500`), tool chip shows `Refunded ₹1850 · #VN-2846`.
- **Window A (Customer — Above ₹2,500 Cap)**:
  - Type: `Please also refund my other order #VN-2841 of ₹3450.`
  - **Expected**: Code guardrail blocks auto-payout (`> ₹2,500`), sets ticket status to **`Pending Approval`**, creates an **`AdminNotification`**, and tells Rohan a supervisor will review it.

### 5. Human Escalation & Notification Bell (3:00 – 3:30)
- **Window A (Customer)**: Click **"Not satisfied? Ask for human assistance"** (or type `Mujhe human specialist se baat karni hai`).
- **Expected**:
  - Ticket escalates to **`Human Requested`**, **`P1 · Urgent`**, `aiPausedForHuman = true`.
  - **Window B (Admin)**: Notification Bell lights up red and increments unread count live; red urgent banner appears.

### 6. Agent Console: Triage, Takeover, Copilot Edit & Send (3:30 – 4:30)
- **Window B (Admin)**:
  - Select Rohan's ticket. Point out **P1 Urgent**, **Critical Sentiment score**, **SLA countdown timer**, and **Gemini Tool Trace**.
  - Click **Take over** (or verify paused state) and inspect the right-hand **AI SUGGESTED REPLY** card (`READY`, confidence %, grounded sources count).
  - Click **Edit**, tweak the text (e.g., `"Hi Rohan, Priya here — I've reviewed your case and am approving your refund right now."`), and click **Approve & send**.
- **Expected**: **Window A (Customer)** receives Priya's edited message immediately with author **`Priya S.`** and zero page refresh.

### 7. Approve Pending High-Value Refund (4:30 – 5:00)
- **Window B (Admin)**: In the right-hand **REFUND APPROVAL REQUIRED** card (`₹3,450` for `#VN-2841`), click **Approve refund**.
- **Expected**: Server re-validates balance & ownership, refunds `#VN-2841` (`Paid` → `Refunded`), marks ticket **`Resolved`**, and sends confirmation message to **Window A (Customer)** live.

---

## If Something Goes Wrong

1. **Quick DB Reset (Re-runnable Unlimited Times)**:
   - Click the **Reset Demo Data** icon (bottom-left rail in Admin Console), **or** run:
     ```bash
     npm run demo:reset
     ```
2. **Backend / Frontend Unresponsive**:
   - Press `Ctrl+C` in the terminal and restart:
     ```bash
     npm run dev
     ```
   - Check system health at **http://localhost:8000/api/health**.
3. **Gemini Rate Limit (429) or Network Hiccup**:
   - **What happens in the app**: DeskPilot automatically retries with backoff; if still unreachable, it posts a polite holding message to the customer and escalates to Priya S. (`Human Requested`) without crashing.
   - **What to say**: *"Notice DeskPilot's resilience guardrail: when the upstream LLM hits a quota limit, it never drops the customer — it routes the conversation cleanly to a human specialist with full context."*
