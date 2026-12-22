"""Offline verification for Render Cloud blueprint, proxy origins, and Postgres URLs."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from careeros.config import ROOT_DIR, get_settings, normalize_database_url
from careeros.main import create_app


def test_normalize_postgres_urls_for_psycopg_v3() -> None:
    assert (
        normalize_database_url("postgres://user:pass@dpg-host:5432/careeros")
        == "postgresql+psycopg://user:pass@dpg-host:5432/careeros"
    )
    assert (
        normalize_database_url("postgresql://user:pass@dpg-host:5432/careeros")
        == "postgresql+psycopg://user:pass@dpg-host:5432/careeros"
    )
    assert (
        normalize_database_url("postgresql+psycopg://user:pass@host/db")
        == "postgresql+psycopg://user:pass@host/db"
    )
    assert normalize_database_url("sqlite:///./data/careeros.db") == "sqlite:///./data/careeros.db"


def test_render_runtime_origin_and_host_enforced_in_production(
    isolated_env: Path, monkeypatch
) -> None:
    monkeypatch.setenv("CAREEROS_ENV", "production")
    monkeypatch.setenv("CAREEROS_JOBS_ONLY", "false")
    monkeypatch.setenv("CAREEROS_HOST", "0.0.0.0")
    monkeypatch.setenv("CAREEROS_AUTH_TOKEN", "r" * 40)
    monkeypatch.setenv("CAREEROS_SECRET_KEY", "s" * 40)
    monkeypatch.setenv("RENDER_EXTERNAL_HOSTNAME", "careeros-ai.onrender.com")
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://careeros-ai.onrender.com")
    get_settings.cache_clear()

    app = create_app()
    with TestClient(app, base_url="https://careeros-ai.onrender.com") as tc:
        assert tc.get("/readyz").json() == {"status": "ready"}
        assert tc.get("/openapi.json").status_code == 404
        root_resp = tc.get("/")
        assert root_resp.status_code in {200, 404}

        # Auth still strictly required for private API routes
        assert tc.get("/api/system/status").status_code == 401

        # Matching Render Origin + Bearer auth succeeds cleanly
        ok = tc.get(
            "/api/system/status",
            headers={
                "Authorization": f"Bearer {'r' * 40}",
                "Origin": "https://careeros-ai.onrender.com",
            },
        )
        assert ok.status_code == 200
        auth = {"Authorization": f"Bearer {'r' * 40}"}
        google = tc.get("/api/integrations/google/oauth/status", headers=auth).json()
        assert google["web_client_required"] and not google["google_client_configured"]
        assert google["redirect_uri"] == "https://careeros-ai.onrender.com/api/integrations/google/callback"
        start = "/api/integrations/google/oauth/start"
        scope = {"scope_mode": "gmail_metadata"}
        assert tc.post(start, headers=auth, json=scope).status_code == 400
        settings = get_settings()
        settings.google_client_id = "synthetic.apps.googleusercontent.com"
        settings.google_client_secret = "not-a-real-secret"
        response = tc.post(start, headers=auth, json=scope)
        assert response.status_code == 200
        assert "Secure" in response.headers["set-cookie"]
        assert settings.google_client_secret not in response.text
        assert "calendar" not in response.json()["authorization_url"]
        assert tc.get("/api/system/status", headers={**auth, "Origin": "http://localhost:5173"}).status_code == 403

        # Untrusted external origin still blocked with HTTP 403
        blocked = tc.get(
            "/api/system/status",
            headers={
                "Authorization": f"Bearer {'r' * 40}",
                "Origin": "https://evil.attacker.invalid",
            },
        )
        assert blocked.status_code == 403

        # Forged Host header still rejected with HTTP 400 by TrustedHostMiddleware
        bad_host = tc.get(
            "/api/system/status",
            headers={"Host": "evil.attacker.invalid", "Authorization": f"Bearer {'r' * 40}"},
        )
        assert bad_host.status_code == 400

        from sqlalchemy.exc import OperationalError

        def unavailable():
            raise OperationalError("SELECT", {}, RuntimeError("private failure"))

        monkeypatch.setattr("careeros.main.get_engine", unavailable)
        failed = tc.get("/readyz")
        assert failed.status_code == 503
        assert failed.json() == {"status": "unavailable"}


def test_cloud_public_board_restricts_private_operations(isolated_env: Path, monkeypatch) -> None:
    from careeros.agents.discovery.base import AdapterResult
    from careeros.agents.discovery.normalizer import RawJobCandidate
    from careeros.db.base import get_session_factory
    from careeros.db.models import EligibilityAssessment, JobCanonical

    monkeypatch.setenv("CAREEROS_ENV", "production")
    monkeypatch.delenv("CAREEROS_JOBS_ONLY", raising=False)
    monkeypatch.setenv("CAREEROS_AUTH_TOKEN", "b" * 40)
    monkeypatch.setenv("CAREEROS_SECRET_KEY", "c" * 40)
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://board.onrender.com")
    get_settings.cache_clear()

    class PublicFeed:
        async def fetch_jobs(self, _, query):
            jobs = []
            for n, (title, description) in enumerate([
                ("Junior Data Scientist", "Full time. Python and modelling."),
                ("ML Engineer", "Full time. Minimum 5 years of experience required."),
                ("Data Scientist - Intern", "Internship"),
                ("Senior ML Engineer", "Full time"),
            ]):
                url = f"https://jobs.example.invalid/open/{n}"
                jobs.append(RawJobCandidate("freehire", str(n), url, url, title, "Test company",
                                            "Mumbai, India", description_html_or_text=description))
            return AdapterResult("freehire", "success", jobs)

    monkeypatch.setattr("careeros.orchestrator.engine.build_adapter_registry", lambda: {"freehire": PublicFeed()})
    with TestClient(create_app(), base_url="https://board.onrender.com") as tc:
        assert tc.get("/api/jobs").status_code == 401
        tc.headers["Authorization"] = "Bearer " + "b" * 40
        state = tc.get("/api/system/status").json()
        assert state["jobs_only"] and not state["scheduler_enabled"]
        assert state["active_profile_id"] is None
        for path in ("profile", "applications", "applications/communications", "integrations/google/oauth/status",
                     "ops/scheduler", "system/audit", "profile/export"):
            assert tc.get("/api/" + path).status_code == 403
        for path in ("profile/demo-seed", "integrations/google/oauth/start", "ops/backup/full",
                     "discovery/india-shortlist/search", "applications/shortlist", "profile/resume/upload"):
            assert tc.post("/api/" + path, json={}).status_code == 403
        assert tc.get("/api/discovery/plan/preview?workflow_scope=all").status_code == 200
        for _ in range(2):
            response = tc.post("/api/discovery/run", json={"source_keys": ["freehire"]})
            response.raise_for_status()
            assert "matching" not in response.json()
        hits = tc.get("/api/jobs?junior_only=true&target_only=true&employment_type=full_time").json()
        assert [row["canonical_title"] for row in hits["items"]] == ["Junior Data Scientist"]
        assert hits["items"][0]["match"] is hits["items"][0]["eligibility"] is None
        with get_session_factory()() as db:
            assert db.query(EligibilityAssessment).count() == 0
            assert db.query(JobCanonical).count() == 4
            # A community lead, a restricted remote role and an overseas listing
            # without relocation evidence must not count as public openings.
            for i, (tier, scope, lead, axes) in enumerate([
                (3, "not_remote", True, {}),
                (2, "country_restricted", False, {}),
                (9, "not_remote", False, {}),
                (9, "not_remote", False, {"visa_sponsorship": {"status": "confirmed"}}),
                (9, "not_remote", False, {"relocation": {"status": "confirmed"}}),
                (9, "not_remote", False, {"relocation": {"status": "confirmed"},
                                           "visa_sponsorship": {"status": "ruled_out"}}),
            ]):
                url = f"https://example.invalid/postings/{i}"
                db.add(JobCanonical(
                    dedup_fingerprint=f"test-{i}", employer_name=f"Example {i}",
                    canonical_title="Junior Data Scientist", canonical_url=url, official_apply_url=url,
                    employment_type="full_time", geo_tier=tier, is_lead=lead, remote_scope=scope,
                    legal_eligibility_json=axes,
                ))
            db.commit()
        page = tc.get("/api/jobs?junior_only=true&target_only=true&limit=1").json()
        assert page["total"] == 3 and page["items"][0]["geo_tier"] == 3
        overseas = tc.get("/api/jobs?geo_tier=9&junior_only=true").json()
        assert {row["employer_name"] for row in overseas["items"]} == {"Example 3", "Example 4"}


def test_render_blueprint_free_and_safe_defaults() -> None:
    render_file = Path(ROOT_DIR) / "render.yaml"
    dockerfile = Path(ROOT_DIR) / "Dockerfile"
    assert render_file.is_file()
    raw = render_file.read_text(encoding="utf-8")
    assert "runtime: docker" in raw
    assert "plan: free" in raw
    assert "healthCheckPath: /readyz" in raw
    assert 'CAREEROS_ENV\n        value: production' in raw
    assert 'CAREEROS_DRY_RUN_DEFAULT\n        value: "true"' in raw
    assert 'CAREEROS_MAX_MONTHLY_USD_BUDGET\n        value: "0.0"' in raw
    assert 'CAREEROS_SCHEDULER_ENABLED\n        value: "false"' in raw
    assert "generateValue: true" in raw
    assert "CAREEROS_DATABASE_URL" in raw

    df = dockerfile.read_text(encoding="utf-8")
    assert "${PORT:-8000}" in df


def test_alembic_postgres_ddl_has_no_integer_boolean_defaults(capsys) -> None:
    import os
    import re
    from alembic import command
    from alembic.config import Config

    prev_url = os.environ.get("CAREEROS_DATABASE_URL")
    prev_disable = os.environ.get("CAREEROS_DISABLE_DOTENV")
    try:
        os.environ["CAREEROS_DISABLE_DOTENV"] = "1"
        os.environ["CAREEROS_DATABASE_URL"] = "postgresql+psycopg://u:p@localhost:5432/careeros"
        get_settings.cache_clear()
        cfg = Config(str(Path(ROOT_DIR) / "alembic.ini"))
        command.upgrade(cfg, "head", sql=True)
    finally:
        if prev_url is None:
            os.environ.pop("CAREEROS_DATABASE_URL", None)
        else:
            os.environ["CAREEROS_DATABASE_URL"] = prev_url
        if prev_disable is None:
            os.environ.pop("CAREEROS_DISABLE_DOTENV", None)
        else:
            os.environ["CAREEROS_DISABLE_DOTENV"] = prev_disable
        get_settings.cache_clear()

    ddl = capsys.readouterr().out
    assert not re.search(r"BOOLEAN\s+DEFAULT\s+[01]\b", ddl, re.IGNORECASE), ddl
    assert "BOOLEAN DEFAULT true" in ddl
    assert "BOOLEAN DEFAULT false" in ddl


def test_frontend_relative_imports_match_exact_disk_case() -> None:
    import os
    import re

    src = Path(ROOT_DIR) / "frontend" / "src"
    bad: list[tuple[str, str]] = []
    for p in src.rglob("*"):
        if p.suffix not in {".ts", ".tsx"}:
            continue
        for m in re.findall(r"""from\s+['"](\.[^'"]+)['"]""", p.read_text(encoding="utf-8")):
            base = p.parent / m
            ok = False
            for ext in ("", ".ts", ".tsx", ".css", ".js"):
                cand = base.with_suffix(ext) if ext else base
                if cand.exists() and os.path.realpath(cand).endswith(cand.name):
                    ok = True
                    break
            if not ok:
                bad.append((str(p), m))
    assert bad == []
