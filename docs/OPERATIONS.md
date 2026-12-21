# Operating guide

## Windows

When the sign-in task is running, open [the dashboard](http://127.0.0.1:8000) directly. No terminal needs to stay open. The task launches the existing virtual environment and built dashboard under your Windows account. It does not install software, change script execution policy or require a running Codex session. Keep the project and its Python installation in place.

From the project folder, run `.\scripts\manage_windows_task.ps1 -Action Status`. Replace `Status` with `Start`, `Stop` or `Uninstall` as needed. Pause the schedule in **Security & Ops** and let any active run finish before stopping. Uninstall removes automatic launch. Pause separately to keep the saved schedule off on future manual starts. For upgrades, stop the task first, run the normal launcher with `-CheckOnly`, then start the task. A second instance exits if the port is occupied.

Before upgrading a populated installation, stop the app with Ctrl+C and keep a private copy of the entire data directory and encryption key. The launcher migrates to `9c33c49b16c2`. If Windows PowerShell refuses the script, use the installed PowerShell 7 terminal. Keep the machine's script policy in place. For rollback, stop the app and restore the matching pre-upgrade code and private directory together. Avoid running older code against a newer schema.

From the repository, run `.\scripts\start_windows.ps1`. Use `-CheckOnly` to run dependency checks, build, migrations and configuration validation without starting a listener (set isolated `CAREEROS_DATABASE_URL` when testing against a temporary database so your local DB is untouched). Use `-RefreshDependencies` to reinstall after dependency changes. The application binds to `127.0.0.1:8000`. Use one server process and one database. Optional reversible logon startup scheduling is available ONLY via explicit user consent using `.\scripts\manage_windows_task.ps1 -Action Install -Consent` (inspect with `-Action Status`, remove anytime with `-Action Uninstall`).

## Daily operation

- Security & Ops configures **Asia/Kolkata (`IST`)** scheduling across 6 windows when enabled: `06:00` India discovery, `07:00` International rotation (disabled by default until verified), `08:00` Briefing check, `12:00` Incremental refresh, `18:00` Verification/expiry refresh, and Weekly Sunday `09:00` Source Insights. Includes Pause/Resume runtime buttons and a global Kill Switch releasing active `RunLease` locks.
- Local automation runs **only while this Windows PC is awake and the server process is running**. The sign-in task requires an interactive login. It enables the noon and evening free refreshes, respects a saved pause and does not wake the computer. Under the default catch-up policy the server checks at startup, after Resume and every 15 minutes for today's main search or missing briefing. Missed days are not replayed. Use **Security & Ops → Usage & coverage → Daily searches and briefings** to check each of the last seven dates. No record means there is no daily run logged for that date.

## Backups and recovery

Both dashboard backup buttons download encrypted ZIP archives. Profile-only restore also accepts legacy JSON. JSON exports may contain readable personal data. Use the matching restore control for each ZIP. The application bundle includes saved briefings, feedback, linked files and application records. It omits operational logs, budgets, connector secrets and some provider history. Keep it under 50 MiB. Check the restored profile before confirming facts, enabling scheduling or reconnecting accounts.

## Optional Google reads

1. Follow the [Google Gmail setup guide](https://developers.google.com/workspace/gmail/api/quickstart/python). Select a Google Cloud project, [enable Gmail API](https://console.cloud.google.com/apis/library/gmail.googleapis.com), configure the consent screen and add the test account under [Audience](https://console.cloud.google.com/auth/audience). In [Clients](https://console.cloud.google.com/auth/clients), create a **Desktop app** and download its JSON. Do not share the JSON, password, returned authorization code or tokens in chat.
2. At [the local dashboard](http://127.0.0.1:8000), open **Interviews & Comms**. Select the downloaded file in **Choose Google Desktop client JSON**. The server retains only the client ID and secret in an encrypted local file. Existing server settings take precedence. To replace an imported client, revoke connected accounts first and stop CareerOS before moving `data/.google-client.enc` to private storage.
3. Choose **Connect Gmail Metadata (Minimal)**, then **Continue to Google**. Use the same browser, account and loopback hostname throughout. The default local callback is `http://127.0.0.1:8000/api/integrations/google/callback`. When bearer authentication is configured, a short-lived HTTP-only browser cookie binds that return to the authenticated start and the one-time state. Keep authentication enabled on shared machines.
4. Choose **Test Gmail connection**. It requests only the mailbox history marker, without reading messages or advancing sync. To test actual sync, use a consenting test mailbox with known example recruiting messages. Choose **Sync Gmail** twice, check that repeated messages are not saved twice and compare classifications. Pause and verify that reads stop. Revoke only if you intend to disconnect the account. Calendar needs its own consent. The daily job task does not read your inbox.

The first Gmail read is a bounded recent sample. Subsequent reads use history pages. If a page remains, choose Sync again. A deliberate read can [refresh an expiring token](https://developers.google.com/identity/protocols/oauth2/native-app) when a renewal token is available. Reconnect if the grant expires or is revoked. Header access uses the inbox label, as the [Google message list API](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list) disallows search queries under metadata access. The [mailbox profile](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users/getProfile) supplies the account and baseline. [History pagination](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.history/list) advances the stored cursor after processing all pending changes.

## Backup contents and key

Security & Ops provides both lightweight encrypted profile snapshots (`POST /api/ops/backup`) and **Full Encrypted Backup & Restore (v2.0 ZIP)** (`POST /api/ops/backup/full`, `POST /api/ops/restore-full`) containing DB entities, uploaded résumés, and generated artifacts sealed with Fernet + SHA-256 manifest verification. Restoring a v2.0 bundle automatically forces `dry_run_default=True`, pauses scheduler & OAuth sync, and invalidates all prior pending/approved `Approval` records until manually reviewed. Keep `data/.local_fernet.key` (or `CAREEROS_SECRET_KEY`) backed up separately in private offline storage.

## Optional private host

No cloud resources were created. For budgeting, an [AWS Lightsail Linux instance](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-bundles.html) with public IPv4 and 2 GB is listed at USD 12/month, or USD 24 for 4 GB. Verify local region, tax, storage, transfer and backup charges. Size from actual memory usage. This estimate excludes external APIs.

1. On an authorized private host with Docker Compose, use protected environment values for POSTGRES_PASSWORD (URL-safe), CAREEROS_AUTH_TOKEN and a different CAREEROS_SECRET_KEY. Generate unique high-entropy secrets of at least 32 characters. Leave scheduling off during validation. Never include tokens in the image or command history.
2. Run `docker compose config --quiet` then `docker compose up -d --build`. Keep PostgreSQL private. The app port publishes on host loopback only. Use a private tunnel or authenticated TLS reverse proxy with an explicit CAREEROS_CORS_ORIGINS origin, restricted firewall, trusted proxy settings and request limits. Never publish raw HTTP.
3. Unlock the dashboard, confirm health, upload and download synthetic data, verify persistence across a restart, check an isolated restore and inspect logs. Enable one scheduler only after that. Preserve named volumes. Use `docker compose stop` to pause.

The Compose path remains unverified here. The [PostgreSQL smoke check](../scripts/verify_postgres.py) uses an isolated database with synthetic records.

## Render Cloud

The [blueprint](../render.yaml) and [Dockerfile](../Dockerfile) use a free web service and free PostgreSQL. [Render documents](https://render.com/docs/free) a 15-minute idle timeout, temporary disk and expiry of a free database after 30 days. Check the database creation date in the dashboard. Download a full encrypted backup before expiry and keep the original encryption key separately in secure storage. New encrypted document copies survive web service restarts only while the database and key remain available. Pre-upgrade files already lost from disk must be supplied again. Scheduling on this plan depends on the service being awake. The local Windows schedule runs independently.

1. **Push clean code to GitHub or GitLab** (`git status` / `.gitignore` and `.dockerignore` keep `.env`, `data/`, `*.db`, real resumes, and OAuth tokens off GitHub and out of the image).
2. In the **Render Dashboard**, choose **New → Blueprint**, connect your repository, and apply `render.yaml`.
3. Open your deployed `https://<service>.onrender.com` URL and enter the auto-generated `CAREEROS_AUTH_TOKEN` from Render's **Environment** settings in the Unlock prompt so strangers cannot access the API.
4. Keep Practice Mode and the zero monthly spending cap enabled. Set the [health check path](https://render.com/docs/health-checks) to `/readyz` on existing manually configured services. This endpoint probes the database without returning private data.
5. To change a disclosed login token, replace only `CAREEROS_AUTH_TOKEN` with a new random value of at least 32 characters and redeploy. Keep `CAREEROS_SECRET_KEY` unchanged. Lock the workspace when finished.
6. Optional hosted Gmail needs a [Google Web application client](https://developers.google.com/identity/protocols/oauth2/web-server) and the Gmail API. Register the exact HTTPS callback displayed in Inbox & Interviews. Render defaults to `https://<service>.onrender.com/api/integrations/google/callback`. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` privately in the web service environment. Set `GOOGLE_REDIRECT_URI` explicitly if using a custom domain. Sign in separately with the minimum scope. The desktop client stays local. Calendar requires separate consent.

## India shortlist search

In Sources & Discovery, choose a role and one city. Review Search shows the provider, cost ceiling, retention and effective limit, up to 20 results per query. Approve & Search sends up to 16 queries, one per board plus the wider public web. Only public search terms and board identifiers are used. The output consists of unverified leads. Brave results are transient. Only Brave supports the page selector. With Tavily use page one. Saving Tavily leads keeps titles and links without the returned summaries. No job application is submitted.

Configure BRAVE_SEARCH_API_KEY privately in the server environment or ignored .env, plus CAREEROS_BRAVE_MAX_COST_PER_REQUEST_USD (the upper unit cost for your Brave account) and CAREEROS_MAX_MONTHLY_USD_BUDGET (your chosen cap). A zero unit cost is only appropriate if your provider account enforces no billing. Keep the key out of Git and chat. Restart CareerOS after changing settings. Each search needs approval. Usage is reserved before the first request. Skipped requests are released when the batch settles. Uncertain charges stay reserved for review.

For Tavily, set only `TAVILY_API_KEY` in the ignored local `.env` and keep pay-as-you-go disabled in Tavily. Restart CareerOS. Tavily takes priority when configured; CareerOS will not fall back to Brave on a Tavily error. One city uses up to 16 basic credits, with a conservative local monthly ceiling. The provider dashboard is authoritative for usage across other apps.
