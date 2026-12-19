"""Adversarial security & ORM warning regression tests (OOXML/ZIP/XXE/SSRF/headers/auth/SAWarning)."""

from __future__ import annotations

import io
import warnings
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import SAWarning

from careeros.config import get_settings
from careeros.main import create_app


def _make_docx(extra_files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "word/document.xml",
            b'<?xml version="1.0"?><w:document><w:body><w:p><w:r><w:t>Resume</w:t></w:r></w:p></w:body></w:document>',
        )
        for name, data in extra_files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_docx_blocks_xxe_ssrf_traversal_and_zip_bomb(client: TestClient) -> None:
    # Ensure active profile is empty/user_entered so upload reaches sanitizer validation.
    client.delete("/api/profile")

    xxe_buf = io.BytesIO()
    with zipfile.ZipFile(xxe_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "word/document.xml",
            b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><w:document/>',
        )
    resp_xxe = client.post(
        "/api/profile/resume/upload",
        files={"file": ("xxe.docx", xxe_buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert resp_xxe.status_code == 400
    assert "doctype" in resp_xxe.json()["detail"].lower() or "entity" in resp_xxe.json()["detail"].lower()

    ssrf_docx = _make_docx(
        {
            "word/_rels/document.xml.rels": (
                b'<?xml version="1.0"?><Relationships><Relationship Id="rId1" '
                b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" '
                b'Target="http://169.254.169.254/latest/meta-data/" TargetMode="External"/></Relationships>'
            )
        }
    )
    resp_ssrf = client.post(
        "/api/profile/resume/upload",
        files={"file": ("ssrf.docx", ssrf_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert resp_ssrf.status_code == 400
    assert "external relationship" in resp_ssrf.json()["detail"].lower()

    traversal_docx = _make_docx({"../evil.xml": b"<evil/>"})
    resp_trav = client.post(
        "/api/profile/resume/upload",
        files={"file": ("trav.docx", traversal_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert resp_trav.status_code == 400

    bomb_docx = _make_docx({"word/padding.xml": b"\x00" * 300_000})
    resp_bomb = client.post(
        "/api/profile/resume/upload",
        files={"file": ("bomb.docx", bomb_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert resp_bomb.status_code == 400
    assert "compressed-bomb" in resp_bomb.json()["detail"].lower()


def test_backup_restore_rejects_traversal_and_zip_bomb(client: TestClient) -> None:
    trav_zip = io.BytesIO()
    with zipfile.ZipFile(trav_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("../../outside.txt", b"escape")
    resp_trav = client.post(
        "/api/ops/restore-archive",
        files={"file": ("trav.zip", trav_zip.getvalue(), "application/zip")},
    )
    assert resp_trav.status_code == 400

    bomb_zip = io.BytesIO()
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("full_bundle.fernet", b"A" * 350_000)
    resp_bomb = client.post(
        "/api/ops/restore-full",
        files={"file": ("bomb.zip", bomb_zip.getvalue(), "application/zip")},
    )
    assert resp_bomb.status_code == 400
    assert "compression ratio" in resp_bomb.json()["detail"].lower()


def test_security_headers_and_auth_origin_enforcement(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CAREEROS_AUTH_TOKEN", "test-secret-token-value")
    get_settings.cache_clear()
    app = create_app()
    with TestClient(app) as tc:
        unauth = tc.get("/api/profile")
        assert unauth.status_code == 401

        bad_tok = tc.get("/api/profile", headers={"Authorization": "Bearer wrong-token"})
        assert bad_tok.status_code == 401

        bad_origin = tc.put(
            "/api/profile",
            headers={
                "Authorization": "Bearer test-secret-token-value",
                "Origin": "https://evil.attacker.example",
            },
            json={},
        )
        assert bad_origin.status_code == 403

        ok = tc.get(
            "/api/system/status",
            headers={"Authorization": "Bearer test-secret-token-value"},
        )
        assert ok.status_code == 200
        assert ok.headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"
        assert ok.headers["Cross-Origin-Opener-Policy"] == "same-origin"
        assert ok.headers["Cross-Origin-Resource-Policy"] == "same-origin"
        assert ok.headers["X-Content-Type-Options"] == "nosniff"
        assert ok.headers["X-Frame-Options"] == "DENY"
        assert "no-store" in ok.headers["Cache-Control"]
    get_settings.cache_clear()


def test_delete_profile_emits_no_sqlalchemy_sawarning(client: TestClient) -> None:
    seed_resp = client.post("/api/profile/demo-seed")
    assert seed_resp.status_code == 200
    jobs_resp = client.get("/api/jobs?include_demo=true")
    assert jobs_resp.status_code == 200
    items = jobs_resp.json()["items"]
    assert items, "Expected seeded demo jobs"
    shortlist_resp = client.post(
        "/api/applications/shortlist",
        json={"job_canonical_id": items[0]["id"], "notes": "audit test"},
    )
    assert shortlist_resp.status_code == 200

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", SAWarning)
        del_resp = client.delete("/api/profile?delete_demo_jobs=true")
    assert del_resp.status_code == 200
    sa_warnings = [w for w in caught if issubclass(w.category, SAWarning)]
    assert sa_warnings == [], f"Unexpected SAWarning emissions: {[str(w.message) for w in sa_warnings]}"
