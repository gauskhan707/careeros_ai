# CareerOS AI — Provider, Repository & API Audit

> **Audit Date:** 2026-12-15 (Phase 0 Baseline; updated with Phase 7 benchmark metrics later)
> **Methodology:** Every repository, public API, and ATS board below was independently verified via GitHub REST metadata, documentation review, and live HTTP requests without paid API keys or anti-bot evasion. Claims from marketing pages or older references were not assumed true unless verified.

---

## 1. Environment & Credential Inventory (Phase 0)

| Item | Observed Status | Decision |
|---|---|---|
| OS / Shell | Windows 11 (Build 26100), PowerShell 5.1 | Provide Windows-native PowerShell commands alongside POSIX/Docker commands |
| Python | 3.12 (`C:\Users\shahn\AppData\Local\Python\pythoncore-3.12-64\python.exe`) and 3.14.6 | Pin `.venv` to Python 3.12 for maximum wheel stability |
| Node.js / npm | Node `v24.21.0`, npm `11.19.0` | React 19 + TypeScript + Vite frontend |
| PostgreSQL | Local `postgresql-x64-18` service running; `psql 18.4` | Default zero-setup SQLite (`./data/careeros.db`) with full SQLAlchemy/Alembic compatibility for PostgreSQL via `CAREEROS_DATABASE_URL` |
| Docker | Not installed in CLI | Include `Dockerfile` + `docker-compose.yml` for optional hosted/container deployment |
| Paid Job / LLM API Keys | None configured (`OPENAI_API_KEY`, `GEMINI_API_KEY`, `EXA_API_KEY`, `BRAVE_API_KEY`, `THEIRSTACK_API_KEY`, `JSEARCH_API_KEY`, `ADZUNA_*` all unset) | Run zero-cost live public APIs + deterministic local matching/drafting by default; keep keyed adapters cleanly isolated and disabled unless keys are provided |

---

## 2. Candidate Open-Source Repositories Audit

| Candidate Repo | Stars / Last Push (Observed) | License | Primary Language | Audit Findings & Reuse Decision |
|---|---|---|---|---|
| `ever-co/jobs` (`ever-co/ever-jobs`) | 144 / `2026-12-14` | MIT | TypeScript (NestJS) | **Architecture reference only.** Inspection of `/packages` via GitHub Contents API showed 5 top-level packages rather than 160 ready-to-import Python connectors; TypeScript/NestJS stack does not fit a single Python monolith without adding Node backend runtime overhead. Adopt its modular `source-*` adapter boundary pattern in Python. |
| `strelov1/freehire` (`freehire.me`) | 4,015 / `2026-12-15` | MIT | Go | **LIVE API INTEGRATED (Primary India + Global Aggregator).** Exposes free unauthenticated JSON API `https://freehire.me/api/v1/jobs/search` (`10.36M+` indexed direct career/ATS postings; `123,789` India "Data Scientist" results, `86,093` India "AI Engineer" results observed live). Note: `/api/v1/jobs` ignores query filters (`ignored_params`), whereas `/api/v1/jobs/search?q=...&countries=in` actively filters! Store `url` and `apply_url` safely, and check redirects rather than assuming direct employer link. |
| `Himalayas-App/remote-jobs-api` | 3 / `2026-12-11` | `NOASSERTION` (public JSON API) | TypeScript | **LIVE API INTEGRATED (Remote & Eligibility-Rich).** HTTP 200 live (`124,879` total jobs). Both `/jobs/api` and `/jobs/api/search?q=...` work without keys. Provides explicit `locationRestrictions` and `timezoneRestrictions`, ideal for distinguishing India-eligible remote vs restricted remote. |
| `zzn199216/worldrole-mcp` | 13 / `2026-10-30` | MIT | Python | **Pattern reference (MCP & visa-sponsorship tagging).** Useful design for categorizing visa/relocation vs remote eligibility; CareerOS implements native Tier-9 relocation tagging and MCP/HTTP tool endpoints directly. |
| `speedyapply/JobSpy` | 5,055 / `2026-11-20` | MIT | Python | **REJECTED FOR AUTOMATIC DEFAULT USE (Compliance & Anti-Bot Risk).** Scrapes LinkedIn, Indeed, Glassdoor, ZipRecruiter, Naukri via reverse-engineered endpoints that trigger HTTP 429/Cloudflare blocks and violate platform Terms of Service. Excluded to obey the "no unsupported scraping / no anti-bot evasion" requirement. |
| `exa-labs/exa-mcp-server` | 5,335 / `2026-12-13` | MIT | TypeScript | **OPTIONAL KEYED ADAPTER (Disabled by default).** Exa offers `$10`/mo starter free credits without a credit card (~2,500 lite searches/mo), but requires an API key (`EXA_API_KEY`). Adapter stubbed behind explicit key + budget gate. |
| `assafelovic/gpt-researcher` | 31,184 / `2026-11-28` | Apache-2.0 | Python | **Pattern reference only.** Heavy multi-LLM autonomous research pipeline; redundant if run as a separate orchestrator. Borrow structured source-evidence tracking pattern for Worker 6 (deep research). |
| `bytedance/deer-flow` | 86,486 / `2026-12-15` | MIT | Python | **Pattern reference only.** General SuperAgent harness; would introduce redundant orchestration complexity. |
| `career-ops-hq/career-ops` | 88,672 / `2026-12-15` | MIT | JavaScript | **Pattern reference.** Scoring rubrics and ATS CV/cover-letter generation patterns. |
| `agentfirsthq/jobsearchos` | 4 / `2026-12-09` | MIT | Python | **Pattern reference.** Hard-filter before rubric scoring, local SQLite CRM pipeline, and MCP-parity endpoints. |
| `applypack/applypack` | 40 / `2026-12-14` | MIT | TypeScript | **Pattern reference.** Truthful resume keyword gap inspection & no-fabrication cover letter guardrails. |
| `DaKheera47/job-ops` | 4,306 / `2026-12-02` | `NOASSERTION` | TypeScript | **Pattern reference.** Pipeline state tracking. |
| `nturl/openapply` | 10 / `2026-12-14` | MIT | TypeScript | **Pattern reference.** Truth-guard warnings and visible human-approved browser pre-fill design. |
| `Orbitumaiopensource/Orbitapply` | 1 / `2026-07-14` | `NOASSERTION` | JavaScript | **Skipped.** Stale/low-adoption relative to OpenApply/Relay. |
| `getyak/apply-agent` (Relay) | 2 / `2026-12-14` | MIT | TypeScript | **Pattern reference.** Evidence-backed job search and human control over facts. |
| `ravinpandey/jobpilot-agent` | 0 / `2026-06-17` | MIT | Python | **Pattern reference.** FastAPI + SQLAlchemy profile feedback loop. |
| `Vectormike/findmeajob` | 3 / `2026-11-11` | MIT | Python | **Pattern reference.** End-to-end case tracking. |
| `Ayege/job-hunt-agents` | 5 / `2026-12-10` | Apache-2.0 | Python | **Security reference.** OWASP LLM/Agentic Top 10 threat mapping, URL verification before scoring, visa/relocation filtering. |

---

## 3. Live Discovery Sources & ATS Feeds Audit

### A. Active Free / Permitted Live Sources (Zero Cost, No Keys Required)

| Source Key | Endpoint Verified Live | HTTP / Latency Observed | India & AI/DS Coverage | Terms & Guardrails |
|---|---|---|---|---|
| `freehire` | `https://freehire.me/api/v1/jobs/search` | HTTP 200 | **High** (`123k+` India Data Scientist, `86k+` India AI Engineer across `hirist`, `jibe`, direct career pages) | Public REST API (`strelov1/freehire`). Respect rate limits; preserve original source attribution and inspect redirect URLs safely. |
| `himalayas` | `https://himalayas.app/jobs/api/search` & `/jobs/api` | HTTP 200 (322ms) | **High for Remote** (`124,879` total; explicit `locationRestrictions` & `timezoneRestrictions`) | Public JSON API. Filter/classify `locationRestrictions` explicitly so country-restricted roles are never mislabeled India-eligible. |
| `remotive` | `https://remotive.com/api/remote-jobs` | HTTP 200 (274ms) | **Medium** (Remote tech/data roles; `candidate_required_location`) | **Strict Terms:** Must link back to Remotive URL, cite Remotive as source, do NOT republish to third-party boards, limit polling (`<= 4x/day`, never `> 2 req/min`). Enforced via adapter rate/cache policy. |
| `jobicy` | `https://jobicy.com/api/v2/remote-jobs` | HTTP 200 (1416ms) | **Medium** (Remote; note `geo=india` returns broader APAC/Europe items — verify `jobGeo` explicitly!) | Must credit Jobicy and link redirect to original URL. |
| `remoteok` | `https://remoteok.com/api` | HTTP 200 (4353ms) | **Medium** (Global remote tech/AI; `location` field) | Must link back with follow & credit Remote OK; do NOT use Remote OK logo. |
| `workingnomads` | `https://www.workingnomads.com/api/exposed_jobs/` | HTTP 200 (2098ms) | **Low-Medium** (Remote curated tech/data) | Cache responses; keep attribution link. |
| `arbeitnow` | `https://www.arbeitnow.com/api/job-board-api` | HTTP 200 (717ms) | **Low for India; Good for Tier 9 EU Relocation/Visa** (`visa_sponsorship` & remote fields) | Public JSON feed; tag Tier 9 unless India-remote confirmed. |
| `weworkremotely` | `https://weworkremotely.com/remote-jobs.rss` | HTTP 200 (671ms) | **Medium** (Remote programming/data RSS) | Parse safely with `defusedxml` (XXE protection). |
| `hn_hiring` | `https://hn.algolia.com/api/v1/search_by_date` | HTTP 200 (708ms) | **Medium** (Startup/AI/LLM engineering threads) | Public Algolia HN API; parse thread comments into structured candidates with `unknown` eligibility unless explicitly stated. |
| `greenhouse_direct` | `https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true` | HTTP 200 (701ms) | **High** — verified live: `groww` (9 India), `databricks` (791 / 118 India+Remote), `stripe` (736 / 165 India+Remote), `anthropic` (718 / 70 India+Remote), `coinbase` (229), `cloudflare` (556), `mongodb` (447), `gitlab` (232), `scaleai` (165), `airtable` (11). (Note `razorpay`, `postman`, `phonepe`, `swiggy`, `zepto` returned 404 on Greenhouse). | Official public Job Board JSON API; **listing access does NOT grant automated submission permission**. |
| `lever_direct` | `https://api.lever.co/v0/postings/{slug}?mode=json` | HTTP 200 | **High** — verified live: `meesho` (63 / 62 India), `cred` (8 / 7 India), `paytm` (191 India), `palantir` (310). | Official public Postings JSON API. |
| `ashby_direct` | `https://api.ashbyhq.com/posting-api/job-board/{slug}` | HTTP 200 | **High for AI startups** — verified live: `sarvam` (45 India AI!), `elevenlabs` (90 / 21 India+Remote), `perplexity` (147), `openai` (907), `cohere` (117), `linear` (31). | Official public Ashby posting JSON API. |
| `smartrecruiters_direct` | `https://api.smartrecruiters.com/v1/companies/{slug}/postings?country=in` | HTTP 200 (430ms) | **High enterprise India** — verified live: `BoschGroup` (`690` India postings), `NielsenIQ` (live India postings). | Official public Posting API with native `country=in` query filter! |

### B. Optional Keyed / Paid Providers (Implemented as Gated Adapters, Disabled Without Keys)

| Source Key | Status | Pricing / Free Tier Notes | Blocker / Requirement |
|---|---|---|---|
| `adzuna` | Disabled until keyed | Free personal/eval `ADZUNA_APP_ID` + `ADZUNA_APP_KEY`, supports `country=in` | User must register free Adzuna developer key (no card required) |
| `exa` | Disabled until keyed | Starter: `$10`/mo free credits (no card required); ~$4/1k lite searches | User must add `EXA_API_KEY` |
| `brave_search` | Disabled until keyed | `$5`/mo promotional credits, **requires credit card at sign-up** | User must supply `BRAVE_SEARCH_API_KEY` |
| `jsearch` | Disabled until keyed | RapidAPI free trial ~200 req/mo; paid plans above | User must supply `JSEARCH_API_KEY` |
| `theirstack` | Disabled until keyed | Paid credit model (`$19`/mo for 1,500 credits+) | User must supply `THEIRSTACK_API_KEY` |
| `hirebase` | Disabled until keyed | Enterprise/Apify API agreement | Deferred unless user provides key |

### C. Restricted Indian Portals (Disabled / Attribution-Aware)

| Portal | Status | Reason |
|---|---|---|
| Naukri, LinkedIn, Indeed, Foundit, Instahyre, Cutshort, Internshala, Unstop, Shine | **Direct scraping disabled by policy** | No free open official search API; active anti-bot protections (Cloudflare/Akamai/login walls) and ToS restrictions against automated scraping. **Workaround:** `freehire` already surfaces legitimate aggregated listings from boards like `hirist` and company ATS career sites, plus users can manually paste a job URL/JD into CareerOS AI to evaluate, tailor materials, and track applications! |

---

## 4. Python Dependency & License Audit

All core dependencies selected for `.venv` use permissive open-source licenses (`MIT`, `BSD`, `BSD-3-Clause`, `Apache-2.0`, `PSF`):
- Web/API: `fastapi` (MIT), `uvicorn` (BSD-3-Clause), `pydantic` (MIT), `httpx` (BSD-3-Clause)
- Database & Migrations: `sqlalchemy` (MIT), `alembic` (MIT)
- Document Parsing & ATS Export: `pypdf` (BSD-3-Clause), `pdfplumber` (MIT), `python-docx` (MIT), `reportlab` (BSD) — *intentionally avoided PyMuPDF (`fitz`) due to AGPL licensing*
- Security & Safe Parsing: `cryptography` (Apache-2.0/BSD), `defusedxml` (PSF), `beautifulsoup4` (MIT)
- Scheduling & Numeric Vector Matching: `apscheduler` (MIT), `numpy` (BSD-3-Clause)
- Vulnerability Check (`pip-audit`): Upgraded `fastapi==0.168.1`, `cryptography==51.0.1`, `pypdf==7.4.0`, `pdfplumber==0.11.11`, `python-multipart==0.0.34`, `python-dotenv==1.2.4`, `pytest==9.2.0` -> **`No known vulnerabilities found`**.

---

## 5. Phase 7 Empirical Live Provider Benchmark (`2026-12-15`)

Executed `scripts/run_provider_benchmark.py` with identical target roles (`Data Scientist`, `Data Analyst`, `ML Engineer`, `AI Engineer`, `Generative AI`), synthetic 6-month India profile fixture, `max_per_source=25`, and `$0.00` spend cap:

| Source Key | Status | Fetched | Unique New | Dupes | India / Eligible Geo | Junior-Friendly (<=2y or Unspec.) | Missing Salary | Missing Date | Latency (ms) | Cost (USD) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `freehire` | `success` | 25 | 24 | 1 | 25 | 21 | 25 | 0 | 1,353 | $0.00 |
| `himalayas` | `success` | 25 | 25 | 0 | 1 | 15 | 18 | 0 | 215 | $0.00 |
| `remotive` | `success` | 1 | 1 | 0 | 1 | 0 | 1 | 0 | 307 | $0.00 |
| `jobicy` | `success` | 25 | 25 | 0 | 1 | 6 | 25 | 0 | 1,979 | $0.00 |
| `remoteok` | `success` | 2 | 2 | 0 | 0 | 1 | 2 | 0 | 6,823 | $0.00 |
| `workingnomads` | `success` | 6 | 6 | 0 | 0 | 3 | 6 | 0 | 2,357 | $0.00 |
| `weworkremotely` | `success` | 2 | 2 | 0 | 2 | 0 | 2 | 2 | 368 | $0.00 |
| `arbeitnow` | `success` | 14 | 14 | 0 | 0 | 6 | 14 | 0 | 533 | $0.00 |
| `greenhouse_direct` | `success` | 25 | 18 | 7 | 4 | 7 | 25 | 0 | 8,233 | $0.00 |
| `lever_direct` | `success` | 14 | 14 | 0 | 12 | 7 | 14 | 0 | 4,849 | $0.00 |
| `ashby_direct` | `success` | 16 | 16 | 0 | 3 | 4 | 16 | 0 | 696 | $0.00 |
| `smartrecruiters_direct` | `success` | 5 | 5 | 0 | 5 | 2 | 5 | 0 | 1,156 | $0.00 |
| `hn_hiring` | `success` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 978 | $0.00 |
| `adzuna`, `exa`, `brave_search`, `jsearch`, `theirstack` | `blocked_no_credentials` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | $0.00 |

### Aggregate Benchmark Metrics (Observed)
- **Canonical Vacancies Created:** `152` from `160` source evidence records (`5.0%` deduplication overlap across `freehire` + `greenhouse_direct`)
- **Verification Split:** `53` `verified_open` (direct ATS feeds) · `99` `probably_open` (public aggregator boards)
- **Eligibility Breakdown (vs 6-month India profile):** `27` `eligible` · `4` `potentially_eligible` · `14` `unknown` · `107` `ineligible`
- **Top-20 Recommended Spot-Check (Calibrated Run):**
  - Exact Tier progression observed: Tier 2 Worldwide Remote (`Supabase` FinOps Data Engineer) -> Tier 3 Mumbai (`Protiviti`, `Pharmanovia`, `TruNativ`) -> Tier 4 Pune (`Flexi Careers`, `NielsenIQ`) -> Tier 5 Hyderabad (`DAZN`, `Bell Techlogix`) -> Tier 6 Bengaluru (`Databricks` AI Engineer, `Shuru`, `potpie ai`, `Zorba`, `Meesho`, `CRED`, `Snabbit`).
  - Spot-check precision: `18 / 20` (`90%`) genuinely appropriate early/mid Data/AI/ML roles; `2 / 20` (`Data Scientist III` and `AM/M - Risk Analytics` at Meesho) surfaced because level-suffix Roman numerals (`III`) and shorthand (`AM/M`) were not yet mapped to senior level floors — documented as a clear next calibration improvement.
- **Total Run Cost:** **$0.00** (all 13 free sources operational; paid/keyed providers visibly marked `blocked_no_credentials`).

