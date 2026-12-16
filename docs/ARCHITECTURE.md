# Architecture decisions

## ADR 1 · One FastAPI application

Serve the compiled React and TypeScript dashboard and authenticated REST endpoints from a single origin. Keep Python 3.12 and SQLAlchemy 2. SQLite with foreign keys and WAL is the tested local store. PostgreSQL is an optional untested Compose target. Alembic owns schema upgrades. The 25 tables comprise the original domain records, saved answers and daily briefings, plus execution leases and an outbound request ledger. See [models](../backend/careeros/db/models.py) and [migration history](../backend/careeros/db/migrations/versions). No external workflow engine or vector service is required.

## ADR 2 · Three agents with explicit boundaries

1. Discovery receives search preferences, requests approved read endpoints, stores source evidence and employer information, normalizes titles, remote constraints and dates, and proposes additional sources for review. Only known adapters execute. Direct public boards take precedence over aggregator URLs. Stale direct verification falls back to unknown after two days and stale general observations after seven. Provider timestamps do not independently prove availability.
2. Matching loads confirmed evidence and stored postings. It checks constraints before computing sparse local TF-IDF and skills, experience, location, portfolio and alignment scores. Default weights are 30/25/20/15/10 and can be edited. Family feedback is bounded. The default feed groups eligible and stretch roles by tier, then unresolved and blocked roles separately. Overall relevance is an alternate order. The server filters, counts and paginates the feed. Eligibility is independent of score.
3. Applications prepares versioned documents, screening prompts and drafts using verified evidence. The approval service runs outside the document generator. Current files and version bindings are checked before a dry run. Manual receipts are entered by the user. Interview practice does not create an interview-stage transition. Nothing here can invoke a real submission or send.

The orchestrator reserves a unique 15-minute database lease, runs up to four providers concurrently, tracks individual network requests including retries, persists provider summaries and completion checkpoints, handles cancellation and releases its own lease. APScheduler jobs are reconstructed from persisted settings. A scheduled date key guards daily retries. Per-worker queues are in memory. One running server is recommended. The scheduler does not wake an offline host.

## ADR 3 · Keep model and provider choices reversible

Public evidence, approved tenant identifiers and deterministic tools are sufficient for the current local workflow. A schema-constrained cloud model could assist extraction after data sharing, cost and accuracy review. A local model would require independent model, license and hardware validation. No prompt can grant permissions or create approved facts. Avoid orchestrator duplication, unreviewed MCP commands and remote model dependencies. See [tools](TOOLING.md) and [provider decisions](PROVIDER_AUDIT.md).

## ADR 4 · Remaining scale limits

Provider responses, timeouts and feed page sizes are bounded. Matching still loads the corpus and recomputes similarities. Dashboard startup fetches several resources, including application history and artifact text. Active boards share adapter budgets and earlier boards can consume that budget. High-volume installations need retention controls, queued matching, application pagination, bounded watch rotation and multi-process lease renewal before scale-out.
