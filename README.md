# CareerOS AI

> An India-first, local-first personal career intelligence, worldwide job discovery, evidence-based matching, and human-approved application platform.

CareerOS AI brings three specialized intelligent agents and a deterministic central orchestrator into one maintainable local web application:
1. **Agent 1 — Global Discovery & Deep Research:** Queries permitted free public job feeds & direct company ATS APIs (`Freehire India`, `Himalayas`, `Remotive`, `Jobicy`, `Remote OK`, `Working Nomads`, `We Work Remotely`, `Arbeitnow`, `Greenhouse`, `Lever`, `Ashby`, `SmartRecruiters`, `HN Who is Hiring`), quarantines newly discovered domains until approved, deduplicates conservatively while retaining all source links, and surfaces partial failures visibly.
2. **Agent 2 — Career Intelligence & Matching:** Evaluates mandatory constraints first (`eligible`, `potentially_eligible`, `unknown`, `ineligible`) with quoted evidence and timestamps—never assuming `"remote"` means India-eligible and never inflating academic projects into employment years—before computing explainable subscores (`Skills 30%`, `Experience 25%`, `Location 20%`, `Portfolio 15%`, `Alignment 10%`) and sorting by exact India-first geographic priority tiers 1–9.
3. **Agent 3 — Application & Career Management:** Prepares truthful tailored resumes (`.md`, ATS-readable `.docx`, and `.pdf`), unified diffs against your master résumé, cover letters, screening Q&A (flagging sensitive unknowns), interview prep briefs, and communication tracking—enforced by a cryptographic SHA-256 `ApprovalGate` with `dry_run=true` default.

---

## Quick Start (Beginner-Friendly — Windows PowerShell)

1. **Launch in one command:**
   ```powershell
   .\scripts\start_windows.ps1
   ```
   Or manually:
   ```powershell
   .\.venv\Scripts\alembic.exe upgrade head
   .\.venv\Scripts\uvicorn.exe careeros.main:app --host 127.0.0.1 --port 8000
   ```
2. Open **http://127.0.0.1:8000** in your browser.
3. **Upload your résumé** (PDF/DOCX/TXT/MD) under **Career Profile** -> confirm separated Employment, Internships, Projects, and Education -> save your preferences. *(Or click **Load 6M Sample Fixture** to explore safely using hypothetical sample data).*
4. Open **Sources & Discovery** -> click **Run Live Discovery Now** (or paste individual job URLs/descriptions into **Manual URL / Restricted Portal Import**).
5. Review ranked matches in **Opportunity Feed**, shortlist roles, generate tailored DOCX/PDF packages in **Applications & Approvals**, answer any flagged sensitive questions, and approve dry-run or manual submissions.

> **Important:** Automated daily scheduling (`06:00 IST` discovery / `08:00 IST` briefing) runs **only while your computer is awake and CareerOS AI is running** (unless deployed to an always-on host via `docker-compose.yml`). See [docs/OPERATIONS.md](docs/OPERATIONS.md).

---

## Live vs. Disabled Sources (Honest Status)

- **Active Free Live Sources ($0.00, No Keys Required):** `freehire`, `himalayas`, `remotive`, `jobicy`, `remoteok`, `workingnomads`, `weworkremotely`, `arbeitnow`, `greenhouse_direct`, `lever_direct`, `ashby_direct`, `smartrecruiters_direct`, `hn_hiring`.
- **Optional Keyed Sources (Disabled Until You Supply Keys in `.env`):** `adzuna` (`ADZUNA_APP_ID` + `ADZUNA_APP_KEY`), `exa` (`EXA_API_KEY`), `brave_search` (`BRAVE_SEARCH_API_KEY`), `jsearch` (`JSEARCH_API_KEY`), `theirstack` (`THEIRSTACK_API_KEY`), Google Gmail/Calendar OAuth (`GOOGLE_CLIENT_ID` + `GOOGLE_CLIENT_SECRET`).
- **Policy-Disabled Restricted Portals:** Automated scraping of `Naukri`, `LinkedIn`, `Indeed`, `Internshala`, `Unstop`, `Foundit`, `Shine` is disabled to respect Terms of Service and anti-bot controls; use `Freehire` (which surfaces legitimate public listings) or paste individual URLs into the **Manual URL / JD Inspector**.

---

## Running Tests & Audits

```powershell
# Backend unit, integration, security, ops & Playwright E2E tests
.\.venv\Scripts\python.exe -m pytest -v

# Linter & dependency CVE audit
.\.venv\Scripts\ruff.exe check backend/careeros backend/tests
.\.venv\Scripts\pip-audit.exe

# Frontend unit tests & production build
cd frontend; npm test; npm run build

# Reproducible live provider coverage benchmark
.\.venv\Scripts\python.exe scripts/run_provider_benchmark.py
```

---

## Known Limitations
- Paid LLM providers (`OpenAI`, `Anthropic`, `Gemini`) and paid search providers (`Exa`, `Brave`, `JSearch`, `TheirStack`) are disabled by default until keys and a non-zero monthly USD budget are explicitly configured; deterministic rule/TF-IDF matching and template synthesis run locally with zero cost.
- Unauthenticated ATS boards do not permit automated blind submission; assisted/manual package export + official apply links remain the safe default unless explicit authorized API submission is supported.
- Level-suffix Roman numerals (e.g., `Data Scientist III`) without explicit year counts in job descriptions may not trigger seniority floors without an explicit years mention.

---

## Documentation Map
- [Architecture & ADRs](docs/ARCHITECTURE.md)
- [Provider Audit & Phase 7 Empirical Benchmark](docs/PROVIDER_AUDIT.md)
- [Security & Privacy Architecture](docs/SECURITY.md)
- [Acceptance Test Matrix](docs/ACCEPTANCE.md)
- [Operations, Scheduling & Deployment](docs/OPERATIONS.md)
- [Contributor & Codex Audit Guide](AGENTS.md)
- [Living Implementation Status](STATUS.md)
