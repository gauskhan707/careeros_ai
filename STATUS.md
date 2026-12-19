# CareerOS AI implementation ledger

## Independent review • 15 December 2026

Baseline commit e5ecab0. The previous completion ledger is available with `git show e5ecab0:STATUS.md`. Its all-pass assessment is superseded.

- Read the master contract, repository instructions, documentation, history, configuration and initial implementation. Python 3.12.10 on Windows 11, Node 24.21.0, npm 11.19.0. No configured provider, Google or paid model credentials. No Docker executable detected.
- Original pytest suite in sandbox returned 20 passed and 2 failures. Network-enabled run returned 21 passed and one Edge startup failure. Made browser channel configurable, confined uploads and screenshots to isolated/ignored directories and verified the original full workflow with Chrome (1 passed, 6.63s).
- Original npm test passed 1 test and npm run build passed. pip-audit found no known advisory for scanned packages and skipped the local project. npm audit found 7 test-tooling advisories (3 critical, 1 high, 3 moderate). Updated happy-dom and Vitest with scripts disabled. npm audit now reports 0, Vitest 1 passed, build passed.
- Repeated original benchmark in a temporary DB with public sources only. 152 canonical / 160 evidence, 5% apparent overlap. Original metric treats unknown experience as junior and counts different records merged by title as duplicates. Investigate before interpreting.

## Discovery, matching and tooling checkpoint

- Public APIs tested with generic roles. New JobsForce regional and worldwide Freehire feeds, India-filtered Himalayas, bounded fetches and per-request ledger. The first revised run returned 233 canonical rows from 235 evidence rows. Head titles and video editor false positives prompted further changes. Fresh databases default four low-yield sources off. No paid API or Codex connection is used at runtime.
- Original offline tests passed 20/20 after the changes. SQLite migration upgrade, metadata check, downgrade one revision and re-upgrade succeeded on an isolated database. See docs/TOOLING.md for the development tools.

## Profile, application and operations checkpoint

- 32 offline tests passed, with two deprecation warnings. Verified guarded preview fixtures, revision retention, disk tamper denial, private export deletion, disabled cross-approval, profile protection and overlap parsing.
- Recovery wired into enabled scheduler startup. Briefings run on completion with an IST checkpoint and optional refreshes. Encrypted server-side profile snapshots, downloaded JSON remains private plaintext.
- Initial Chrome/axe matrix covered seven pages at two widths. Detected 141px application and 149px communication overflow plus three non-focusable scroll containers. The subsequent browser pass resolved all five issues. Semgrep CE 1.189.0 completed three local rules with 0 findings on 60 targets before integration changes.

## Independent handover · 16 December 2026

- Checkpoints c03b4ca baseline, af3c2ec tooling, 8596900 discovery and ranking, cfaa5c1 approvals and scheduling, aa66ac0 responsive workflows, 136d00e employer monitoring and operations. The final checkpoint adds score and preference editing, formatting and the audit. No remote push.
- Final Windows verification used 45 offline tests plus public discovery smoke and Chrome workflow. 47 passed with two deprecation warnings. Vitest 1 passed. TypeScript, production build, Ruff, pip check, npm audit, pip-audit and three Semgrep rules completed. See [exact scope and commands](docs/ACCEPTANCE.md).
- The final public run used 11 active adapters and 52 requests. 213 canonical rows, 86 direct confirmations, 43 screened leads and 44 unknown eligibility assessments. 9/20 focused top rows had explicit junior evidence. No metered actions. [Measurements and limits](docs/PROVIDER_AUDIT.md).
- No application, communication, OAuth connection or deployment was executed. Docker and PostgreSQL remain untested here. Google and keyed provider tests need independent authorization. No paid call path is enabled. [Requirement crosswalk](docs/INDEPENDENT_AUDIT.md).
- Next validation task is to repeat the default benchmark on a different day, verify employer-level identity for the agency cohort and compare blinded junior labels before changing ranking thresholds. Use the [operations guide](docs/OPERATIONS.md) for supervised local operation.

## Implementation Handoff Milestone 1 checkpoint · 19 December 2026

- Preserved uncommitted pre-existing `india_shortlist` feature on top of `cfb5488` while fixing critical `.env` / provider-key leakage in isolated test mode (`CAREEROS_DISABLE_DOTENV=1` across `config.py`, `conftest.py`, `test_phase5_e2e_ui.py`) and marking external smoke tests `@pytest.mark.live`.
- Implemented additive Alembic revision `c4e8a9b12f01` (`workflow_scope`, `funnel_json`, `is_lead`, `retention_mode`, `legal_eligibility_json`, `freshness_employer_score`, `strongest_evidence`, `biggest_blocker`, ledger columns on `budgets` & `request_log`, DS/ML preset fields on `preferences`); verified empty->head and seeded `214ebedb2f81`->`head`->`-1`->`head` parity on isolated SQLite DBs.
- Refactored Tavily/Brave shortlist through `orchestrator/engine.py` + atomic settlement ledger (`orchestrator/ledger.py`), fixed query-ID truncation (`viewjob?jk=001..008`) and arbitrary 8-result cap (`D03`), enforced pre-consumption funding checks + unused request release (`D04`), connected persisted public leads into matching/feed/apps (`D02`, `D05`), and isolated `india` vs `remote_worldwide` vs disabled-default `international` workflows (`D01`).
- Applied strict junior full-time DS/ML preset across matching, retrieval, feed, and briefings (`M01`), structured legal/visa/relocation axes with clause-level negation parsing (`M02`, `M03`), mandatory vs preferred skills gating (`M03`), >48h/>7d staleness cascade invalidation (`M03`), and selectable `ds_ml_preset` (30/25/20/15/10) vs `legacy_baseline` scoring (`M04`).
- Offline verification (isolated DB/env, $0 spend): `.\.venv\Scripts\ruff.exe check --no-cache backend scripts` pass; `.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q -m "not live"` -> **58 passed, 1 deselected (`live`)** including Chrome Playwright E2E; `npm test` -> **2 passed**; `npm run build` pass. Live discovery, OAuth/Gmail sync, and live ATS submissions remain unverified pending separate user authorization. Next task: implement Sections 2 (`S01`–`S10`) source inventory, international adapters (`Youth4work`, `Workable`, `Jooble`, `USAJOBS`, `Reed UK`, `Sweden JobSearch`, `Norway NAV`, multi-country `Adzuna`), employer/geo/cost rotation & coverage funnel UI.

## Implementation Handoff Section 2 checkpoint · 19 December 2026

- Implemented full Section 2 discovery inventory (`agents/discovery/inventory.py` covering S01–S05 with official docs, data rights, tested mode distinctions, safe quarantined import, 13-market starting city presets, and Haversine Mumbai radius calculation + unknown disclosure).
- Implemented and offline-verified international & specialist adapters (`agents/discovery/adapters_intl.py`): Sweden JobSearch (CC0 public API), Norway NAV (keyed public feed), Workable public GET widget (`workable_direct`), USAJOBS (with strict US-citizenship blocking), Reed UK, Jooble POST API, and multi-market Adzuna (`in,gb,de,nl,ca,au,sg`), plus Youth4work audited & documented as `manual_only`.
- Extended employer monitoring & identity checks (`agents/discovery/workers.py`): Workable/Workday board detection, Schema.org JSON-LD `JobPosting` parser, career-site tenant link verification, and ambiguous cross-city merge review (`/api/discovery/ambiguous-merges`), plus 3-channel city rotation planner (`orchestrator/planner.py`) and Coverage Funnel UI (`DiscoverySources.tsx`).
- Offline verification: `ruff check` pass, `pytest -q -m "not live and not e2e"` -> **61 passed, 2 deselected**, `Vitest` **2 passed**, `vite build` pass. Live international/keyed calls remain disabled/unverified pending user credentials & consent. Next task: Section 3/4 onboarding & application pipeline hardening (`M05`, `P01`–`P06`).

## Implementation Handoff Section 3/4 checkpoint · 19 December 2026

- Added additive Alembic revision `f3a9d7e21b04` (`Application.claims_verified`, `verification_report_json`, `manual_confirmation_source`, `SavedAnswer.expires_at`, and new `submission_attempts` table); verified empty->head->-1->head 26-table parity on isolated SQLite DBs.
- Hardened `M05` onboarding (`resume_parser.py`, `profile_service.py`, `routes_profile.py`, `ProfileOnboarding.tsx`): actionable `ScannedPdfError`, Markdown bold/bullet normalization, non-overlapping union employment months, multi-email & identity mismatch `conflict_warnings`, per-item `verified_by_user` checkboxes, and interactive 13-market city preset loader (`S07`).
- Implemented `P01`–`P06` application safety & submission architecture (`documents.py`, `connectors.py`, `engine.py`, `routes_applications.py`, `ApplicationsView.tsx`): claim-to-evidence tracking, removal explanations, unsupported skill/metric/seniority blockers, manual edit re-verification, OOXML/PDF/TXT layout/contact/Unicode/clipping verification, separated `current_ctc` vs `expected_ctc` + 90-day Q&A expiry, typed connectors (`DryRunConnector`, `ManualFallbackConnector`), full `ApprovalGate` binding (`profile_version`, `job_version`, `employer_slug`, `tenant`, `connector_key`, `submission_mode`, `cost`) + redirect host/downgrade checks, atomic single-flight lock, durable `SubmissionAttempt` ledger, `needs_verification` handling, and `/reconcile` + manual handoff checklist UI.
- Offline verification (isolated DB/env, $0 spend): `ruff check --no-cache backend scripts` pass; `pytest -B -p no:cacheprovider -q -m "not live and not e2e"` -> **66 passed, 2 deselected** (including `30/30` package readability `Q04.07`, tamper/redirect/replay blocks `Q04.08`, and `0` duplicates across `100/100` submission simulations `Q04.09`); `Vitest` **2 passed**; `vite build` pass. Live ATS submissions remain read-only/manual. Next task: Section 5 (`G01`–`G04`) OAuth PKCE, Gmail sync, 10-category classifier, and Calendar consent.
