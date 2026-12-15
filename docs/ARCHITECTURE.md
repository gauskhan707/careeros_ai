# CareerOS AI — Architecture & Design Decisions

## 1. Architectural Overview

CareerOS AI is built as a **single deployable modular monolith** written in Python 3.12 (FastAPI + SQLAlchemy 2 + Alembic + APScheduler) with a React + TypeScript + Vite SPA frontend. A single canonical database (`SQLite` by default for zero-setup Windows/local usage, `PostgreSQL` supported via `CAREEROS_DATABASE_URL`) stores all state, evidence, approvals, and audit trails.

```
+-------------------------------------------------------------------------+
|                       React + TypeScript Dashboard                      |
|  Briefing | Feed (9-Tier Geo) | Profile | Pipeline | Approvals | Ops    |
+------------------------------------+------------------------------------+
                                     | REST + JSON (Auth & CSRF/Token Gate)
+------------------------------------v------------------------------------+
|                      FastAPI API + Security Middleware                  |
|  Secret Redaction | Input Validation | Deterministic Approval Auth Gate |
+------------------------------------+------------------------------------+
                                     |
+------------------------------------v------------------------------------+
|                        Central Orchestrator                             |
|  Task Leases | Checkpoints | Retries | Partial-Failure Handling | Kill  |
|  Switch | Per-Provider Budgets | Daily Scheduler (IST 06:00 / 08:00)    |
+-------+----------------------------+---------------------------+--------+
        |                            |                           |
+-------v--------+          +--------v-------+          +--------v--------+
|    Agent 1     |          |    Agent 2     |          |    Agent 3      |
| Global         |          | Career         |          | Application &   |
| Discovery &    |          | Intelligence & |          | Career          |
| Deep Research  |          | Matching       |          | Management      |
+-------+--------+          +--------+-------+          +--------+--------+
        |                            |                           |
  8 Workers:                  Deterministic +              Truth-Guarded Prep:
  1. India Portals            Semantic Pipeline:           - Tailored MD/DOCX/PDF
  2. Intl Portals             1. Mandatory Hard Checks     - Master Diff & Provenance
  3. India-Eligible Remote    2. Remote/Geo Classification - Saved Answers + Unknowns
  4. Direct ATS Feeds         3. Heuristic Subscores:      - Dry-Run Default
  5. Startup/Employer Intel      Skills (30%)              - Cryptographic Approval
  6. Public-Web Deep Research    Experience (25%)            Payload Binding
  7. New-Source Discovery        Location (20%)            - Idempotent Submission
     (Quarantine-First!)         Portfolio (15%)             & Receipt Tracking
  8. Verification &              Alignment (10%)           - Interview & Comms Hub
     Normalization            4. Evidence Citations & Gaps
```

---

## 2. Key Architecture Decision Records (ADRs)

### ADR-001: Modular Monolith with Deterministic State-Machine Orchestrator (Over Multi-Process Microservices / Mandatory LangGraph)
- **Context:** The specification prefers a single deployable modular monolith for personal use and explicitly directs: *"Do not create unnecessary LLM agents for deterministic tasks... LangGraph OR OpenAI Agents SDK if justified by the workflow (not both by default)... Do not depend on an active Codex session at runtime."*
- **Decision:** Implement an explicit Python state-machine **Central Orchestrator** backed by database `TaskRun` leases, checkpoints, budgets, and cancellation flags, paired with a **provider-agnostic `LLMGateway`** (supporting `none` deterministic fallback, `openai`, `anthropic`, `gemini`, and local `ollama`).
- **Rationale:** Works 100% deterministically with zero paid LLM keys out of the box, supports swapping in any LLM model later for richer cover-letter phrasing or deep research synthesis, keeps latency/cost predictable, and runs natively on Windows without Redis/RabbitMQ.

### ADR-002: SQLite Zero-Config Default with PostgreSQL & Alembic Compatibility
- **Context:** Local `postgresql-x64-18` exists on the dev machine, while Docker is absent; beginners need one-command local startup without provisioning DB passwords.
- **Decision:** Use SQLAlchemy 2.0 ORM + Alembic migrations targeting `sqlite:///./data/careeros.db` by default, while supporting `postgresql+psycopg://...` via `CAREEROS_DATABASE_URL` and providing `Dockerfile` + `docker-compose.yml`.
- **Rationale:** Zero friction for local testing and restart persistence; straightforward promotion to PostgreSQL for hosted deployments.

### ADR-003: Exact 9-Tier India-First Geography Model & Strict Eligibility Separation
- **Context:** Naive job boards conflate "Remote" with "Remote from India", and mix relevance scores with location priority.
- **Decision:** Every `JobCanonical` is deterministically classified into `geo_tier` (`1` through `9`) and `remote_scope` (`india_remote`, `global_remote_india_eligible`, `country_restricted`, `timezone_restricted`, `unknown`, `not_remote`). Mandatory eligibility (`eligible`, `potentially_eligible`, `unknown`, `ineligible`) is evaluated BEFORE heuristic scoring and can NEVER be overridden by a high match score.
- **Default Geographic Tiers:**
  1. Remote India
  2. International remote explicitly accepting India
  3. Mumbai (incl. Navi Mumbai & Thane, configurable radius)
  4. Pune
  5. Hyderabad
  6. Bangalore / Bengaluru
  7. Delhi NCR (Delhi, Gurugram/Gurgaon, Noida, Faridabad, Ghaziabad)
  8. Other Indian cities
  9. International relocation & visa-sponsored opportunities

### ADR-004: Local TF-IDF + Career-Ontology Vector Matching (Zero Heavy Model Downloads)
- **Context:** Semantic matching helps catch synonyms (e.g., "GenAI Engineer" vs "LLM / RAG Engineer"), while paid embedding APIs are unavailable without user keys.
- **Decision:** Implement a fast NumPy-backed TF-IDF + curated AI/ML/Data role-and-skill ontology cosine similarity component combined with deterministic skill overlap, experience-band alignment, and portfolio evidence matching, plus optional external embedding provider support.

### ADR-005: Cryptographic Approval Binding & Dry-Run Default
- **Context:** Autonomous agents can be exposed to prompt injection inside untrusted job descriptions or emails.
- **Decision:** A deterministic `ApprovalGate` service (completely outside agent logic) enforces human authorization before any external submission, outreach send, calendar write, paid source activation, or quarantined source promotion. Every `Approval` computes a SHA-256 `payload_hash` over `(application_id, destination_url, artifact_hashes, screening_answers, dry_run)` with expiration and single-use nonce consumption. Any post-approval edit invalidates the approval automatically.

---

## 3. Canonical Data Model (23 Core Tables)

All 21 required domain entities plus `SavedAnswer` and `DailyBriefing`:
`profiles`, `preferences`, `resume_versions`, `skill_evidence`, `employers`, `sources`, `provider_runs`, `jobs_raw`, `jobs_canonical`, `job_source_evidence`, `eligibility_assessments`, `match_assessments`, `applications`, `approvals`, `artifacts`, `communications`, `interviews`, `task_runs`, `audit_events`, `feedback`, `budgets`, `saved_answers`, `daily_briefings`.
