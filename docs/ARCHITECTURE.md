# Architecture decisions

The dashboard and scheduler share the source allowlist and city planner in `orchestrator/workflows.py`. The selection is stored on the profile, and the current batch is checkpointed on its run. Adapters prioritize qualifying rows before their per-source limit. Local city matches never grant work authorization. A separate approval covers the optional public web index search. Google connections and their encrypted continuations belong to Applications. Discovery receives neither credentials nor private inbox data.

## System & Data Flow Diagrams

```mermaid
flowchart TD
    UI["React + Vite SPA Dashboard (7 Pages, Localhost)"] -->|Session Bearer + Origin Check| API["FastAPI Modular Monolith (127.0.0.1:8000)"]
    API --> AUTH["Security Boundary (SSRF IP Pinning, Sanitizer, Fernet Crypto, ApprovalGate)"]
    API --> ORCH["Central Orchestrator (RunLease Renewal, Scoped Workflows, Atomic Ledger, 6 IST Windows)"]
    ORCH -->|India / Remote / Disabled Intl| D1["Agent 1: Discovery (Adapters, Inventory, 3-Channel Planner, JSON-LD)"]
    D1 -->|Untrusted External Data| AUTH
    AUTH -->|Canonical Normalized Roles| DB[("SQLite WAL / PostgreSQL (27 Tables, Alembic)")]
    DB --> M2["Agent 2: Eligibility & Matching (DS/ML 30/25/20/15/10 Preset, 9-Tier Geo, Negations)"]
    M2 --> DB
    DB --> A3["Agent 3: Applications (Truth-Checked DOCX/PDF/TXT, Typed Connectors, SubmissionAttempt Ledger)"]
    A3 -->|SHA-256 Bound Nonce| AUTH
    GOAUTH["First-Party Google PKCE OAuth (gmail.metadata / gmail.readonly / calendar.readonly)"] -->|Fernet Tokens + historyId| GSYNC["Header-First Gmail & Read-Only Calendar Sync (10-Class Classifier, TZ->IST)"]
    GSYNC --> DB
```

## ADR 1 · One FastAPI application

Serve the compiled React and TypeScript dashboard and authenticated REST endpoints from a single origin. Python 3.12 and SQLAlchemy 2 support SQLite with foreign keys and WAL locally and PostgreSQL on a hosted service. Alembic upgrades the [30 tables](../backend/careeros/db/models.py) to [9c33c49b16c2](../backend/careeros/db/migrations/versions). The local PostgreSQL check exercises production settings independently of Compose.

In production with PostgreSQL, new uploads, document edits, generated exports and restored documents get an encrypted copy within their owning transaction. Database foreign keys cascade deletion. A missing file can be read from this copy. A changed file, symlink, invalid location, wrong encryption key or checksum mismatch blocks use. PostgreSQL holds city overrides per profile and feature settings per workspace. SQLite keeps its existing local file layout. There is no automatic replication between installations.

## ADR 2 · Three agents with explicit boundaries

1. Discovery separates dedicated **India Discovery**, **Worldwide Remote**, **India Shortlist**, and disabled-default **International Discovery** workflows via [engine.py](../backend/careeros/orchestrator/engine.py) and [planner.py](../backend/careeros/orchestrator/planner.py). Only known adapters execute (`adapters.py`, `adapters_intl.py`, `india_shortlist.py`), keeping `Manual only` boards non-scraped while retaining query IDs (`?jk=`, `jobId`, `gh_jid`). Stale direct verification falls back to `unknown` after 48 hours and stale general observations after 7 days (`refresh_expiry` cascades across `EligibilityAssessment`, `MatchAssessment`, and `DailyBriefing`). Shared atomic `Budget` and `RequestLog` reservations settle actual vs skipped/failed requests before consuming metered approvals.
2. Matching enforces hard eligibility requirements before computing scores (`ds_ml_preset` `30/25/20/15/10` with portfolio `20%`, alignment `15%`, freshness/employer `10%`, alongside selectable `legacy_baseline`). Default target is junior full-time **Data Scientist** and **ML Engineer** (excluding analyst, BI, MIS, reporting, internships, contract, part-time, and senior roles unless configured). Legal eligibility separates India eligibility, payroll entity, residency, timezone, relocation, and visa sponsorship with clause-level negation checks (`no visa sponsorship`, etc.) while preserving the exact **9-tier geo order**.
3. Applications validates claims strictly against confirmed `Profile` and `verified_by_user=True` `SkillEvidence` before exporting verified DOCX, PDF, and UTF-8 `.txt` files (`documents.py`). `ApprovalGate` binds `application_id`, `profile_version`, `job_version`, `employer_slug`, `requisition`, `tenant`, `connector_key`, `submission_mode`, `estimated_cost_usd`, artifact hashes, screening answers, and nonce. `execute_submission` acquires an atomic single-flight lock (`submitting`) and persists every attempt in `submission_attempts`, halting automatic retries on `needs_verification`/`failed_uncertain`. First-party desktop Google PKCE OAuth (`google_oauth.py`), header-first incremental Gmail sync (`gmail_sync.py`), 10-category email classification (`email_classifier.py`), and separate read-only Calendar sync with explicit Asia/Kolkata IST display enforce zero write scopes. Switchable feature flags (`F01` Decision Brief, `F02` Learning Loop, `F03` Traceable Interview Brief) default `False`.

The orchestrator reserves a unique 15-minute database lease, runs up to four providers concurrently, tracks individual network requests including retries, persists provider summaries and completion checkpoints, handles cancellation and releases its own lease. APScheduler jobs are reconstructed from persisted settings. A scheduled date key guards daily retries. Per-worker queues are in memory. One running server is recommended. The scheduler does not wake an offline host.

## ADR 3 · Keep model and provider choices reversible

Public evidence, approved tenant identifiers and deterministic tools are sufficient for the current local workflow. A schema-constrained cloud model could assist extraction after data sharing, cost and accuracy review. A local model would require independent model, license and hardware validation. No prompt can grant permissions or create approved facts. Avoid orchestrator duplication, unreviewed MCP commands and remote model dependencies. See [tools](TOOLING.md) and [provider decisions](PROVIDER_AUDIT.md).

## ADR 4 · Remaining scale limits

Provider responses, timeouts and feed page sizes are bounded. Matching still loads the corpus and recomputes similarities. Dashboard startup fetches several resources, including application history and artifact text. Active boards share adapter budgets and earlier boards can consume that budget. High-volume installations need retention controls, queued matching, application pagination, bounded watch rotation and multi-process lease renewal before scale-out.
