# CareerOS AI

A private, single-user career dashboard for searching public job feeds, reviewing eligibility and preparing applications. Runs on your own computer without Codex. Public searches need internet access. Profile editing, stored jobs, matching and document preparation work locally. No paid service or third-party login is required.

## Hosted workspace

The [Render guide](docs/OPERATIONS.md#render-cloud) covers access and recovery. The default Render deployment is a private board for public job listings. It runs free searches on demand. Résumés, personal matching, Gmail, applications and scheduled searches stay on your PC. These workspaces use separate databases. Keep the access token private. See the [deployment review](docs/RENDER_REVIEW.md) for verification and limits.

## Start on Windows

If automatic sign-in startup is already configured, just open [CareerOS](http://127.0.0.1:8000) after logging into Windows. You can close PowerShell. [Startup controls and optional Gmail setup](docs/OPERATIONS.md) and [live verification results](docs/LIVE_VERIFICATION.md) are available separately.

Install Python 3.12 with the Windows `py` launcher, Node 24 LTS and npm. From this repository in a regular PowerShell window run

```powershell
.\scripts\start_windows.ps1
```

Optional reversible Windows logon startup helper (never installed by default; requires explicit `-Consent`):

```powershell
.\scripts\manage_windows_task.ps1 -Action Install -Consent
.\scripts\manage_windows_task.ps1 -Action Start
# Remove anytime:
.\scripts\manage_windows_task.ps1 -Action Uninstall
```

The first run creates the virtual environment if needed, installs locked frontend packages and pinned Python dependencies, builds the UI and upgrades the database. Open [CareerOS AI](http://127.0.0.1:8000). Leave the window running. Ctrl+C stops the server and scheduler. No environment file is needed for local use (`$0` additional spend default, `dry_run_default=true`). Keep `data/` and any exported files private. See [operations](docs/OPERATIONS.md) before upgrading an existing database or enabling scheduling.

## First session

1. Open **Career Profile**, upload a PDF, DOCX, TXT or Markdown résumé up to 10 MB (scanned/image-only PDFs return actionable text-input guidance) and review each extracted section cleanly with per-item verification checkboxes and overlap-safe employment math. The default search preset targets **Junior Full-Time Data Scientist & Machine Learning Engineer** (0–2 years; excludes analyst/BI/MIS/reporting/internships/contract/senior by default, with configurable related roles and 13-market suggested cities). Keep projects, education and internships separate.
2. For a trial, load the clearly labeled synthetic six-month sample in an empty profile. Delete the sample before using your own details. The sample is not a statement about your experience.
3. In **Career Profile**, choose preferred search cities and save. In **Sources & Discovery**, review the next batch and available sources before running a search. The default combines India and worldwide remote. City priorities apply locally to broad feeds, with remote kept separate. International discovery starts off. The optional India web search requires its own approval and key. The source registry includes inactive and manual options.
4. Open **Opportunity Feed**. Filter by eligible/stretch/worldwide-remote queues, inspect structured 9-tier geo priority and legal axes (`India eligible`, payroll, residency, timezone, relocation, sponsorship), review evidence/blockers, and switch back anytime between `ds_ml_preset` (`30/25/20/15/10`) and `legacy_baseline`.
5. In **Applications & Approvals**, prepare the truth-checked package (DOCX/PDF/TXT downloads, safe manual edits blocking unverified claims), resolve separated current vs expected compensation and country-scoped questions, review SHA-256 bindings and execute a **dry run** rehearsal (`DryRunConnector`), or follow the Manual Handoff Checklist before recording a confirmed receipt. Opening links or downloading exports never marks an application submitted.
6. In **Interviews & Comms**, configure optional first-party Google PKCE OAuth (`gmail.metadata` or `gmail.readonly`, plus separate `calendar.readonly`), view 10-category email classification with Undo/Relink, separate Practice Prep from Confirmed Employer Invites with Asia/Kolkata **IST** conversion, and inspect Audit Events, 6-window IST Scheduling, Pause/Resume/Kill Switch, Full Encrypted Backup & Restore (v2.0 ZIP), and switchable F01–F03 toggles in **Security & Ops**.

## Evidence and limits

See the [independent follow-up review](docs/FOLLOW_UP_REVIEW.md) and [later live verification](docs/LIVE_VERIFICATION.md) for the scope and remaining limitations. The encrypted application bundle is a selected data export. Back up the stopped application's full private directory separately before upgrading.

Read the [implementation matrix](docs/IMPLEMENTATION_MATRIX.md), [independent audit](docs/INDEPENDENT_AUDIT.md), [acceptance results](docs/ACCEPTANCE.md), [provider comparison](docs/PROVIDER_AUDIT.md), [architecture](docs/ARCHITECTURE.md), [development tools](docs/TOOLING.md), [security](docs/SECURITY.md) and [operating guide](docs/OPERATIONS.md). [STATUS.md](STATUS.md) tracks every verification run. All automated offline suites, E2E workflows, and simulation stress checks run with `$0` spend; live multi-day discovery benchmarks, and live employer portal writes remain unverified. The [Google checks](docs/LIVE_VERIFICATION.md) cover Gmail sign-in, access and renewal. Calendar is optional.
