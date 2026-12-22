# Independent hosted release review · 21 December 2026

## Authenticated follow-up · 22 December

After deployment of `18fc375`, the authenticated jobs-only view loaded and the India and global remote search completed normally. Ten free feeds checked 81 listings, saved 16 new records and recognized 65 duplicates. Nine feeds returned records. We Work Remotely completed empty. The ledger showed 41 of 100 free requests used and $0 spent. Lever recovered from its earlier timeout. This measures one run and counts source feeds, including two Freehire queries, rather than distinct websites.

The initial nine full-time DS/ML results included a US-only hiring discussion. The follow-up filter excludes community leads and country-blocked remote roles before counting and pagination. International relocation requires sponsorship evidence or a relocation mention with no known sponsorship conflict. The board distinguishes these cases. Experience can still be unknown. A saved record does not establish that the employer will accept a particular application.

The previous release loaded all seven dashboard pages on Render. A live free search saved 76 records from ten feeds. Lever had partial coverage and one feed returned zero postings. A subsequent HTTP 500 reproduced locally on an ineligible DS/ML posting. The summary referenced a nonexistent model field. The regression test now verifies the saved summary and response agree. The original 76 are total listings across sources before filtering and personal review.

The new jobs-only configuration requires authentication and limits API routes to public discovery, status and the job feed. It serves no sample jobs, individual eligibility results or personal fit scores. Unverified remote eligibility is shown separately. The Windows app retains the full workflow. Concurrent first visits now initialize the source directory idempotently. Browser checks assert no failed dashboard requests and no error banner in the tested public views.

Final local checks passed 118 offline tests, one free live-provider smoke test, 15 frontend tests and the isolated PostgreSQL 18 run. Browser coverage includes locked, personal and jobs-only views on desktop and mobile. No hosted Google connection, résumé upload or automated applications were used.

## Original release

This is the release comparison against the [original crosswalk](INDEPENDENT_AUDIT.md), [acceptance evidence](ACCEPTANCE.md) and [historical provider benchmark](PROVIDER_AUDIT.md). The starting GitHub revision was `ca46b64`. The public Render page woke and loaded, but displayed a dashboard with setup warnings and an invalid-token error before sign-in. Server-side authentication was working. A successful page load alone gave no evidence of database or scheduler health.

## Master plan comparison

| Requirement | Finding and release evidence | Limits |
| --- | --- | --- |
| 1 · Local operation and change control | Existing monolith preserved. Desktop startup task checked. Git checkpoints separate sign-in, persistence and handover. | Docker unavailable locally. |
| 2 · Profile, geography, experience | Existing nine tiers, explicit India evidence and separation of projects from employment retained. City overrides now survive PostgreSQL service replacement. | Extracted facts require review. A fresh hosted workspace has no access to local records. |
| 3 · Discovery | Free public feed smoke passed. The daily run recorded 14 successful provider statuses, 112 fetched, 24 new and 88 merged. | Counts measure listings. They do not establish a personal match or a verified application link. |
| 3 · Matching | Junior DS/ML presets, strict experience, six-month fixture, stretching, remote restrictions, exclusions and explanations exercised in the offline suite. | Missing employment terms, visas and geography require verification. |
| 3 · Applications | PostgreSQL shortlist, package preparation, altered file rejection and original-byte recovery tested. Desktop browser exercised preparation and approval workflow. | No live application, email, calendar action or paid call. |
| 3 · Orchestration | Reproduced PostgreSQL failure when releasing unused budget. Portable SQL fix verified against PostgreSQL 18 and SQLite. Daily search and briefing observed on Windows. | Service sleep prevents guaranteed execution on the free web plan. No simulated keep-alive. |
| 4 · Provider decisions | See the [provider register](PROVIDER_AUDIT.md). The limited replay returned 52 canonical records from three contributing adapters. | Ten-request ceiling prevented complete coverage. Paid and credential-based comparisons remain unmeasured. |
| 5 · Search quality | Deduplication, freshness, conflicting evidence and target-only queries covered by tests. | Job-open labels are time-sensitive. No guarantee of hiring or exhaustive coverage. |
| 6 · Dashboard and daily use | New locked page gates the initial API calls. A failing secondary view leaves other sections usable. Lock clears this tab's token. Hosted settings clarify backup, sleep and Web OAuth. | The live private account needs separate authenticated verification. |
| 7 · Security and persistence | Production schema docs disabled. Public readiness checks the database. Auth, origin restrictions, wrong tokens and a synthetic secure Google callback tested. PostgreSQL retains encrypted document copies, feature settings and city overrides. | Existing files already lost cannot be reconstructed. Database expiration and key loss remain risks. This does not encrypt every database field. |
| 8 · Delivery sequence | Existing phases preserved. Corrected hosted gaps and retained the offline deterministic path. | See [original deferred branches](INDEPENDENT_AUDIT.md) and [operating instructions](OPERATIONS.md). |
| 9 · Acceptance | Profile upload, deletion, restart and backup recovery now also covered on real PostgreSQL. Existing geography, matching, job quality, budget, approval, browser and scheduler suites passed. | The nine detailed acceptance cases retain their external limits. Synthetic activity cannot establish real recruiter classification accuracy or multi-day uptime. |
| 10 · Handover | Automated tests, release evidence and service configuration recorded. | Confirm public release, then authenticate privately to inspect the live account. |

## Reproduction and results

- `npm run build` completed. `npm test` passed 13 tests across seven files. Ruff and pip check passed. npm audit and pip-audit with the editable package skipped reported no known findings for the audited dependencies.
- `python -m pytest -q -m "not live"` passed 115 tests with Chrome and Lighthouse enabled. Two upstream deprecation warnings concern Starlette TestClient and ReportLab. The separate `-m live` smoke passed. It requires at least one new record across Freehire, Himalayas and Ashby combined.
- Chrome tested seven dashboard pages and the lock screen at desktop and phone widths using synthetic records. The selected axe checks reported no violations or horizontal overflow. Lighthouse on local Chrome scored 89 performance, 100 accessibility and 100 best practices. These numbers do not measure hosted startup latency or manual accessibility.
- With the project PostgreSQL extra installed, run `python scripts/verify_postgres.py "<PostgreSQL bin directory>"` from the project root. The test creates its own password-protected cluster on loopback, ignores dotenv, migrates to head, uses synthetic data and stops the cluster. It passed on PostgreSQL 18. Recovery tests removed temporary upload and export files, verified encrypted copies, checked deletion cascades and restored a full archive. No external credentials are required.
- The [free tier](https://render.com/docs/free) has a temporary filesystem and time-limited PostgreSQL. The Windows startup task and the hosted instance use different databases. Configure only the intended scheduler. Keep a full backup and the original encryption key separately. Never put a login token in a repository, URL or chat.
