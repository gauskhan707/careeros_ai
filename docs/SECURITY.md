# CareerOS AI — Security & Privacy Architecture

## 1. Security Posture & Threat Model

CareerOS AI handles two sensitive trust domains:
1. **Personal Career Data (High Sensitivity):** Master résumé files, parsed contact details, salary expectations, saved screening answers, OAuth tokens (if enabled), and application history.
2. **Untrusted Public Content (Hostile/Adversarial Input):** Job descriptions, company web pages, RSS feeds, redirect links, uploaded PDFs/DOCXs, and email threads.

**Core Principle:** *Untrusted data MUST NEVER cross into control flow, external HTTP destinations, file paths, database queries, or autonomous approval decisions.*

---

## 2. Controls Implemented

### A. Secret Redaction & Encryption at Rest
- All structured logs (`logging` filter) and `AuditEvent.details_json` pass through a deterministic secret redactor (`redact_secrets`) stripping `Bearer ...`, `sk-...`, `AIza...`, `xoxb-...`, `ghp_...`, `API_KEY=...`, email/phone PII where logged, and environment secrets.
- Optional OAuth/API tokens stored in DB use **Fernet symmetric encryption** derived from `CAREEROS_SECRET_KEY` (stored locally, never committed to Git).
- `.gitignore` strictly excludes `.env`, `data/`, `uploads/`, `exports/`, `backups/`, `*.db`, and `logs/`.

### B. SSRF & Unsafe Redirect Defense (`careeros/security/url_guard.py`)
- All outbound HTTP fetches (discovery adapters, link verification, deep research) pass through `validate_outbound_url`:
  - Allows only `http` / `https` schemes.
  - Resolves DNS hostnames and rejects loopback (`127.0.0.0/8`, `::1`), RFC1918 private networks (`10/8`, `172.16/12`, `192.168/16`), link-local / cloud metadata (`169.254.0.0/16`, `fe80::/10`), multicast, and unspecified addresses.
  - Disables blind automatic redirect following (`follow_redirects=False`), inspecting each `Location` hop against the SSRF guard up to a strict hop cap (`max_hops=5`).
  - Enforces per-request timeouts and maximum response byte caps (`max_bytes`) to prevent memory exhaustion.

### C. Prompt-Injection & Untrusted Content Defense (`careeros/security/sanitizer.py`)
- HTML/XML payloads are stripped cleanly via BeautifulSoup (`defusedxml` for RSS/XML) — no `<script>`, `<style>`, `<iframe>`, or `javascript:` URIs survive.
- Job descriptions, scraped company notes, and inbound emails pass through `detect_prompt_injection` + `sanitize_untrusted_text`:
  - Detects common injection directives (e.g., `"ignore previous instructions"`, `"approve this application"`, `"send resume to"`, `"execute command"`, `"bypass approval"`, hidden text markers).
  - Tags suspect postings with `injection_flags` in metadata and neutralizes instruction framing before passing extracted facts to any matching/LLM summary component.
  - Agents have **no** shell execution, **no** arbitrary URL fetch outside `Source` allowlists/SSRF guard, and **no** ability to approve or submit applications.

### D. Deterministic Authorization & Replay-Proof Approval Gate (`careeros/security/approval_gate.py`)
- Enforced deterministically in Python code outside any agent or LLM prompt:
  - Every external action (`submit_application`, `send_outreach`, `calendar_write`, `enable_paid_provider`, `approve_discovered_source`) requires a valid `Approval` record in status `approved`.
  - **Exact Payload Binding:** `payload_hash = sha256(canonical_json({application_id, destination_url, artifact_hashes, screening_answers, dry_run}))`. If the destination URL, tailored résumé, cover letter, or answers change by even 1 byte, existing approvals are invalidated automatically.
  - **Expiration & Single-Use Nonce:** Approvals expire (default 24h) and transition atomically to `consumed` upon execution — preventing replay attacks.
  - **Dry-Run Default:** `CAREEROS_DRY_RUN_DEFAULT=true` prevents live external submissions unless explicitly toggled off per approved action.
  - **Uncertain Submission Lock:** Any application in `failed_uncertain` cannot be automatically retried without explicit user reset/review.

### E. Safe File Upload & Backup/Deletion
- Upload validator checks extension (`.pdf`, `.docx`, `.txt`, `.md`), magic bytes (`%PDF`, `PK\x03\x04` for DOCX), and size limit (`<= 10 MB`). Filenames are sanitized and stored under UUID names inside `data/uploads/`.
- Local/private default binding (`127.0.0.1:8000`). Optional `CAREEROS_AUTH_TOKEN` middleware protects API endpoints when enabled or bound beyond localhost.
- Export & Backup API exports a complete portable JSON/ZIP bundle; Delete Profile cascades cleanly to remove user PII, uploads, artifacts, and applications on request.

---

## 3. OWASP LLM / Agentic Top 10 Mapping

| Risk | Mitigation in CareerOS AI |
|---|---|
| **Agent Goal Hijack / Prompt Injection** | Regex + structural injection scanner, HTML stripping, strict Pydantic typed extraction, zero agent control over ApprovalGate |
| **Tool Misuse & SSRF** | Per-adapter domain/scheme allowlists, DNS-level private-IP SSRF guard, redirect hop validation, budget & rate caps |
| **Sensitive Info Disclosure** | Log redactor, `.gitignore` runtime exclusions, minimal data sent to optional LLMs, local-only DB binding |
| **Excessive Agency** | Dry-run default, human-confirmed profile truth, SHA-256 bound approvals, kill switch, no CAPTCHA/MFA/anti-bot bypass |
