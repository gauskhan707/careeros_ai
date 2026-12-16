# Development and runtime boundaries

Reviewed 15 December 2026. All testing uses isolated synthetic records. No connector token belongs in an application build.

| Tool | Decision and verification |
|---|---|
| Exa Search plugin | Used the connected search tool to locate publisher documentation on Playwright, Lighthouse and Semgrep. This confers no Exa API access on CareerOS. |
| GitHub | Verified read-only repository metadata for Ever, Freehire, axe, Superpowers, Context7 and DevTools. No remote configured for this checkout. Local Git 2.52 records checkpoints. The optional gh CLI was absent and unnecessary. |
| Playwright | Existing Python CLI and API 1.49.1 work with installed Chrome. CAREEROS_BROWSER selects another channel. Isolated headless profiles prevent access to signed-in browser state. [Playwright accessibility guidance](https://playwright.dev/docs/accessibility-testing) recommends complementary manual checks. |
| [Chrome DevTools MCP](https://github.com/ChromeDevTools/chrome-devtools-mcp) and [Playwright MCP](https://github.com/microsoft/playwright-mcp) | Unconfigured. Existing browser runner plus Lighthouse already support traceable local tests. Avoid another process with browser control. |
| [Context7](https://github.com/upstash/context7) and [OpenAI Docs MCP](https://developers.openai.com/learn/docs-mcp) | Absent. Official documentation was available directly. No global configuration changes or need for a second library index. |
| [Superpowers](https://github.com/obra/superpowers) | No installed skill found. Retained repository instructions, local regression tests and incremental commits. No imported third-party instructions or autonomous agents. |
| QA | Local Pytest, Ruff, pip-audit, npm audit and TypeScript. Pinned axe-core 4.14.1 (MPL-2.0) and Lighthouse 13.8.0 (Apache-2.0) as dev dependencies. Node 24.21 satisfies their engines and Vitest 5. [Lighthouse](https://developer.chrome.com/docs/lighthouse/overview) measures a lab run on synthetic data. |
| Semgrep | [Local rules](../scripts/semgrep.yml) for HTTP boundaries, HTML sinks and Python evaluation. Use an isolated audit environment, local config, metrics off and no login. Rules complement review and tests. |
| Docker | No Desktop executable or docker CLI found. No host services or virtualization changes. Keep native launch supported. |

## Runtime

Python 3.12, FastAPI, SQLAlchemy, APScheduler and a built React client. Discovery performs bounded HTTP reads. Matching uses local sparse TF-IDF and explicit eligibility rules. Application preparation uses verified facts, python-docx, ReportLab and pypdf. No runtime MCP client, Codex process, browser debugging session, GitHub login or cloud model required.

[Structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs) help constrain model output shape but cannot verify truth. An [Ollama schema](https://docs.ollama.com/capabilities/structured-outputs) could support a local review assistant after model and hardware evaluation. No installation, spending or private prompts required for the current workflow.

[Prettier](https://prettier.io/docs/install) 3.10.3 (MIT) is pinned for dashboard formatting. npm lifecycle scripts are disabled during setup. Use the local executable. Ruff handles Python formatting and linting.
