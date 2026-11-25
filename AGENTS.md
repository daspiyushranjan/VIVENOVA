# Agent Guidelines & Development Rules for DeskPilot

These rules are strictly binding for all engineering agents and developers working across every loop of the DeskPilot hackathon build.

---

## 1. Golden Rules of Development

1. **Never Rewrite the Frontend from Scratch**
   - The UI in `/Frontend` was generated in Google AI Studio, looks great, and is already tuned.
   - Do not redesign or replace it. Only modify it to replace mocked data or Express references with real API calls.
   - Preserve visual styling, Tailwind classes, layouts, and animations.

2. **API Contract is the Source of Truth**
   - `/docs/API_CONTRACT.md` dictates the exact shapes of endpoints, parameters, and payloads.
   - If a backend or frontend change is required, update `/docs/API_CONTRACT.md` first with a short reason, then write code.

3. **Zero Secrets in Code**
   - Never commit API keys, JWT secrets, or connection strings into source code.
   - Always load sensitive values from environment variables via `.env`.
   - Always keep `.env.example` in sync with all required configuration variables.

4. **Definition of Done per Loop**
   - Every loop must end with:
     - Automated backend tests executed and passing green.
     - Both backend and frontend running cleanly end-to-end.
     - `PROGRESS.md` updated with completed items, verified checks, and known issues.
     - A git commit referencing the loop (e.g. `loop 1: foundation`).

5. **Pragmatism & Speed Over Enterprise Complexity**
   - We have a total budget of 4 hours.
   - Prefer simple, reliable, working code over complex microservice patterns or premature enterprise abstractions.
   - Keep models clean, use SQLite with SQLAlchemy, and keep business logic readable.

6. **Language & Multilingual Intelligence**
   - Support for English and Hinglish (colloquial Hindi-English mix, e.g. "Order kab deliver hoga?", "Mera payment kat gaya par confirmation nahi mila") is a core product requirement.
   - Ensure system prompts and classification models understand and respond naturally in Hinglish when addressed in Hinglish.

7. **Knowledge Grounding & Citations**
   - AI answers must never hallucinate store policies or refund guarantees.
   - Policy answers must cite specific document names and clauses extracted from knowledge base PDFs.
