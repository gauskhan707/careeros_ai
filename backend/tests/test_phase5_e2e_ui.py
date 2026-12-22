"""Phase 5 Playwright E2E tests: full desktop/mobile workflow, accessibility checks, and real screenshots."""

from __future__ import annotations

import os
import json
import re
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import sync_playwright

ROOT_DIR = Path(__file__).resolve().parents[2]
SCREENSHOT_DIR = Path(os.getenv("CAREEROS_SCREENSHOT_DIR", ROOT_DIR / "data/audit/screens"))


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


_PROVIDER_SECRET_KEYS = (
    "TAVILY_API_KEY",
    "BRAVE_SEARCH_API_KEY",
    "EXA_API_KEY",
    "ADZUNA_APP_ID",
    "ADZUNA_APP_KEY",
    "JSEARCH_API_KEY",
    "THEIRSTACK_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GMAIL_READONLY_TOKEN",
    "CALENDAR_READONLY_TOKEN",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "CAREEROS_SECRET_KEY",
    "JOOBLE_API_KEY",
    "USAJOBS_API_KEY",
    "USAJOBS_USER_AGENT",
    "NORWAY_NAV_TOKEN",
    "REED_API_KEY",
    "INTERNATIONAL_DISCOVERY_ENABLED",
    "CAREEROS_INCREMENTAL_ENABLED",
)


@pytest.mark.e2e
def test_full_desktop_and_mobile_ui_e2e_workflow(tmp_path: Path) -> None:
    dist_dir = ROOT_DIR / "frontend" / "dist"
    if not dist_dir.exists():
        pytest.skip("frontend/dist not built")

    port = _find_free_port()
    db_path = tmp_path / "e2e_careeros.db"
    env = os.environ.copy()
    for secret_key in _PROVIDER_SECRET_KEYS:
        env.pop(secret_key, None)
    env["CAREEROS_DISABLE_DOTENV"] = "1"
    env["CAREEROS_DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    env["DATA_DIR"] = str(tmp_path / "private")
    env["CAREEROS_AUTH_TOKEN"] = ""
    env["CAREEROS_SCHEDULER_ENABLED"] = "false"
    env["CAREEROS_DRY_RUN_DEFAULT"] = "true"
    env["CAREEROS_MAX_MONTHLY_USD_BUDGET"] = "0.0"
    env["PYTHONPATH"] = str(ROOT_DIR / "backend")

    log_file = open(tmp_path / "uvicorn.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "careeros.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(ROOT_DIR),
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        # Wait for health check
        ready = False
        for _ in range(40):
            try:
                r = httpx.get(f"{base_url}/api/system/health", timeout=1.0)
                if r.status_code == 200:
                    ready = True
                    break
            except Exception:
                time.sleep(0.25)
        assert ready, "FastAPI server did not become healthy in time"

        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as p:
            browser = p.chromium.launch(
                channel=os.getenv("CAREEROS_BROWSER", "chrome"), headless=True
            )
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            console_errors: list[str] = []
            page.on("pageerror", lambda exc: console_errors.append(str(exc)))
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )

            page.goto(base_url, wait_until="networkidle")
            page.get_by_role("heading", name="Today's Overview").wait_for()

            # Load 6-month synthetic fixture from empty state
            page.get_by_role("button", name="Load 6M Sample Scenario").click()
            page.get_by_text("Sample 6M Fixture").wait_for()
            page.screenshot(path=str(SCREENSHOT_DIR / "ui_desktop_briefing.png"), full_page=True)

            # Open Jobs, verify filters & open Evidence Inspector
            primary_nav = page.get_by_role("navigation", name="Primary navigation")
            primary_nav.get_by_role("button", name=re.compile(r"^Jobs", re.I)).click()
            page.get_by_text("Junior Generative AI & RAG Engineer").wait_for()
            page.get_by_label("Search Jobs, Companies, or Cities").fill("no such vacancy")
            page.get_by_text("Matched Jobs (0)").wait_for()
            page.get_by_label("Search Jobs, Companies, or Cities").clear()
            page.get_by_text("Junior Generative AI & RAG Engineer").click()
            page.get_by_label("Selected job evidence panel").wait_for()
            page.screenshot(path=str(SCREENSHOT_DIR / "ui_desktop_feed.png"), full_page=True)

            # Shortlist & Prepare
            page.get_by_role("button", name="Shortlist & Prepare").click()
            primary_nav.get_by_role("button", name=re.compile(r"^Applications", re.I)).click()
            page.get_by_role("button", name="Prepare Package").first.click()
            page.get_by_text("Tailored Resume (Word .docx)").wait_for()

            # Answer unknown sensitive question, request approval, approve, execute practice check
            page.get_by_label(re.compile("expected compensation", re.I)).fill("9 LPA INR")
            page.get_by_role("button", name="Save Answers").click()
            page.get_by_text("Saved verified screening answers").wait_for()
            page.get_by_role("button", name="Request Practice Check").click()
            try:
                page.get_by_text("Created practice safety check request ready for your approval.").wait_for(
                    timeout=8000
                )
            except Exception:
                page.screenshot(path=str(SCREENSHOT_DIR / "ui_debug_fail.png"), full_page=True)
                print("DEBUG BANNERS:", page.locator(".banner").all_inner_texts())
                raise
            page.get_by_role("button", name="Approve").first.click()
            page.get_by_role("button", name="Run Practice Check").wait_for()
            page.get_by_role("button", name="Run Practice Check").click()
            page.get_by_text("Technical Check History & Receipt").click()
            page.get_by_text('"external_side_effects": false').wait_for()
            page.screenshot(
                path=str(SCREENSHOT_DIR / "ui_desktop_applications.png"), full_page=True
            )

            with page.expect_download() as download:
                page.get_by_role("button", name="Download", exact=True).first.click()
            assert download.value.path().stat().st_size > 500
            page.locator(".nav-btn").nth(3).click()
            page.get_by_text("Generate Interview Brief").click()
            page.get_by_text("Practice only").wait_for()
            page.locator("#out-to").fill("review@example.invalid")
            page.locator("#out-subj").fill("Role questions")
            page.locator("#out-body").fill("What would the first project involve?")
            page.get_by_role("button", name="Queue for Approval").click()
            page.get_by_role("button", name="Approve dry run").click()
            page.get_by_role("button", name="Rehearse outreach").click()
            page.get_by_text("Rehearsal complete. Nothing sent.").wait_for()

            # Job Sources tab check
            primary_nav.get_by_role("button", name=re.compile(r"^Job Sources", re.I)).click()
            page.get_by_text("Freehire (India & Global Direct Career Index)").wait_for()
            page.get_by_text(re.compile(r"\d+ sources ready")).wait_for()
            page.get_by_label("Which Jobs to Search").select_option("international")
            page.get_by_text(re.compile("International discovery is off")).wait_for()
            assert page.get_by_role("button", name="Find New Jobs Now").is_disabled()
            primary_nav.get_by_role("button", name="My Profile").click()
            page.get_by_role("button", name="Choose cities in 13 markets").click()
            for city in ("Pune", "London"):
                page.get_by_role("button", name=city, exact=True).click()
            assert page.locator("#city").input_value() == "Navi Mumbai"
            page.get_by_role("button", name="Confirm & Save Profile").click()
            page.get_by_text(re.compile("Saved profile version")).wait_for()
            page.reload(wait_until="networkidle")
            primary_nav.get_by_role("button", name=re.compile(r"^Job Sources", re.I)).click()
            page.get_by_text(re.compile("Local priority for this batch.*Pune")).wait_for()

            # Accessibility: keyboard tabbing & mobile viewport (390x844)
            page.set_viewport_size({"width": 390, "height": 844})
            menu_btn = page.get_by_role("button", name="Open navigation menu")
            menu_btn.wait_for()
            page.screenshot(path=str(SCREENSHOT_DIR / "ui_mobile_sources.png"), full_page=True)
            menu_btn.click()
            page.get_by_role("button", name="Close navigation").wait_for()
            page.screenshot(path=str(SCREENSHOT_DIR / "ui_mobile_drawer.png"))

            page.get_by_role("button", name="Close navigation").click()
            axe = ROOT_DIR / "frontend/node_modules/axe-core/axe.min.js"
            page.evaluate(axe.read_text(encoding="utf8") + "\nvoid 0")
            violations = {}
            for width, height, mode in [(1440, 900, "desktop"), (390, 844, "mobile")]:
                page.set_viewport_size({"width": width, "height": height})
                for i, key in enumerate(
                    (
                        "briefing",
                        "feed",
                        "applications",
                        "comms",
                        "discovery",
                        "profile",
                        "settings",
                    )
                ):
                    if mode == "mobile":
                        menu_btn.click()
                    page.locator(".nav-btn").nth(i).click()
                    page.locator("main .card").first.wait_for()
                    if key == "profile":
                        page.get_by_role("button", name="Choose cities in 13 markets").click()
                        for city in ("Pune", "London"):
                            target = page.get_by_role("button", name=city, exact=True)
                            assert target.get_attribute("aria-pressed") == "true"
                    if key == "discovery":
                        page.get_by_label("Filter sources").fill("Himalayas")
                        table = page.locator(".source-registry")
                        assert table.locator("tbody tr").count() == 1
                        assert "Himalayas" in table.locator("tbody").inner_text()
                        assert table.evaluate("t => t.scrollWidth <= t.parentElement.clientWidth + 1")
                        page.get_by_label("Filter sources").clear()
                    page.evaluate("window.scrollTo(0,0)")
                    page.wait_for_timeout(320)
                    page.screenshot(path=str(SCREENSHOT_DIR / f"{mode}_{key}.png"), full_page=True)
                    errors = page.evaluate("""async () => {
                       const report = await axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa']}});
                       return report.violations.map(v=>[v.id,v.nodes.map(n=>n.target).slice(0,4)])
                    }""")
                    overflow = page.evaluate(
                        "document.documentElement.scrollWidth-window.innerWidth"
                    )
                    if overflow > 1:
                        errors.append(["overflow", overflow])
                    if errors:
                        violations[mode + "_" + key] = errors
            (SCREENSHOT_DIR / "accessibility.json").write_text(
                json.dumps(violations, indent=2), encoding="utf8"
            )
            assert violations == {}, violations
            # Exercise local setup without navigating to Google or using a real account.
            page.set_viewport_size({"width": 1440, "height": 900})
            page.locator(".nav-btn").nth(3).click()
            page.get_by_label("Choose Google Desktop client JSON").set_input_files({
                "name": "desktop-test.json", "mimeType": "application/json",
                "buffer": json.dumps({"installed": {
                    "client_id": "test123.apps.googleusercontent.com", "client_secret": "synthetic-secret",
                }}).encode(),
            })
            page.get_by_text("Google client ready", exact=True).wait_for()
            page.get_by_role("button", name="Connect Gmail Metadata (Minimal)").click()
            link = page.get_by_role("link", name="Continue to Google")
            link.wait_for()
            target = link.get_attribute("href")
            assert target.startswith("https://accounts.google.com/") and "gmail.metadata" in target
            assert "synthetic-secret" not in target and "synthetic-secret" not in page.content()
            assert console_errors == [], f"Unexpected browser console errors: {console_errors}"
            browser.close()
            if os.getenv("CAREEROS_LIGHTHOUSE") == "1":
                node_file = ROOT_DIR / "frontend/node_modules/lighthouse/cli/index.js"
                command = [
                        "node",
                        str(node_file),
                        base_url + "/",
                        "--quiet",
                        "--output=json",
                        "--output-path=" + str(SCREENSHOT_DIR / "lighthouse.json"),
                        "--only-categories=accessibility,performance,best-practices",
                        "--chrome-flags=--headless --disable-extensions",
                ]
                # A missing Chrome navigation marker is an infrastructure failure.
                # Retry only this trace error once and retain the failed trace report.
                for attempt in range(2):
                    result = subprocess.run(command, timeout=120, capture_output=True)
                    if not result.returncode:
                        break
                    report = SCREENSHOT_DIR / "lighthouse.json"
                    if (attempt or b"NO_NAVSTART" not in result.stderr or not report.is_file()
                            or json.loads(report.read_text("utf8")).get("runtimeError", {}).get("code") != "NO_NAVSTART"):
                        pytest.fail(result.stderr.decode("utf8", errors="replace")[-1000:])
                    report.replace(SCREENSHOT_DIR / "lighthouse-missing-trace.json")
    finally:
        proc.terminate()
        proc.wait(timeout=5)
        log_file.close()


@pytest.mark.e2e
@pytest.mark.parametrize("jobs_only", [False, True])
def test_production_access_in_chrome(tmp_path: Path, jobs_only: bool) -> None:
    if not (ROOT_DIR / "frontend/dist/index.html").exists():
        pytest.skip("frontend/dist not built")
    env = os.environ.copy()
    for key in _PROVIDER_SECRET_KEYS:
        env.pop(key, None)
    token = secrets.token_urlsafe(36)
    port = _find_free_port()
    base = f"http://127.0.0.1:{port}"
    env.update(
        CAREEROS_DISABLE_DOTENV="1",
        CAREEROS_ENV="production",
        CAREEROS_JOBS_ONLY=str(jobs_only),
        CAREEROS_AUTH_TOKEN=token,
        CAREEROS_SECRET_KEY=secrets.token_urlsafe(36),
        CAREEROS_SCHEDULER_ENABLED="false",
        CAREEROS_DRY_RUN_DEFAULT="true",
        CAREEROS_MAX_MONTHLY_USD_BUDGET="0",
        CAREEROS_DATABASE_URL=f"sqlite:///{(tmp_path / 'cloud.db').as_posix()}",
        DATA_DIR=str(tmp_path / "cloud"),
        PYTHONPATH=str(ROOT_DIR / "backend"),
    )
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "careeros.main:app", "--host", "127.0.0.1", "--port", str(port)],
        env=env, cwd=ROOT_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        with httpx.Client(base_url=base, trust_env=False) as client:
            for _ in range(60):
                try:
                    if client.get("/readyz").status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(.25)
            else:
                pytest.fail("Production test server did not become ready")
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel=os.getenv("CAREEROS_BROWSER", "chrome"), headless=True)
            page = browser.new_page()
            requests = []
            failed_requests = []
            page.on("response", lambda r: failed_requests.append((r.url, r.status))
                    if r.status >= 400 and r.status != 401 and "/api/" in r.url else None)
            page.on("request", lambda request: requests.append(request.url) if "/api/" in request.url else None)
            page.goto(base)
            field = page.get_by_label("Access token")
            field.wait_for()
            assert requests == [base + "/api/system/status"]
            assert not page.get_by_role("navigation").count()
            axe = ROOT_DIR / "frontend/node_modules/axe-core/axe.min.js"
            page.evaluate(axe.read_text(encoding="utf8") + "\nvoid 0")
            for mode, width in (("desktop", 1440), ("mobile", 360)):
                page.set_viewport_size({"width": width, "height": 800})
                page.screenshot(path=str(SCREENSHOT_DIR / f"{mode}_access.png"), full_page=True)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                assert page.evaluate("""async () => (await axe.run(document, {
                    runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa']}
                })).violations.map(v=>v.id)""") == []
            field.fill("rejected")
            field.press("Enter")
            page.get_by_text("Token rejected", exact=False).wait_for()
            field.fill(token)
            field.press("Enter")
            if jobs_only:
                page.get_by_role("heading", name="Data science & machine learning").wait_for()
                page.get_by_text("0 openings", exact=True).wait_for()
                assert not page.get_by_text("Setup Needed").count()
                assert not any("/api/profile" in url or "/api/applications" in url for url in requests)
                for mode, width in (("mobile", 360), ("desktop", 1440)):
                    page.set_viewport_size({"width": width, "height": 820})
                    for view in ("Jobs", "Job sources"):
                        page.get_by_role("navigation", name="Public job search").get_by_role(
                            "button", name=re.compile("^" + view)
                        ).click()
                        if view == "Job sources":
                            page.get_by_text("Free public search · $0", exact=False).wait_for()
                        page.screenshot(path=str(SCREENSHOT_DIR / f"{mode}_public_{view}.png"), full_page=True)
                        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                        assert not failed_requests
                        assert not page.get_by_role("alert").count()
                        assert page.evaluate("""async () => (await axe.run(document, {
                            runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa']}
                        })).violations.map(v=>v.id)""") == []
            else:
                page.get_by_role("heading", name="Today's Overview").wait_for()
            page.reload()
            page.get_by_role("button", name="Lock workspace").click()
            field.wait_for()
            assert not page.get_by_role("navigation").count()
            assert all(token not in url for url in requests)
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=5)
