# CareerOS live verification

19 December 2026 • Windows • Asia/Kolkata • Local checkpoints `4a30421` and `4dda5ba`

**The public feeds and local startup task worked in this session.** Both Gmail permission modes passed live checks after setup. Calendar is paused by choice. A manual start of a Windows logon task does not prove future sign-ins, sleep recovery or multi-day uptime. [Operating instructions](OPERATIONS.md) cover sign-in, Gmail consent, pausing and task removal.

## Live public reads

The configured installation had 14 approved India and remote feeds, including four disabled on a fresh install. Its daily recovery run took approximately 13 seconds. A separate one-time international check tested Arbeitnow without enabling recurring international searches. The 15 feeds represent 14 source families, including two searches of Freehire. These counts exclude credentialed and restricted portals, manual index targets and unattempted employer sites.

All 15 adapters recorded success and HTTP 200. One returned no selected listings. Request counts include detail reads. Listings are the rows kept after provider limits, before merging. New counts are relative to the existing database. The last column counts distinct observed jobs currently rated eligible or potentially eligible after rechecking seniority. It does not predict interview success.

| Feed | Requests | Listings | New | Eligible or stretch |
| --- | ---: | ---: | ---: | ---: |
| Freehire India | 2 | 15 | 15 | 1 |
| JobsForce India | 2 | 12 | 7 | 3 |
| Greenhouse | 10 | 15 | 11 | 0 |
| Lever | 4 | 8 | 0 | 0 |
| Ashby | 4 | 11 | 0 | 0 |
| SmartRecruiters | 12 | 10 | 1 | 1 |
| Himalayas | 2 | 15 | 2 | 0 |
| Freehire remote | 2 | 15 | 3 | 0 |
| We Work Remotely | 1 | 1 | 0 | 0 |
| Hacker News hiring | 2 | 3 | 0 | 0 |
| Remotive | 1 | 0 | 0 | 0 |
| Remote OK | 1 | 1 | 1 | 0 |
| Working Nomads | 1 | 2 | 2 | 0 |
| Jobicy | 1 | 9 | 9 | 0 |
| Arbeitnow, separate check | 1 | 7 | 7 | 0 |
| **Total** | **46** | **124** | **58** | **5** |

The 124 observations resolved to 123 distinct listings. Of those, 43 were observed in direct feeds, 77 were probably open and 3 had unknown availability. There were 46 posted within the last 7 calendar days, 43 aged 8–30 days and 34 older. The matching pass reported one eligible and four possible full-time roles, 18 unknown assessments and 100 ineligible. Only one of those five was directly observed in an employer feed, and it was a stretch. No fresh confirmed remote or Mumbai match was established. Today's dashboard also retained one earlier result.

Two public destination checks returned HTTP 200 and matched the titles. The employer page showed an application action but the city was not confirmed in the page text. The agency page showed the city but no clear action in the text check. Neither check tested actual submission. No application or outbound message was sent.

The shared counter started at 16. It reached 62 after discovery and 64 after the two page checks. A separate live Pytest case passed for public discovery with Freehire, Himalayas and Ashby. Its temporary log collection failed after the test, so the entire ten-request reservation remains counted for the day. The last counter was 74 of 100. **Provider charges were USD 0.** No credit-consuming web search or paid service was used.

## Daily automation

An encrypted SQLite snapshot was made and checked against the original bytes before upgrading from `214ebedb2f81` to `17c8d98564bf`. The backup in the private backups directory ending in `.sqlite.fernet` is a database-only snapshot, separate from dashboard ZIP exports. Recovery requires the matching key and compatible code. SQLite integrity, foreign keys and all expected model columns passed. The full-time junior DS/ML preference replaced the earlier mixed search. No qualifications were added.

The limited-user Windows task now runs the built application on loopback at sign-in. The first launch detected an older listener. After checking for active work, that idle server was stopped and the task was started. Two task restarts left the respective daily usage counts unchanged. The live history endpoint showed one main recovery run, 14 successful feeds, 51 new listings and one ready briefing. The other 7 new listings came from the separate international check.

The main search runs at 06:00 IST. The briefing is due at 08:00. Noon and 18:00 refreshes share the budget, and the evening job checks expiry. Sunday insights run at 09:00. Missed daily windows are checked at startup and every 15 minutes while awake. The 07:00 international workflow remains disabled. Review seven days of records in Security & Ops to distinguish absent, failed and empty runs. Observing a new Windows sign-in, sleep and several actual days remains outstanding.

## Gmail and quality checks

Google's public [Gmail API description](https://gmail.googleapis.com/$discovery/rest?version=v1) returned HTTP 200 and listed both requested read scopes for the profile, message list, individual message and history methods. The browser tests used a synthetic Desktop client. They covered encrypted import and creation of a metadata-only Google link without visiting it. Synthetic backend tests covered refresh, scope rejection, protected redirects, single-use state, pause and a mailbox-marker-only access check. The initial check preceded account setup. The later account check below supersedes that initial status.

Final results were 102 offline Pytest passes, 1 separate live Pytest pass and 7 Vitest passes. Ruff, pip check, the TypeScript build and Git whitespace checks passed. The final Chrome run covered seven screens at two sizes and reported no automated accessibility violations. Lighthouse scored 90 for mobile performance, 100 for accessibility and 100 for best practices. An earlier run missed a navigation trace. The final full rerun succeeded. Two dependency deprecation warnings remain. This is a one-day observation and does not certify every item in the [project matrix](IMPLEMENTATION_MATRIX.md).

## Gmail account & Calendar verification · 19 December 2026

Following local Desktop OAuth setup and enabling Google Calendar API in Google Cloud Console:

- Both Gmail scopes (`gmail_metadata` `#1` and `gmail_readonly` `#2`) remain `connected` (`sync_paused: false`, verified & renewed access markers recorded, `25 checked · 0 saved · 0 duplicates` recorded on the latest bounded syncs; positive recruiting-message linkage still relies on synthetic fixtures until matching inbound emails arrive).
- Separate Calendar authorization (`calendar_readonly` `#4`) was resumed (`sync_paused: false`, `status: connected`) and passed its live read-only sync test (`HTTP 200`, `0` upcoming interview events, zero calendar writes/auto-RSVPs); `/api/system/status` reports `capabilities.gmail: true`, `capabilities.calendar: true`, and `capabilities.google_oauth: true`.
- Added restart-persistent local feature-flag storage (`data/.feature_flags.json` loaded during FastAPI `lifespan`), enabled `F01–F03` (`daily_decision_brief`, `learning_loop`, `interview_brief`) on `127.0.0.1:8000`, verified persistence across a `CareerOS-AI-Local` stop/start cycle, refreshed the Decision Brief endpoint (`HTTP 200`), and generated a fresh Fernet-encrypted v2.0 backup (`careeros_full_backup_20261219_111424_436351.zip`, `2,290,722` bytes in private `data/backups/`).
- Latest post-edit verification suite (`CAREEROS_DISABLE_DOTENV=1`, `$0` spend): **105 offline pytest tests passed** (`1` `live` deselected; Chrome Playwright `14/14` views with `accessibility.json: {}` and Lighthouse `0.90` perf / `1.0` a11y / `1.0` BP), **1 live public discovery smoke test passed** (`pytest -m live`: `Freehire`, `Himalayas`, `Ashby` in `2.86s` on isolated temp DB), **8 Vitest tests passed** (`5` files), production build clean (`1,590` modules), and `ruff`, `pip check`, `pip-audit`, and `npm audit` clean (`0` vulnerabilities).
