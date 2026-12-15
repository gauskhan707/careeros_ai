# CareerOS AI — Operations, Scheduling & Deployment Guide

## 1. Quick Start for Beginners (Windows PowerShell)

### Option A: One-Command Launcher
```powershell
cd C:\DataScience_Lab\1_CareerOS-AI
.\scripts\start_windows.ps1
```
Then open **http://127.0.0.1:8000** in your browser.

### Option B: Manual Step-by-Step (Windows)
1. Activate / verify Python 3.12 virtual environment:
   ```powershell
   .\.venv\Scripts\alembic.exe upgrade head
   ```
2. Build the web UI (if not built):
   ```powershell
   cd frontend; npm install; npm run build; cd ..
   ```
3. Start the server locally (`127.0.0.1:8000`):
   ```powershell
   .\.venv\Scripts\uvicorn.exe careeros.main:app --host 127.0.0.1 --port 8000
   ```

### First-Time User Walkthrough
1. **Try Sample Mode or Upload Your Résumé:**
   - Open **Career Profile** -> click **Load 6-Month Sample Fixture** to explore with hypothetical data, OR click **Upload Résumé** (`.pdf`, `.docx`, `.txt`, `.md`).
   - Review extracted facts (Employment vs Internships vs Projects vs Education are kept strictly separate), adjust your Mumbai radius / preferred cities / target roles, and click **Confirm & Save Profile**.
2. **Run Job Discovery:**
   - Open **Sources & Discovery** -> click **Run Live Discovery Now** (or paste individual Naukri/LinkedIn/company URLs in **Manual URL / Restricted Portal Import**).
3. **Review Ranked Matches:**
   - Open **Opportunity Feed** (sorted in exact 9-tier India-first geographic order by default). Click any job to read quoted mandatory checks, subscores (`Skills 30% / Experience 25% / Location 20% / Portfolio 15% / Alignment 10%`), skill gaps, and original application URL.
4. **Prepare & Approve Applications (Safe Dry-Run Default):**
   - Click **Shortlist** -> open **Applications & Approvals** -> click **Prepare Package** to generate ATS-readable `.docx` and `.pdf` files plus unified diff from your master résumé.
   - Fill in any flagged sensitive unknown questions (such as expected CTC or visa sponsorship).
   - Request Dry-Run Approval -> Approve -> Execute Dry-Run (or click **Mark Submitted Manually** after applying on the employer's official portal).

---

## 2. Daily Automation (IST Defaults) & Important Local Limitation

- **Default IST Schedule (`Asia/Kolkata`):**
  - `06:00 IST`: Daily discovery & verification across active permitted sources within daily/monthly budgets.
  - `08:00 IST`: Daily briefing compilation (surfaces partial provider warnings and avoids duplicate alerts for already-notified jobs).
- **Important Local-Mode Warning:**
  - Running CareerOS AI on your Windows laptop executes scheduled jobs **only while your computer is awake and the CareerOS process is running** (e.g., started via `.\scripts\start_windows.ps1 -EnableScheduler` or Windows Task Scheduler).
  - If your PC was asleep at 06:00 IST, the **Missed-Run Recovery Policy** (`run_once_on_startup` by default, or `skip_until_next_window`) recovers the day's missed window cleanly once on startup without duplicating jobs.

---

## 3. Optional Hosted Deployment & Cost Estimate

To run 24/7 even when your laptop is off:
1. Provision a small VPS (e.g., 2 vCPU / 2–4 GB RAM Linux VM) or Docker host using `docker-compose.yml` (includes `pgvector/pgvector:pg16` + CareerOS app).
2. **Mandatory Security Steps Before Exposing Beyond Localhost:**
   - Set a strong random `CAREEROS_AUTH_TOKEN` and `CAREEROS_SECRET_KEY` in `.env`.
   - Bind behind HTTPS (Caddy/Nginx TLS reverse proxy) — never expose plain HTTP on the public internet.
   - Keep `CAREEROS_DRY_RUN_DEFAULT=true` and `CAREEROS_MAX_MONTHLY_USD_BUDGET=0.00` unless you explicitly enable paid APIs.
3. **Realistic Monthly Cost Estimate:**
   - Local PC mode + free live sources + deterministic local matching: **$0.00 / month**.
   - Hosted small VPS (e.g., Hetzner/DigitalOcean/AWS Lightsail 2 GB–4 GB): **~$5–$12 / month**.
   - Optional keyed LLM/search APIs (only if you supply keys & raise `CAREEROS_MAX_MONTHLY_USD_BUDGET`): **$0–$10 / month**.

---

## 4. Backup, Restore & Complete Deletion
- **Backup:** Open **Security & Ops** -> click **Export Backup (ZIP + JSON)** (or `POST /api/ops/backup`). Archives are saved to `data/backups/`.
- **Restore:** Click **Restore Snapshot JSON** (`POST /api/ops/restore`) to recover profile, preferences, skill evidence, and saved screening answers.
- **Delete:** Open **Career Profile** -> **Delete Profile** (`DELETE /api/profile`) to wipe profile rows and unlink uploaded résumé files from disk.

---

## 5. Adding a New Discovery Source Safely
1. Create an adapter implementing `DiscoveryAdapter` (`backend/careeros/agents/discovery/base.py`) using `safe_fetch_bytes` (SSRF + redirect hop checks) and `sanitize_untrusted_text`.
2. Register it in `build_adapter_registry()` (`adapters.py`) and `DEFAULT_SOURCES_CATALOG` (`workers.py`).
3. Newly discovered unverified domains automatically enter `status="quarantined"` (`approved_by_user=False`) and require explicit approval in **Sources & Discovery** before executing.
