# CareerOS AI — Operations & Deployment Guide

> **Note:** Detailed launch, backup, scheduling, and hosted deployment steps will expand as Phases 1–6 are implemented and verified.

## 1. Local Development Requirements (Windows & POSIX)
- Python 3.12+ (`.venv`)
- Node.js 20+ (frontend build/dev)
- Zero external API keys required for default Free Live + Demo mode.

## 2. Daily Schedule Policy (IST Defaults)
- **06:00 IST (`Asia/Kolkata`)**: Daily job discovery & verification across enabled active sources within budget.
- **08:00 IST (`Asia/Kolkata`)**: Daily career briefing compilation (surfaces delays or partial-provider failures transparently).
- **Important Local-Mode Warning:** When running locally on your PC, scheduled runs execute **only while your computer is awake and the CareerOS server process is running**. Missed runs during downtime are handled by the configurable missed-run recovery policy (`run_once_on_startup` or `skip_until_next_window`) inside `CentralOrchestrator`.

## 3. Adding a New Job Source Safely
1. Register a `Source` adapter implementing `DiscoveryAdapter` in `backend/careeros/agents/discovery/adapters/`.
2. Set `status="quarantined"` for any newly discovered unreviewed domain until SSRF, robots/terms, and output parsing checks pass and user approval promotes it to `active`.
3. Never configure adapters that bypass CAPTCHAs, login walls, or anti-bot WAFs.

## 4. Backup, Restore & Deletion
- Use Settings -> Backup & Restore (`/api/ops/backup`, `/api/ops/restore`) or copy `data/careeros.db` + `data/uploads/` while paused.
- Deletion (`DELETE /api/profile`) purges personal profile, resumes, applications, approvals, and artifacts cleanly.
