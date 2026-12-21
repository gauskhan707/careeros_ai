# Independent acceptance record

The [21 December hosted review](RENDER_REVIEW.md) adds PostgreSQL execution, encrypted document recovery, hosted Google setup and lock screen checks to this historical record.

The [subsequent live verification](LIVE_VERIFICATION.md) supersedes the older feed and Windows startup status below. Gmail access, Gmail token renewal, and read-only Calendar sync passed live checks (`0` upcoming interview events). Longer observation and verified accuracy on real recruiting messages remain open.

See [the December 19 follow-up](FOLLOW_UP_REVIEW.md) for the latest local tests, migration evidence and unresolved gates. The historical results below do not imply that any provider returned live jobs during this review.

Verified locally on Windows with Python 3.12.10, Node 24.21.0, npm 11.19.0 and installed Chrome. Test inputs are synthetic except explicitly marked public discovery. See [the requirement audit](INDEPENDENT_AUDIT.md) and [live sample labels](PROVIDER_AUDIT.md).

## Commands and observed results

| Command / Check | Observed Final Result (`19 December 2026`, Head `H01`) |
| --- | --- |
| `.\.venv\Scripts\ruff.exe check --no-cache backend scripts` | **Passed** (`All checks passed!`, 0 warnings/errors). |
| `.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q -m "not live"` (isolated DB/env, `CAREEROS_DISABLE_DOTENV=1`, `CAREEROS_BROWSER=chrome`, `CAREEROS_LIGHTHOUSE=1`) | **78 passed, 1 deselected (`live`) in 59.11s** (covers M1–S2, M05, P01–P06, 30/30 docs `Q04.07`, tamper/replay `Q04.08`, 100 submission sims `Q04.09`, G01–G04 & 200-msg/100-invite `Q04.11`, O01–O03 & 100 scheduler sims `Q04.12`, F01–F03, Q02 restart journey, Q03 240-row corpus, and 14-combo Playwright E2E `Q04.13`). Deselected: 1 live smoke test (`$0` / no unattended live runs guard). |
| Isolated Alembic migrations (`3ade01d47e5f` → `a1b2c3d4e5f6`) | **Passed** on fresh and seeded temporary SQLite DBs across all 7 revisions (`27` tables verified equal to ORM metadata, `downgrade -1` -> `upgrade head` verified). Personal `data/careeros.db` untouched at `214ebedb2f81`. |
| `.\scripts\start_windows.ps1 -CheckOnly` (isolated temp `CAREEROS_DATABASE_URL`) | **Passed** (`No broken requirements found.`, `vite build` pass, isolated Alembic upgrade to `a1b2c3d4e5f6`, `CareerOS AI configuration valid`). |
| `.\scripts\manage_windows_task.ps1 -Action Status` | Verified non-installed default (`Task 'CareerOS-AI-Local' is NOT installed`); `-Action Install` requires explicit `-Consent`. |
| Frontend `Vitest` & `tsc -b && vite build` | **2 passed** (`IndiaJobShortlist.test.tsx`, `App.test.tsx`); Vite production build **1588 modules** (`dist/assets/index-*.js` `361.69 kB`). |
| `python -m pip check` | **Passed** (`No broken requirements found.`). |
| `.\.venv\Scripts\pip-audit.exe --progress-spinner off --skip-editable` | **Passed** (`No known vulnerabilities found`, editable `careeros-ai` skipped). |
| `cd frontend; npm.cmd audit --audit-level=moderate` | **Passed** (`found 0 vulnerabilities`). |
| `git diff --check` | **Passed** (0 whitespace errors). |

## Browser checks

The Chrome Playwright workflow verified all 7 tabs (`Daily Briefing`, `Opportunity Feed`, `Applications & Approvals`, `Interviews & Comms`, `Sources & Discovery`, `Career Profile`, and `Security & Ops`) at both `1440x900` desktop and `390x844` mobile (`14/14` views).
- `AXE_REPORT`: `{}` (**0** WCAG 2.0/2.1 A/AA violations, **0** horizontal overflows > 1px, **0** console errors).
- `LIGHTHOUSE` (briefing route): **Performance `0.91` (`91`)**, **Accessibility `1.0` (`100`)**, **Best Practices `1.0` (`100`)**.

## Explicit Unverified / Blocked Live Gates
- Live multi-day discovery freshness & 48h verification checks (`Q04.02`, `Q04.03`, `Q03` live re-benchmark) remain unverified here because external live API runs are blocked by `$0` default spend / explicit live-run authorization guard.
- Live Google OAuth user sign-in, live Gmail/Calendar sync (`Q04.11` live half), and live third-party portal write submissions remain disabled/unverified pending user-configured OAuth Client ID and consent.

## License review

Installed direct Python package metadata showed MIT, BSD, Apache-2.0, PSFL and dual Apache/BSD declarations. The npm lock lists mostly MIT, with Apache, BSD, ISC, MPL-2.0, CC-BY-4.0, BlueOak and dual-licensed entries. Only the root entry omitted a license. Retain license and attribution notices. This metadata review does not establish rights to redistribute job content or approve all transitive dependencies for a public product. No third-party agent project was vendored.
