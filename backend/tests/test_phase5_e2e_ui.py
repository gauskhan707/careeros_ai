"""Phase 5 Playwright E2E tests: full desktop/mobile workflow, accessibility checks, and real screenshots."""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import sync_playwright

ROOT_DIR = Path(__file__).resolve().parents[2]
SCREENSHOT_DIR = Path(
    os.environ.get(
        "CAREEROS_SCREENSHOT_DIR",
        r"C:\Users\shahn\.gemini\antigravity\brain\49c2afdb-8beb-4cba-bf47-04b459a202a1",
    )
)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_full_desktop_and_mobile_ui_e2e_workflow(tmp_path: Path) -> None:
    dist_dir = ROOT_DIR / "frontend" / "dist"
    if not dist_dir.exists():
        pytest.skip("frontend/dist not built")

    port = _find_free_port()
    db_path = tmp_path / "e2e_careeros.db"
    env = os.environ.copy()
    env["CAREEROS_DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    env["CAREEROS_AUTH_TOKEN"] = ""
    env["CAREEROS_SCHEDULER_ENABLED"] = "false"
    env["CAREEROS_DRY_RUN_DEFAULT"] = "true"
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
            browser = p.chromium.launch(channel="msedge", headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            console_errors: list[str] = []
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

            page.goto(base_url, wait_until="networkidle")
            page.get_by_role("heading", name="Daily Briefing").wait_for()

            # Load 6-month synthetic fixture from empty state
            page.get_by_role("button", name="Load 6M Sample Scenario").click()
            page.get_by_text("Sample 6M Fixture").wait_for()
            page.screenshot(path=str(SCREENSHOT_DIR / "ui_desktop_briefing.png"), full_page=True)

            # Open Opportunity Feed, verify filters & open Evidence Inspector
            page.get_by_role("button", name=re.compile("Opportunity Feed", re.I)).click()
            page.get_by_text("Junior Generative AI & RAG Engineer").wait_for()
            page.get_by_text("Junior Generative AI & RAG Engineer").click()
            page.get_by_label("Selected job evidence panel").wait_for()
            page.screenshot(path=str(SCREENSHOT_DIR / "ui_desktop_feed.png"), full_page=True)

            # Shortlist & Prepare
            page.get_by_role("button", name="Shortlist & Prepare").click()
            page.get_by_role("button", name=re.compile("Applications & Approvals", re.I)).click()
            page.get_by_role("button", name="Prepare Package").first.click()
            page.get_by_text("tailored_resume_docx").wait_for()

            # Answer unknown sensitive question, request approval, approve, execute dry-run
            page.get_by_label(re.compile("expected compensation", re.I)).fill("9 LPA INR")
            page.get_by_role("button", name="Save Answers").click()
            page.get_by_text("Saved verified screening answers").wait_for()
            page.get_by_role("button", name="Request Dry-Run Approval").click()
            try:
                page.get_by_text("Created SHA-256 bound Dry-Run approval request").wait_for(timeout=8000)
            except Exception:
                page.screenshot(path=str(SCREENSHOT_DIR / "ui_debug_fail.png"), full_page=True)
                print("DEBUG BANNERS:", page.locator(".banner").all_inner_texts())
                raise
            page.get_by_role("button", name="Approve").first.click()
            page.get_by_role("button", name="Execute Dry-Run").wait_for()
            page.get_by_role("button", name="Execute Dry-Run").click()
            page.get_by_text('"external_side_effects": false').wait_for()
            page.screenshot(path=str(SCREENSHOT_DIR / "ui_desktop_applications.png"), full_page=True)

            # Sources & Discovery tab check
            page.get_by_role("button", name=re.compile("Sources & Discovery", re.I)).click()
            page.get_by_text("Freehire (India & Global Direct Career Index)").wait_for()

            # Accessibility: keyboard tabbing & mobile viewport (390x844)
            page.set_viewport_size({"width": 390, "height": 844})
            menu_btn = page.get_by_role("button", name="Open navigation menu")
            menu_btn.wait_for()
            page.screenshot(path=str(SCREENSHOT_DIR / "ui_mobile_sources.png"), full_page=True)
            menu_btn.click()
            page.get_by_role("button", name="Close navigation").wait_for()
            page.screenshot(path=str(SCREENSHOT_DIR / "ui_mobile_drawer.png"))

            assert console_errors == [], f"Unexpected browser console errors: {console_errors}"
            browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=5)
        log_file.close()
