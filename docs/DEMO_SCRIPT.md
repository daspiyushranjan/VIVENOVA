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

### 4. Dual Refund Guardrail & Policy Eligibility Check (2:00 – 3:00)
- **Window A (Customer — Eligible Pre-Dispatch, Within ₹2,500 Cap)**:
  - Type: `Actually please refund #VN-2846 of ₹1850, I don't need it now.`
  - **Expected**: `#VN-2846` is in `Confirmed` / `Paid` (not yet dispatched), so `policy_rules.py` allows `reasonCode="cancel_before_shipping"` and executes **autonomously** (`<= ₹2,500`), showing tool chip `Refunded ₹1850 · #VN-2846`.
- **Window A (Customer — Eligible Pre-Dispatch, Above ₹2,500 Cap)**:
  - Type: `Please also refund my other order #VN-2841 of ₹3450.`
  - **Expected**: `#VN-2841` is `Packed · Ships Today` / `Paid` (not yet shipped), so `cancel_before_shipping` is eligible under policy, while code cap (`> ₹2,500`) blocks auto-payout, sets status **`Pending Approval`**, alerts Priya, and tells Rohan a supervisor will review it.
- *(Optional Policy Refusal Check)*: Sign in as **Meera Patel** (`meera.p@example.com` / `customer123`) and ask for a refund on shipped order `#VN-2848` (`"Please refund #VN-2848 of ₹1,850, I changed my mind."`) → blocked deterministically by `policy_rules.py` citing `[Threadora_Order_Cancellation_Policy.pdf, p. 1]` and offering free return after delivery.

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
- **Expected**: Server re-validates balance & ownership, refunds `#VN-2841` (`Paid` → `Refunded`), marks ticket **`Resolved`** (`resolvedBy = 'human'`), and sends confirmation message to **Window A (Customer)** live.

---

## 90-Second Add-On Segment: CSAT, Analytics, Knowledge Gaps & KB Versioning

### 8. Customer 1–5 Star CSAT -> Live Analytics Update (0:00 – 0:30)
- **Window A (Customer)**: Right after ticket resolution in Step 7, click **5 stars** (`"Issue resolved — how was your support experience?"`), enter `"Fast and clear support!"`, and click **Submit Rating**.
- **Window B (Admin)**: Click the **Analytics** tab (`BarChart3` icon) in the left rail (and notice **AI resolution today** in the Inbox sidebar). Switch between **Today / Last 7 Days / Last 30 Days** — verify CSAT count/average updated live alongside 60 seeded 14-day historical tickets and CSS/SVG topic, sentiment, CSAT, and daily trend charts.

### 9. Unanswered Questions -> Auto-Resolve & PDF Versioning/Rollback (0:30 – 1:30)
- **Window A (Customer)**: Start a conversation asking an uncovered policy question: `"Do you offer eco friendly gift wrapping for birthday orders?"`.
- **Window B (Admin)**: Open the **Policies** tab:
  1. Under **"Questions we could not answer"**, see the logged question (`1×`), click **Create article**, fill the rule body (`"Threadora offers eco friendly gift wrapping for ₹99."`), and click **Add AI Knowledge Rule** → the gap resolves automatically (`0 open`).
  2. Upload any sample PDF twice (second upload slightly edited) → article card upgrades from **`v1`** to **`v2`** badge. Click **History** → click **Restore** on **`v1`** → ChromaDB re-indexes only `v1` and restores the `v1` badge live.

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
