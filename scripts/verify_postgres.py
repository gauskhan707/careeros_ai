"""Exercise the production database on an isolated, short-lived local PostgreSQL cluster."""

from __future__ import annotations

import os
import secrets
import socket
import subprocess
import sys
import tempfile
from pathlib import Path


def verify(tmp: Path, port: int, password: str) -> None:
    token = secrets.token_urlsafe(32)
    os.environ.update(
        CAREEROS_ENV="production",
        CAREEROS_JOBS_ONLY="false",
        CAREEROS_HOST="0.0.0.0",
        CAREEROS_AUTH_TOKEN=token,
        CAREEROS_SECRET_KEY=secrets.token_urlsafe(32),
        DATA_DIR=str(tmp / "app"),
        CAREEROS_DATABASE_URL=f"postgres://checkuser:{password}@127.0.0.1:{port}/postgres",
        CAREEROS_DISABLE_DOTENV="1",
        CAREEROS_DRY_RUN_DEFAULT="true",
        CAREEROS_SCHEDULER_ENABLED="false",
        CAREEROS_INCREMENTAL_ENABLED="false",
        CAREEROS_MAX_MONTHLY_USD_BUDGET="0",
        RENDER_EXTERNAL_HOSTNAME="check.example.org",
        RENDER_EXTERNAL_URL="https://check.example.org",
    )
    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient

    from careeros.db.base import get_engine, get_session_factory
    from careeros.db.models import Artifact, DocumentCopy, ResumeVersion
    from careeros.config import get_settings
    from careeros.main import create_app
    from careeros.orchestrator.ledger import reserve_batch_budget, settle_batch_budget

    command.upgrade(Config("alembic.ini"), "head")
    with TestClient(create_app(), base_url="https://check.example.org") as client:
        assert client.get("/readyz").json() == {"status": "ready"}
        assert client.get("/openapi.json").status_code == 404
        assert client.get("/api/system/status").status_code == 401
        client.headers.update({"Authorization": f"Bearer {token}", "Origin": "https://check.example.org"})
        assert client.get("/api/system/status").json()["database_dialect"] == "postgresql"
        content = b"Sample Candidate\nSkills: Python, SQL\nProjects: Mock recommendation model"
        upload = client.post("/api/profile/resume/upload", files={"file": ("test.txt", content, "text/plain")})
        upload.raise_for_status()
        with get_session_factory()() as db:
            resume = db.query(ResumeVersion).one()
            original = Path(resume.stored_path)
            assert original.parent == tmp / "app" / "uploads"
            assert content not in db.query(DocumentCopy).one().encrypted
            original.unlink()
        client.post("/api/ops/backup/full").raise_for_status()
        client.delete("/api/profile").raise_for_status()
        with get_session_factory()() as db:
            assert db.query(DocumentCopy).count() == 0
        client.post("/api/profile/demo-seed").raise_for_status()
        client.put("/api/ops/features", json={"learning_loop": True}).raise_for_status()
        for path in ("profile", "jobs", "discovery/sources", "system/status", "profile/export"):
            client.get("/api/" + path).raise_for_status()
        jobs = client.get("/api/jobs?target_only=true").json()["items"]
        job = next(j for j in jobs if "Junior Generative" in j["canonical_title"])
        draft = client.post("/api/applications/shortlist", json={"job_canonical_id": job["id"]})
        draft.raise_for_status()
        url = f"/api/applications/{draft.json()['id']}"
        client.post(url + "/prepare").raise_for_status()
        with get_session_factory()() as db:
            assert db.query(DocumentCopy).count() == 3
            doc = db.query(Artifact).first()
            path = Path(doc.file_path)
            assert path.parent == tmp / "app" / "exports"
            raw = path.read_bytes()
            assert raw not in db.query(DocumentCopy).filter_by(artifact_id=doc.id).one().encrypted
            download = f"{url}/artifacts/{doc.id}/download"
            path.write_bytes(b"changed")
            assert client.get(download).status_code == 409
            path.unlink()
            assert client.get(download).content == raw
            reservation = reserve_batch_budget(db, provider="mock", planned_requests=3, unit_cost_usd=0)
            assert reservation.ok
            result = settle_batch_budget(db, reservation=reservation, attempted_count=1)
            assert result["released_requests"] == 2
        preferences = {"search_cities": ["Mumbai, India", "Pune, India"], "paused_search_cities": ["Pune, India"]}
        client.put("/api/profile", json={"preferences": preferences}).raise_for_status()
    get_settings().careeros_feature_learning_loop = False
    with TestClient(create_app(), base_url="https://check.example.org") as client:
        client.headers["Authorization"] = f"Bearer {token}"
        assert client.get("/api/ops/features").json()["learning_loop"]
        assert client.get("/api/profile").json()["preferences"]["paused_search_cities"] == ["Pune, India"]
        assert client.get(download).content == raw
        archive = client.post("/api/ops/backup/full")
        archive.raise_for_status()
        payload = client.get("/api/ops/backup/full/" + archive.json()["filename"] + "/download")
        payload.raise_for_status()
        client.post("/api/ops/restore-full", files={"file": ("test.zip", payload.content)}).raise_for_status()
        assert client.get("/api/profile").json()["preferences"]["paused_search_cities"] == ["Pune, India"]
        get_settings().careeros_jobs_only = True
        assert client.get("/api/system/status").json()["jobs_only"]
        assert client.get("/api/profile").status_code == 403
        assert client.get("/api/jobs?target_only=true&junior_only=true&include_demo=true").json()["total"] == 0
    get_engine().dispose()
    print("PostgreSQL production smoke check passed")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Pass the path of the local PostgreSQL bin directory")
    pg_bin = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="careeros-pg-") as folder:
        tmp = Path(folder)
        cluster = tmp / "cluster"
        password = secrets.token_hex(32)
        pw = tmp / "init-password"
        pw.write_text(password + "\n", encoding="ascii")
        subprocess.run([
            pg_bin / "initdb", "-D", cluster, "-U", "checkuser", "-E", "UTF8", "--locale=C",
            "--auth=scram-sha-256", f"--pwfile={pw}",
        ], check=True, stdout=subprocess.DEVNULL)
        pw.unlink()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        ctl = [pg_bin / "pg_ctl", "-D", cluster, "-w"]
        try:
            subprocess.run([*ctl, "-l", tmp / "log", "-o", f"-h 127.0.0.1 -p {port}", "start"], check=True)
            verify(tmp, port, password)
        finally:
            if (cluster / "postmaster.pid").exists():
                subprocess.run([*ctl, "-m", "fast", "stop"], check=True)


if __name__ == "__main__":
    main()
