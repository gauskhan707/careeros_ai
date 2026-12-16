# Independent acceptance record

Verified locally on Windows with Python 3.12.10, Node 24.21.0, npm 11.19.0 and installed Chrome. Test inputs are synthetic except explicitly marked public discovery. See [the requirement audit](INDEPENDENT_AUDIT.md) and [live sample labels](PROVIDER_AUDIT.md).

## Commands and observed results

| Check | Result |
| --- | --- |
| Original `python -m pytest -q` in the workspace venv | 20 passed, 2 failed with restricted network and Edge startup. With network access 21 passed, one Edge launch failure. Original workflow passed separately after selecting installed Chrome. |
| `.\scripts\start_windows.ps1 -CheckOnly` with isolated DATA_DIR and SQLite URL | Successful dependency validation, production build, both migrations and application import. Native failures stop the launcher. SQLite upgrade, metadata check, downgrade one revision and upgrade were also exercised separately. |
| `.\.venv\Scripts\python.exe -m pytest -q -k "not live_discovery_smoke and not full_desktop"` | 45 passed, two deliberately deselected. |
| `.\.venv\Scripts\python.exe -m pytest -q --tb=short` with CAREEROS_LIGHTHOUSE=1 and isolated directories | **47 passed in 33.36 seconds**, zero skips. Includes public Freehire, Himalayas and Ashby smoke workflow, and local browser test. Two upstream warnings concern Starlette TestClient/httpx and ReportLab ast.NameConstant. |
| `npm.cmd test` and `npm.cmd run build` in frontend | Vitest 1 passed. TypeScript and Vite succeeded. Production JS 326.87 kB, 95.53 kB gzip. |
| `.\.venv\Scripts\ruff.exe check backend scripts` and `python -m pip check` | Passed. Python and frontend files also formatted using Ruff and pinned Prettier. |
| `npm.cmd audit` | Initially 7 advisories including 3 critical and 1 high, finally zero across the audited dependency tree. |
| `.\.venv\Scripts\pip-audit.exe --progress-spinner off` | Zero known advisories for scanned packages. The local careeros-ai distribution has no PyPI entry and was skipped. |
| Semgrep CE 1.189.0 `scan --config scripts/semgrep.yml --metrics=off --disable-version-check --error backend/careeros frontend/src --jobs 2 --no-git-ignore` | Three local rules, 61 scanned targets, zero findings, one ignored file reported. This is a narrow defensive scan. |
| `python scripts/run_provider_benchmark.py` and `--active-only` | Temporary database, generic terms, actual provider calls. Final 213 canonical rows, 43 screened, 52 requests, USD 0. |

## Browser checks

The Playwright workflow starts a local Uvicorn server on an available port and closes it after testing. It visits Daily Briefing, Opportunity Feed, Applications & Approvals, Interviews & Comms, Sources & Discovery, Career Profile and Security & Ops at 1440×900 and 390×844. It exercises the sample, empty search and clearing, job evidence, shortlist, preparation, answer edits, approval, receipt, file download, interview practice, outreach rehearsal, source registry and mobile drawer. No live application or email was sent.

The baseline matrix caught 141 px and 149 px mobile overflow and three non-focusable scroll regions. Final checks reported no horizontal overflow over one pixel, no console errors and no axe-core violations for selected WCAG 2.0/2.1 A and AA tags across all 14 combinations. Lighthouse on the local briefing measured 93 performance, 100 accessibility and 100 best practices. These are automated checks on local sample data. They cannot establish full WCAG conformance, screen-reader usability or field performance.

Build first. Set CAREEROS_BROWSER=chrome, CAREEROS_SCREENSHOT_DIR to an ignored private directory and CAREEROS_LIGHTHOUSE=1 to repeat. This run's screenshots, accessibility.json and lighthouse.json are in `data/audit/screens/`, excluded from Git. The local [gallery](../data/audit/screens/index.html) accompanies this checkout only.

## License review

Installed direct Python package metadata showed MIT, BSD, Apache-2.0, PSFL and dual Apache/BSD declarations. The npm lock lists mostly MIT, with Apache, BSD, ISC, MPL-2.0, CC-BY-4.0, BlueOak and dual-licensed entries. Only the root entry omitted a license. Retain license and attribution notices. This metadata review does not establish rights to redistribute job content or approve all transitive dependencies for a public product. No third-party agent project was vendored.
