# Provider decisions and live measurement

The 21 December limited active-default run used ten outbound requests. Himalayas contributed 25 rows, Greenhouse 25 and We Work Remotely two. The other seven adapters were budget-limited and Greenhouse was partial. The 52 records contained 25 feed-confirmed and 27 probable openings. Three met the historical automated screening proxy. This proxy does not certify a junior full-time match. Compare the different sample sizes and coverage before interpreting the older baseline below. See [release review](RENDER_REVIEW.md).

See the [19 December activation checks](LIVE_VERIFICATION.md) for the later 15-feed read using a full-time DS/ML preference. The original benchmarks used different targets, limits and filters.

The December 19 follow-up used synthetic responses only. In a fresh configuration the combined search plans ten public adapters. Arbeitnow belongs to the separately gated international workflow. Registry entries, employer boards, index queries and successful source reads are different counts. The 15 India portals are index targets. They do not imply 15 direct API integrations. No new live vacancy or pricing comparison was conducted.

Measured on 15 December 2026, IST. Use [the acceptance ledger](ACCEPTANCE.md) for the distinction between live data and test fixtures. The application does not need a Codex account.

## Results at a glance

| Run | Canonical / evidence | Verified / probable / unknown open | Eligible / stretch / unknown / ineligible | Screened |
| --- | --- | --- | --- | --- |
| Antigravity e5ecab0, repeated independently | 152 / 160 | 53 / 99 / 0 | 27 / 4 / 14 / 107 | no comparable definition |
| Exploratory, 15 feeds at 15:16:35 UTC | 228 / 228 | 80 / 140 / 8 | 36 / 18 / 35 / 139 | 41 |
| Final defaults, 11 feeds at 15:23:26 UTC | 213 / 213 | 86 / 118 / 9 | 34 / 18 / 44 / 117 | 43 |

The independent repeat reproduced the reported baseline counts. Default discovery returned 61 more canonical rows (+40.1%), 33 more direct-feed confirmations and 21 more eligible or stretch assessments. These differences include feed changes, different ranking and deduplication rules, and changing inventory. They are not a controlled estimate of additional hires or unique employers. The final unknown eligibility share was 44/213 (20.7%), up from 14/152 (9.2%). Missing details and unresolved country, timezone and sponsorship questions stay visible. The original 18/20 relevance claim lacks individual labels.

### Protocol

From the project root, with the project environment installed, run `.\.venv\Scripts\python.exe scripts/run_provider_benchmark.py --active-only`. Without that option the benchmark explicitly includes the four optional free feeds. Each invocation starts an empty temporary SQLite database, seeds a synthetic profile, removes its sample vacancies and runs discovery and matching. Keep raw output in private storage. It contains untrusted excerpts and source URLs. Avoid repeated broad runs within provider cooldowns. Limits are scoped to that isolated database.

- Five target roles were Data Scientist, Data Analyst, ML Engineer, AI Engineer and Generative AI / LLM / RAG Engineer. The final term is simplified for search. The same synthetic candidate has six confirmed employment months, India authorization and a separate project and internship.
- Search all nine tiers. India and worldwide Freehire use geographic facets. JobsForce uses a recency window. Himalayas uses the India filter. Employer boards, public feeds and hiring threads have different server-side filters and pagination. Apply the common local ranking and cap at 25 records and 10 outbound requests per adapter. Defaults for an interactive dashboard run use a smaller page budget. Requests include details, redirects and retries. No authenticated queries, pay-per-use actions or résumé uploads to providers.
- A screened row is eligible or potentially eligible, in a recognized title family, probable or verified open and posted within 0–30 days or undated. This proxy includes stretch matches. A remote signal counts only India or explicit international availability including India. Geographic coverage ignores other eligibility checks. Junior counts a known minimum of at most two years, including explicit internship/fresher signals. The original measure counted missing experience. Direct verification means observed in a current employer job-board response. A future closing date, aggregate, URL or HTTP status alone cannot verify a role.
- The final run ended at 15:24:07 UTC, elapsed 41.27 seconds. All 11 adapters succeeded, 52 requests, zero reported rate-limit or adapter failures, USD 0 provider fees. The broader run saw 14 successes and one partial Ashby timeout. Single runs cannot establish an uptime percentage. Missing salary affected 174/213 (81.7%). All rows had provider dates. 111 were 0–7 days old and 51 were 8–30 days old. A new feed observation may represent a repost.
- Apparent duplicate rate was 5% at baseline and 0% on the final sample. The latter means no merges among the selected rows. It cannot exclude syndication, anonymous employer duplicates or multiple location variants. Exact shared requisition, URL, conflicting locations and repeat shortlists are covered separately in tests.
- Local API cost per screened row was USD 0 for every nonzero yield. It is undefined for zero-yield feeds. Compute, connectivity and time reviewing applications are excluded. No conversion estimate is available.

### Final provider measurements

Each field is a count except time in milliseconds and tier breakdown. India excludes international remote. Remote includes both India and explicitly eligible international remote. Exclusive counts screened jobs with a single observed provider. Tier cells show tier number × screened rows.

| Adapter | Calls | Unique | Screened | Exclusive | India | Remote | Junior | Verified | 0–7d | 8–30d | No pay | ms | Tiers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| freehire | 5 | 25 | 13 | 13 | 25 | 1 | 6 | 0 | 25 | 0 | 25 | 37015 | 1×1, 3×2, 4×4, 6×3, 7×1, 8×2 |
| himalayas | 5 | 25 | 1 | 1 | 10 | 12 | 4 | 0 | 9 | 16 | 11 | 3544 | 1×1 |
| weworkremotely | 1 | 2 | 0 | 0 | 0 | 2 | 0 | 0 | 1 | 0 | 2 | 958 | — |
| arbeitnow | 1 | 16 | 1 | 1 | 0 | 0 | 1 | 0 | 16 | 0 | 16 | 2203 | 9×1 |
| greenhouse_direct | 10 | 25 | 2 | 2 | 6 | 0 | 0 | 25 | 8 | 9 | 25 | 22098 | 3×1, 6×1 |
| lever_direct | 4 | 25 | 2 | 2 | 15 | 0 | 6 | 25 | 3 | 2 | 25 | 23130 | 6×2 |
| ashby_direct | 4 | 25 | 0 | 0 | 8 | 0 | 6 | 25 | 4 | 3 | 25 | 3795 | — |
| smartrecruiters_direct | 10 | 11 | 1 | 1 | 11 | 0 | 1 | 11 | 5 | 2 | 11 | 3721 | 8×1 |
| hn_hiring | 2 | 9 | 0 | 0 | 0 | 2 | 1 | 0 | 4 | 5 | 9 | 3060 | — |
| freehire_remote | 5 | 25 | 1 | 1 | 0 | 14 | 1 | 0 | 23 | 2 | 25 | 24493 | 2×1 |
| jobsforce_india | 5 | 25 | 22 | 22 | 25 | 11 | 17 | 0 | 13 | 12 | 0 | 2819 | 1×9, 3×1, 5×1, 8×11 |

Screened totals by priority were 11 remote India, 1 international remote, 4 Mumbai metro, 4 Pune, 1 Hyderabad, 6 Bangalore, 1 Delhi NCR, 14 elsewhere in India and 1 relocation. International and Delhi NCR results remain thin. JobsForce produced 22 of the 43. Many are anonymous recruiting clients with similar city-specific internship summaries. Verify each employer and avoid fees. An agency row does not establish a unique named vacancy.

### Provider selection

| Evidence and authorized interface | Decision |
| --- | --- |
| [Freehire API](https://freehire.me/docs/api) and [repository](https://github.com/strelov1/freehire) | Keep separate India and remote/global queries under a common rate ledger. A generic remote search screened zero on the broad run. The global facet improved specificity. No verified basis for treating 486 advertised upstream sources as independent accessible feeds. |
| [JobsForce India](https://jobsforceindia.com/developers) | Added public regional, fresher and internship API. Preserve agency attribution, per-month pay units and posting links. Show confidential clients as such. |
| [Himalayas](https://himalayas.app/docs/remote-jobs-api) | Keep for country and timezone evidence. Queries can return roles with no explicit country evidence. |
| [Greenhouse](https://docs.greenhouse.io/job-board.html), [Lever](https://github.com/lever/postings-api), [Ashby](https://developers.ashbyhq.com/docs/public-job-posting-api), [SmartRecruiters](https://developers.smartrecruiters.com/docs/posting-api) | Keep public GET-only boards. Resolve up to eight SmartRecruiters details per pass. No internal postings, ATS write, employer credentials or form automation. Ashby adds startup visibility and current verification, even though it contributed zero screened matches in this sample. |
| [HN Algolia](https://hn.algolia.com/api), [Arbeitnow](https://www.arbeitnow.com/blog/job-board-api), [We Work Remotely RSS](https://weworkremotely.com/remote-job-rss-feed) | Keep hiring signals, European relocation leads and limited complementary RSS coverage. HN comments stay unknown. WWR returned two rows with zero screened in each final comparison. Reassess after a week. |
| [Remotive](https://github.com/remotive-com/remote-jobs-api), [Jobicy](https://jobicy.com/jobs-rss-feed), [Remote OK](https://remoteok.com/api), [Working Nomads](https://www.workingnomads.com/api/exposed_jobs/) | Default off on new registries. Broad comparison returned respectively 0, 15, 0 and 7 canonical rows, zero screened for all four. Existing choices persist. Preserve attribution, check terms before enabling or republishing, observe cooldowns. |
| [Ever Jobs](https://github.com/ever-co/jobs) and [JobSpy](https://github.com/speedyapply/JobSpy) | Reference implementations only. Ever's 160+ claim mixes implementations and access requirements. JobSpy includes scraping of restricted boards. No blanket authorization or defensible incremental India count. No clone, runtime service or live benchmark. |
| [Exa](https://exa.ai/pricing), [Brave Search](https://brave.com/search/api/), [TheirStack](https://theirstack.com/en/pricing), [JSearch](https://www.openwebninja.com/api/jsearch), [Adzuna](https://developer.adzuna.com/overview), [Hirebase](https://www.hirebase.org/) | Potential deep-web, employer and international coverage. API key or account required. Exa advertises search from USD 4 per 1,000 requests. Brave uses credits. TheirStack charges by credits and returned data. Plan limits and resale terms require account-specific review. No paid tests, no comparative yield assigned. Runtime keyed entries remain disabled even with keys. |
| [WorldRole](https://github.com/zzn199216/worldrole-mcp), [Google](https://developers.google.com/custom-search/v1/overview), [Workable](https://workable.readme.io/reference/jobs), Workday | No extra tool server or account. Google Custom Search is closed to new customers. Workable's account API requires scope. No tenant-specific Workday permission verified. Use authorized links and pasted text. |
| Naukri, LinkedIn, Indeed, Foundit, Instahyre, Cutshort, Hirist, Internshala, Unstop, Shine, Wellfound, regional and campus portals | Manual watch list. Imported postings carry user evidence only. No assumption of direct access from a third-party index. |

### Manual validation

The reviewer used role, summary, source, place, stated minimum and dates in the final saved sample. This is an engineering triage exercise with one reviewer. It does not verify private employer requirements. The new default Target roles filter was replayed on the same 213 records using `is_target_role` and the recorded titles. 175 remained, including 28 eligible and 18 stretch rows. The API filter was exercised separately against seeded DB records. The broad result had an unrelated creative survey and firmware training in its first 20. Those no longer appear in the focused list.

A positive junior label requires a relevant role, India-compatible signal and explicit junior, intern, graduate or fresher evidence consistent with six months. A gap indicates a higher minimum or a clearly advanced task. Unclear means the excerpt does not resolve seniority. Scores did not decide the labels.

| Rank | Location / role | System | Junior label and basis |
| ---: | --- | --- | --- |
| 1 | Agra / Data Analyst Intern | eligible | Yes · internship, 0–1 year |
| 2 | Guwahati / Junior Data Scientist | eligible | Yes · junior internship, up to two years |
| 3 | Bhubaneswar / Junior Data Analyst | eligible | Yes · junior, up to two years |
| 4 | Ajmer / Junior Data Analyst | eligible | Yes · remote intern, freshers |
| 5 | Moradabad / Data Analyst Intern | eligible | Yes · internship, 0–1 year |
| 6 | Pune / Data Analyst Intern | eligible | Yes · internship, recent graduates |
| 7 | Delhi / NCR / Business Analyst- Intern | eligible | Yes · fresher MIS and variance analysis |
| 8 | Kalyan-Dombivli / Data Analyst Intern | eligible | Yes · students or recent graduates |
| 9 | Mangaluru / Data Scientist | stretch | Gap · 2–4 years |
| 10 | Bhopal / Healthcare Data Analyst | stretch | Gap · 2–5 years, Bhopal remote |
| 11 | Remote (India) / Blockchain Reference Data Analyst | stretch | Gap · two-year minimum |
| 12 | Worldwide / Data Analyst – Offsite Search Optimization | eligible | Unclear · SEO analytics, no junior evidence |
| 13 | Remote / AI Trainer (ML Engineering) | eligible | Gap · prior ML training or model evaluation expected |
| 14 | Mumbai / Evergreen - AI Engineer, AI FDE | eligible | Unclear · evergreen customer-facing engineering, check level |
| 15 | Mumbai / Data Analyst Intern | eligible | Yes · internship, 0–1 year |
| 16 | Mumbai / Data Analyst | stretch | Gap · typically 2–5 years |
| 17 | Mumbai / Business Analyst | stretch | Gap · 2–3 years |
| 18 | Indore; Hyderabad; Pune; MP / AI/ML Engineer - Generative AI | eligible | Unclear · Azure engineering and deployments |
| 19 | Noida; Pune; Bengaluru / Data Scientist | eligible | Unclear · mentorship mentioned, check seniority |
| 20 | Hyderabad; Pune; Bengaluru / Hiring MLOps Engineer | eligible | Unclear · serverless and CI/CD experience |

Explicit junior relevance was **8/10 and 9/20**. Five further roles require seniority verification and six have a gap. All five numeric two-year gaps were labeled stretch. Among the 15 predicted eligible rows, nine have direct junior support, one appears overlevel and five are unresolved. Conditional precision on the ten adjudicable eligible rows is 9/10. Counting all unresolved rows as unsupported gives 9/15. Employer-confirmed eligibility precision is unavailable. The older 18/20 used an unspecified, broader definition.

Additional tier checks found a Hyderabad junior listing with an upper bound, a Bangalore AI consulting role with the same requisition text as a Mumbai posting, a Gurugram 0–1 year on-site AI job, a Ranchi internship and a Paris AI scientist vacancy. The Paris role requires independent visa and seniority checks. Multiple location variants can survive deduplication even when they share a hiring process. Confirm the original employer link before recording any submission.

### Maintaining the registry & Section 2 additions (`S01`–`S06`, `S05` OSS/API Audit)

- Full source metadata catalog resides in `backend/careeros/agents/discovery/inventory.py` (`COMPLETE_SOURCE_INVENTORY`), preserving all 15 India shortlist portals + wider web search + Instahyre, Hirist, Unstop, Youth4work (`manual_only` audited), all 15 existing feeds, and international sources (`sweden_jobsearch` CC0 public API, `norway_nav` keyed, `workable_direct` public widget GET, `usajobs` keyed with US-citizenship enforcement, `reed_uk` keyed, `jooble` keyed, multi-country `adzuna` `in,gb,de,nl,ca,au,sg`, plus `manual_only` Make it in Germany, EURES, Job Bank Canada, SEEK, Careerjet, LinkedIn/Indeed/Glassdoor/Wellfound Worldwide). All new international sources keep `international_discovery_enabled=False` by default and are offline-tested via mocked HTTP transports (`test_section2_sources_intl.py`); live execution remains unverified until explicitly permitted.
- **S05 Open-Source & Search API Evaluation Decisions:**
  - **Tavily / Brave Search API:** Reused & hardened through `orchestrator/engine.py` + atomic reservation/settlement ledger (`orchestrator/ledger.py`, zero silent paid fallback).
  - **Ever Jobs (`ever-co/jobs` vs `ever-co/ever-jobs`, MIT):** Pattern-audited; excluded at runtime (NestJS monorepo & includes prohibited scraping connectors).
  - **JobSpy:** Permanently skipped (`ToS` / anti-scraping risk).
  - **WorldRole, Career-Ops (MIT), ApplyPack, Reactive Resume (MIT), GPT Researcher, DeerFlow:** Pattern-audited only; excluded at runtime to keep single modular Python architecture cleanly inspectable.
  - **JobOps (`AGPLv3 + Commons Clause`):** Skipped on licensing incompatibility.
- **Q03 Offline Frozen-Corpus Comparison (Old Baseline vs DS/ML Preset):** On an offline reproducible 240-row frozen corpus (`test_section8_q02_q03_gates.py`, `$0` spend), switching from the broad `legacy_baseline` preset to the strict Junior Full-Time DS/ML preset (`ds_ml_preset`, `30/25/20/15/10` with default keyword/type exclusions) eliminated `analyst`/`BI`/`MIS`/`intern`/`contract`/`senior`/`US-only` false matches, achieving `>= 16/20` top-20 junior DS/ML relevance, `100%` (`30/30`) eligible precision across the returned queue, and `<= 2%` duplicate rate (`0` false merges across tracking/query variants). Live multi-day re-benchmarking against external feeds remains blocked pending explicit user authorization.

Use Sources & Discovery to add a public tenant URL or review an automatically proposed board. Only Greenhouse, Lever, Ashby, SmartRecruiters, and Workable public GET boards execute directly; Workday links quarantine strictly for manual review (`workers.py`). Board approval is bound to the source and canonical tenant URL. Repeat live benchmarks only when authorized.
