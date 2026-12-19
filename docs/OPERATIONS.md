# Operating guide

## Windows

From the repository, run `.\scripts\start_windows.ps1`. Use `-CheckOnly` to run dependency checks, build, migrations and configuration validation without starting a listener. This still updates the configured database. Use `-RefreshDependencies` to reinstall after dependency changes. The application binds to 127.0.0.1:8000. Use one server process and one database. For split development, run `.\.venv\Scripts\python.exe -m uvicorn careeros.main:app --host 127.0.0.1 --port 8000` and `npm.cmd run dev` in frontend. The optional Bash launcher is untested here.

Before upgrading, stop the server and make a private copy of the complete data directory, any external DB and the server configuration. Use `.\.venv\Scripts\python.exe -m alembic current` and `upgrade head`. If a preexisting schema was made without Alembic, compare its tables, constraints and columns with the initial revision before adopting a migration baseline. Do not blindly stamp a database. A fresh install runs through revisions 3ade01d47e5f and 214ebedb2f81. When changing DATA_DIR, also set CAREEROS_DATABASE_URL explicitly.

## Daily operation

- Security & Ops persists the 06:00 discovery and 08:00 briefing check times in India time. A briefing is generated when the search finishes. The later check can recover a missing window. Select catch up once or wait for the next window. A brief is a daily snapshot, so subsequent new jobs may appear in the feed first.
- Enabling the schedule after the scheduled time can immediately start a public search. `-EnableScheduler` or CAREEROS_SCHEDULER_ENABLED=true forces it on until the flag is removed and the server restarted. Environment cron defaults initialize new preferences. Existing profiles use their saved times.
- With scheduling enabled, CAREEROS_INCREMENTAL_ENABLED=true adds smaller Freehire, Himalayas and JobsForce passes at noon and 18:00 IST. These recompute matches from bounded refreshes. They do not implement provider-specific delta streams. Weekly insights are rolling seven-day queries. Alerts appear in the app. No email, push or OS notifications.
- Monitor next run, budget, provider health, partial warnings and redacted audit records. Default daily limit is 100 discovery requests. The measured 25-row-per-adapter comparison used 52. Adding watches and retries increases usage. Manual public searches count too. Short-lived integration previews and manual imports are separate user requests outside this ledger. Under partial coverage, review the affected adapter before retrying. Disable problematic feeds or stop the active search. In-flight reads may finish. Stop the server for a full halt.
- A process must stay running and the machine awake. Recovery uses persisted windows and a lease with expiry. A crash can require waiting for lease expiry and restarting. A cancelled window is not automatically replayed. Use a manual search to refresh sooner. Check `/api/ops/scheduler` and `/api/discovery/runs` with the same credentials as the UI.

## Backups and recovery

Security & Ops writes an encrypted profile ZIP under `data/backups` and downloads plaintext JSON. The ZIP needs the original secret or `data/.local_fernet.key`. Keep a protected copy of the key separately. Restore either format only from a trusted copy. It replaces profile facts, preferences and saved answers. Reconfirm the profile and recheck sensitive answers. Restoring invalidates pending approvals. Delete a demo profile before importing a live snapshot.

The profile bundle excludes résumé binaries, job history, applications, artifacts, approvals and operational logs. For full local recovery stop the server, copy the entire private data directory including SQLite WAL files and the original configuration to secure offline storage. Restore the complete set to the same paths on a separate isolated installation running the same code version. Verify the profile and document links, check integrity, migrate if necessary and review pending activity before enabling the scheduler. Full-system recovery has not been rehearsed. For PostgreSQL use a database-native backup plus the file volume and keys.

## Optional private host

No cloud resources were created. For budgeting, an [AWS Lightsail Linux instance](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-bundles.html) with public IPv4 and 2 GB is listed at USD 12/month, or USD 24 for 4 GB. Verify local region, tax, storage, transfer and backup charges. Size from actual memory usage. This estimate excludes external APIs.

1. On an authorized private host with Docker Compose, use protected environment values for POSTGRES_PASSWORD (URL-safe), CAREEROS_AUTH_TOKEN and a different CAREEROS_SECRET_KEY. Generate unique high-entropy secrets of at least 32 characters. Leave scheduling off during validation. Never include tokens in the image or command history.
2. Run `docker compose config --quiet` then `docker compose up -d --build`. Keep PostgreSQL private. The app port publishes on host loopback only. Use a private tunnel or authenticated TLS reverse proxy with an explicit CAREEROS_CORS_ORIGINS origin, restricted firewall, trusted proxy settings and request limits. Never publish raw HTTP.
3. Unlock the dashboard, confirm health, upload and download synthetic data, verify persistence across a restart, check an isolated restore and inspect logs. Enable one scheduler only after that. Preserve named volumes. Use `docker compose stop` to pause.

The Compose path is a deployment proposal. Docker, PostgreSQL and the hosted scheduler were not executed in this Windows environment.

## India shortlist search

In Sources & Discovery, choose a role and one city (Mumbai, Pune, Hyderabad, Bengaluru, or Noida). Review Search prepares a cost preview. Approve & Search sends up to 16 queries to Brave Search: one per shortlist board and one for the wider public web. Only the role and city are sent, never your CV. Results are public leads, not verified vacancies. No portal is logged in and no job application is submitted.

Configure BRAVE_SEARCH_API_KEY privately in the server environment or ignored .env, plus CAREEROS_BRAVE_MAX_COST_PER_REQUEST_USD (the upper unit cost for your Brave account) and CAREEROS_MAX_MONTHLY_USD_BUDGET (your chosen cap). A zero unit cost is only appropriate if your provider account enforces no billing. Keep the key out of Git and chat. Restart CareerOS after changing settings. The search is disabled without setup, requires approval for each run, and conservatively reserves the reviewed amount and all calls before sending requests. Failed or skipped requests do not refund the reserved amount automatically. No live search was used in automated tests.

For Tavily, set only `TAVILY_API_KEY` in the ignored local `.env` and keep pay-as-you-go disabled in Tavily. Restart CareerOS. Tavily takes priority when configured; CareerOS will not fall back to Brave on a Tavily error. One city uses up to 16 basic credits, with a conservative local monthly ceiling. The provider dashboard is authoritative for usage across other apps.
