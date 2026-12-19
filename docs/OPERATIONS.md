# Operating guide

## Windows

From the repository, run `.\scripts\start_windows.ps1`. Use `-CheckOnly` to run dependency checks, build, migrations and configuration validation without starting a listener (set isolated `CAREEROS_DATABASE_URL` when testing against a temporary database so your local DB is untouched). Use `-RefreshDependencies` to reinstall after dependency changes. The application binds to `127.0.0.1:8000`. Use one server process and one database. Optional reversible logon startup scheduling is available ONLY via explicit user consent using `.\scripts\manage_windows_task.ps1 -Action Install -Consent` (inspect with `-Action Status`, remove anytime with `-Action Uninstall`).

## Daily operation

- Security & Ops configures **Asia/Kolkata (`IST`)** scheduling across 6 windows when enabled: `06:00` India discovery, `07:00` International rotation (disabled by default until verified), `08:00` Briefing check, `12:00` Incremental refresh, `18:00` Verification/expiry refresh, and Weekly Sunday `09:00` Source Insights. Includes Pause/Resume runtime buttons and a global Kill Switch releasing active `RunLease` locks.
- Local automation runs **only while this Windows PC is awake and the server process is running**. Sleep recovery follows `missed_run_policy` (`run_once_on_startup` vs `skip_until_next_window`) cleanly without duplicating windows or alerts.

## Backups and recovery

Security & Ops provides both lightweight encrypted profile snapshots (`POST /api/ops/backup`) and **Full Encrypted Backup & Restore (v2.0 ZIP)** (`POST /api/ops/backup/full`, `POST /api/ops/restore-full`) containing DB entities, uploaded résumés, and generated artifacts sealed with Fernet + SHA-256 manifest verification. Restoring a v2.0 bundle automatically forces `dry_run_default=True`, pauses scheduler & OAuth sync, and invalidates all prior pending/approved `Approval` records until manually reviewed. Keep `data/.local_fernet.key` (or `CAREEROS_SECRET_KEY`) backed up separately in private offline storage.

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
