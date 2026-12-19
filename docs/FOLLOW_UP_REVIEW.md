# CareerOS AI follow-up review

Later that day, the [live activation checks](LIVE_VERIFICATION.md) updated the findings on provider access, Windows startup and Google setup. The following review describes the earlier offline pass.

19 December 2026 • Starting commit `96ce516` • Windows • Synthetic records only

**Decision** — Suitable for supervised local use. Keep external submissions manual, international discovery gated and optional metered searches subject to explicit review. Live source coverage, account connectivity and unattended reliability remain unverified. No private mailbox, personal database, real résumé or live job source was needed. External spend was $0.

This review revisited the completion report and its implementation matrix. It tested selected high-impact paths and ran the offline suites. It does not certify every original requirement or repeat the live benchmark. The [matrix](IMPLEMENTATION_MATRIX.md) and [original audit](INDEPENDENT_AUDIT.md) preserve the earlier scope and history.

## What failed and what changed

| Area | Finding and correction | Reproduction or evidence |
| --- | --- | --- |
| A01–A04 | The previous test isolation list omitted several provider environment variables. Extended the isolated environment and exercised two additive migrations on a temporary database. | `conftest.py`, `test_phase5_e2e_ui.py`, schema check below |
| D01, D05 | Explicit source keys could expand a workflow. The combined preview used India alone. The preview and runner now use the same allowlist. Empty key lists run nothing. International scheduled results trigger matching after successful or partial reads. | `test_discovery_review.py` |
| D02–D04 | A catch for TypeError could repeat a metered batch. Removed that retry, check cancellation between requests and retain uncertain charges. Brave results stay transient. Saved Tavily metadata excludes search summaries. Both enforce a 20-result ceiling. Unsupported Tavily pages are rejected before approval. | `test_india_shortlist.py`, `test_milestone1_discovery_matching.py` |
| D04 | Parallel first loads could race on budget creation. Public reads also used stale in-memory counters and a per-provider run cap. Conflict-safe initialization, conditional increments and a shared run cap now protect the counters. The UI reads the budget from its preview. | Four concurrent first reads, a two-source single-request limit and a simulated exception after dispatch |
| S01–S06 | A catalog entry is not evidence of a connector or successful read. The combined default plans ten India and remote adapters. Arbeitnow is in the separate international group. SmartRecruiters now requests details for all selected rows within existing limits. | [Provider audit](PROVIDER_AUDIT.md), source filter and readiness preview |
| S07–S10 | The city picker expected fields absent from the endpoint. Indian clicks could replace residence, while international choices were temporary. Selections now survive reload, use country labels, rotate locally in groups of three and preserve worldwide remote. Diagnostics show local matches for returned rows. | Chrome selected Pune and London, kept the original home city, saved, reloaded and checked the combined preview. Tests cover aliases, similarly named cities, batch rotation and empty selections. |
| M01–M05 | A small adapter result limit could hide full-time vacancies behind internships or excluded titles. Shared preset checks now run before truncation. The structured value `part_time` is recognized. Final eligibility still runs independently. | One-slot test with seven competing rows and an explicit internship opt-in. Existing nine-tier, eligibility, résumé and scoring tests also ran. |
| P01–P06 | The application journey was tested with synthetic evidence, exported files, rehearsals, replay protection and manual confirmation. Keyboard focus now starts on Cancel for destructive dialogs, stays inside during tabbing and returns to the opener. | `test_section34_onboarding_apps.py`, `test_section8_q02_q03_gates.py`, `ConfirmDialog.test.tsx` |
| G01 | The default callback did not match the registered route. The UI gave no sign-in link. Added the return route and a Google-only link. State is claimed atomically before exchange. Access logs omit queries. Removal distinguishes local cleanup from confirmed remote revocation. | `test_inbox_review.py` checks denial through the configured URI, an overlapping callback and log filtering. |
| G02–G04 | Header-only sync used an unsupported query, stored unrelated messages and could skip unread history. The first bounded read captures a baseline. Later pages retain encrypted progress. IDs include an account namespace. Sender parsing precedes HTML stripping. Automatic changes require a submitted or later application, a Gmail ID, requisition and matching domain. Calendar updates exclude practice entries and other profiles. | `test_inbox_review.py`, `test_section5_gmail_oauth.py`. Includes a 429, a new database session, a misleading display name and two synthetic accounts. [Google read contracts](OPERATIONS.md#optional-google-reads) |
| O01–O02 | The profile backup button downloaded plain JSON. Bundle restore could overwrite files before commit and discarded briefings, feedback and eligibility fields. Both dashboard backup controls now download encrypted ZIPs. The larger export checks referenced files, restores record links and preserves conflicting local files. | `test_section6_security_backup_ops.py` verifies missing or altered files, negative archives, restoration and a forced late rollback. |
| O03–O05 | The launcher and scheduled logic ran in isolation. Source controls extended off-screen on phones. The registry now has a filter and a mobile card layout. It shows a dash for unmeasured yield. | Chrome checks seven tabs at 1440 × 900 and 390 × 844, filters the registry, checks inner width, page errors, overflow and axe rules. |
| F01–F03, Q01–Q04 | The optional feature, ranking, package and inbox tests are synthetic. For example, the ranking fixture repeats six classes of exclusions. Its duplicate check compares fingerprints. These tests cannot establish the real job-market precision, true duplicate rate, mailbox accuracy or employer response rate. | `test_section7_f01_f03_improvements.py`, `test_section8_q02_q03_gates.py`, `test_section5_gmail_oauth.py` |

## Validation

| Check | Observed result |
| --- | --- |
| Backend and browser | 93 passed in 61.47 seconds. One live smoke test deselected. Two dependency deprecation warnings from Starlette and ReportLab. The earlier report listed 82 offline passes. |
| Frontend | 7 tests in 4 files passed, previously 6. TypeScript and Vite built 1,590 modules. |
| Local static checks | Ruff, pip check and Git whitespace checks passed. Dependency vulnerability feeds and Semgrep were not rechecked in this follow-up. |
| Startup | Windows PowerShell rejected the initial script invocation. PowerShell 7 ran the launcher with `-CheckOnly` and package network access disabled. The temporary SQLite chain passed through `214ebedb2f81`, `a1b2c3d4e5f6` and `68d13b5f42ad` to `17c8d98564bf`. SQLite integrity was OK. No missing ORM columns across 27 tables. |
| Chrome | 14 views passed. The axe report was empty. Early Lighthouse attempts failed to connect or record a navigation. Closing the first browser and auditing the explicit root URL yielded a passing combined run in 23.99 seconds. |
| Lighthouse | Fresh local landing page, performance 90 mobile and 100 desktop. Accessibility and best practices 100 for both. The previous report gave performance 91. Separate runs do not establish a meaningful change. Native screen-reader testing remains outstanding. |

Reproduce in an isolated environment with the dashboard built, `CAREEROS_DISABLE_DOTENV=1`, a temporary SQLite URL, private temporary data and screenshot directories, no provider keys and scheduling disabled. Run `npm.cmd test` and `npm.cmd run build` from `frontend`. From the root use `.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q -m "not live"`. Set `CAREEROS_BROWSER=chrome` and optionally `CAREEROS_LIGHTHOUSE=1`. Screenshots and reports are private, outside Git.

## Remaining work and release conditions

| Priority | User impact and blocker | Owner and evidence needed |
| --- | --- | --- |
| High | Availability, freshness and application destinations are unmeasured in this pass. No job search was requested during the review. | Discovery maintainer, with permission for live reads. Compare identical queries over multiple days, verify direct postings and report unique eligible vacancies, failures and costs. |
| High | Live Google login, revocation and mailbox behavior have only simulated evidence. A browser redirect cannot supply a bearer token. Expired tokens require reconnection. | Integrations maintainer. Prove an authenticated redirect and revocation using a consenting test account before using a protected installation. Keep write scopes disabled. |
| High | Encrypted recovery covers selected records. It omits some operational state. Filesystem changes cannot be made fully atomic with SQLite across power loss. | Operations maintainer. Keep the key and an offline data copy. Test a stopped-machine recovery, including budgets and interrupted submissions. |
| Medium | City priorities use preset locations and local ranking. Custom markets, per-city schedules, measured yield rotation and complete source-to-eligibility reconciliation remain partial. | Discovery maintainer. Test editable country and alias controls, fair rotation across multiple days and reconciled counts with missing providers. |
| Medium | Repeated synthetic runs do not prove uninterrupted operation during Windows sleep, restart or a network outage. No background task was installed. | Operations maintainer. Validate an opted-in multi-day run and missed windows with duplicate checks. |
| Medium | The seven browser views do not prove every action is accessible or safe on every platform. | UI maintainer. Complete native keyboard and screen-reader review, onboarding with additional synthetic layouts and an independent dependency scan. |

Real applications and messages remain manual. A real external submission would need an authorized connector, a separate review and explicit approval. No application or message was sent.

## Local checkpoints

- `d836c2a` — City preferences, workflow boundaries and metered search behavior.
- `a116de3` — Recovery, dialog safety and read-only account handling.
- `ff65b97` — Full-time retrieval priority, source controls and budget initialization.
