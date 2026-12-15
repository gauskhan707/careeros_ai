# CareerOS AI — Acceptance Test Matrix & Verification Ledger

This document maps every requirement in Section 9 of `CareerOS_AI_Codex_Master_Prompt.md` to automated tests and verified empirical checks.

| # | Requirement (Section 9) | Target Automated Test(s) | Status | Observed Evidence |
|---|---|---|---|---|
| 1 | Upload résumé once, confirm facts, set priorities, restart app & verify persistence; edit/export/delete; no real profile data in logs/Git | `test_profile_persistence.py` (Phase 1) | Pending | — |
| 2 | Synthetic 6-month profile sees junior/fresher roles; 5+ yrs strict flagged; flexible stretch role separate; project experience not misrepresented as employment | `test_matching_engine.py` (Phase 3) | Pending | — |
| 3 | US-only remote ineligible for India; remote without geo evidence stays unknown; explicit India eligibility cited; exact 9-tier geo order | `test_geo_and_eligibility.py` (Phase 2–3) | Pending | — |
| 4 | Multiple providers return same requisition -> 1 canonical record retaining all source evidence; similar distinct jobs stay distinct; unknown dates stay unknown; expired/withdrawn not `verified_open` | `test_dedup_and_verification.py` (Phase 2) | Pending | — |
| 5 | Provider timeout/rate limit/invalid output -> visible partial coverage, other providers run; restart resumes safely; retries don't duplicate; budget limits stop costly calls | `test_orchestrator_resilience.py` (Phase 2, 6) | Pending | — |
| 6 | Every recommendation has evidence, source URL, verification timestamp, eligibility, explainable fit, missing reqs; manual sample review recorded | `test_matching_explainability.py` + `PROVIDER_AUDIT.md` (Phase 3, 7) | Pending | — |
| 7 | Application prep uses only verified facts; unknown sensitive fields require input; missing/expired/changed/mismatched/injected approval fails; rejected causes no side effect; dry-run safe; uncertain cannot auto-retry; manual fallback works | `test_applications_and_security.py` (Phase 4) | Pending | — |
| 8 | Simulated daily schedule triggers once/window, recovers missed runs per policy, shows failures, no duplicate notifications | `test_scheduler_and_ops.py` (Phase 6) | Pending | — |
| 9 | Desktop/mobile UI navigation, loading/empty/error states, accessibility, demo/live badge, backup/restore/deletion, security checks (SSRF, unsafe content, access control, secret redaction, prompt injection) | Vitest + Playwright E2E + `test_security.py` (Phase 5, 7) | Pending | — |
