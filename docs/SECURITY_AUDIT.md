# SafeCity AI — Enterprise Security & Privacy Audit

**Audit Date:** 2026-12-04  
**Test Suite Backing Evidence:** `backend/tests/test_phase2_1_auth_orgs.py`, `backend/tests/test_phase2_2_tenant_isolation.py`, `backend/tests/test_nvidia_observability.py`, `backend/tests/test_phase8_readiness_security.py`.

---

## 1. Multi-Tenant Penetration Test Matrix

Two isolated tenant organizations (`org_a`, `org_b`) were created end-to-end via `/api/auth/register` -> `/api/auth/verify-email` -> `/api/auth/login` and probed with direct API/WebSocket calls using Org B's credentials against Org A's resources:

| Resource / Attack Vector | Expected Behavior | Verified HTTP / WS Result | Test Reference |
| :--- | :--- | :--- | :--- |
| Org A Camera GET / PATCH / DELETE | 404 Not Found to Org B | `404` across all 3 methods | `test_phase8_readiness_security.py` |
| Org A Sites (`GET /api/sites`) | Tenant-filtered list | Org A sites omitted (`0` leakage) | `test_phase8_readiness_security.py` |
| Org A Incidents & PDF Export | 404 Not Found to Org B | `404` on detail & `/export/pdf` | `test_phase8_readiness_security.py` |
| Org A Signed Media (`/api/media/sign`) | 403 Forbidden cross-tenant | `403` (`_verify_org_owns_media`) | `test_phase8_readiness_security.py` |
| Org A Vector DB & `/ask` RAG | Strict `organization_id` filter | Zero cross-tenant citations | `test_phase2_2_tenant_isolation.py` |
| Org A Billing History & Analytics | Empty/zero tenant scope | `events: []`, `total_requests: 0` | `test_phase8_readiness_security.py` |
| Org A AI Status & Usage (`/api/system/ai-status`) | Scoped to Org B + admin RBAC | `total_requests: 0`; non-admins `403` | `test_nvidia_observability.py` |
| Org A Edge Gateways (`/api/edge/gateways`) | Filtered by `organization_id` | Org A gateway `gw-a1` absent | `test_phase8_readiness_security.py` |
| Spoofed `X-Organization-Id` Header | 403 Forbidden | `403 Access denied` | `test_phase8_readiness_security.py` |
| WebSocket Spoofed `org_id` / Invalid Token | Rejected pre-accept | `WebSocketDisconnect(code=1008)` | `test_phase8_readiness_security.py` |
| Platform Admin APIs (`/api/admin/*`) | `platform_super_admin` only | `403` for `org_owner` | `test_phase7_orchestrator_admin_alembic.py` |

---

## 2. Vulnerability & Threat Control Verification

| Threat Category | Mechanism Audited | Status | Notes |
| :--- | :--- | :--- | :--- |
| **Broken Object-Level Auth (BOLA)** | All camera, site, rule, incident, intelligence, edge, media, and billing helpers require `organization_id=ctx.organization_id`. | **PASS** | Verified directly on all resource endpoints. |
| **SQL Injection** | SQLAlchemy ORM parameterized bindings across `database.py`; dynamic identifiers restricted cleanly. | **PASS** | Static migration column map only (`_apply_safe_migrations`). |
| **SSRF via Camera URLs** | `validate_camera_source()` blocks `file://`, `gopher://`, `169.254.169.254`, multicast, and `127.0.0.1`/`localhost` (unless `ALLOW_LOCALHOST_CAMERAS=true`) + DNS IP validation. | **PASS** | Direct SSRF rejection assertions pass. |
| **Prompt Injection** | `rag_pipeline.py` & `incident_analyzer.py` explicitly sandbox retrieved DB/Endee strings inside `UNTRUSTED DATA ONLY` tags (`untrusted_context_isolated=True`). | **PASS** | Verified by `test_phase3_rag_and_apis.py`. |
| **Exposed API Keys / Secrets** | `Settings.masked_provider_summary()`, `/api/system/ai-status`, and `safecity.ai_observability` JSON logs exclude raw keys, passwords, prompts, and raw frames. | **PASS** | Live + unit assertions confirm zero leakage. |
| **Unencrypted Camera Credentials** | `encrypt_secret()` (`cryptography.fernet.Fernet`) encrypts RTSP/ONVIF stream credentials at rest; `mask_stream_url()` redacts `user:pass@host` in API payloads. | **PASS** | Confirmed `"TopSecret99"` absent from responses. |
| **Unauthorized Evidence Access** | Static `/events` mount removed; `/api/media/sign` issues HMAC-SHA256 TTL URLs verified against tenant ownership. | **PASS** | Direct `/events/...` requests blocked. |
| **Malicious File Uploads** | `sanitize_video_upload()` enforces extension allowlist (`.mp4/.avi/.mov/.mkv/.webm`), UUID rename, path traversal containment, and immediate temp cleanup. | **PASS** | `.exe`, `.sh`, `.py`, `../` rejected `400`. |
| **Session & Token Hardening** | Short-lived HS256 JWT + SHA-256 hashed refresh rotation with replay wipe + brute-force IP/account lockout + production `JWT_SECRET` length enforcement. | **PASS** | Verified in `test_phase2_1_auth_orgs.py`. |

---

## 3. Privacy & External VLM Redaction Verification

- **Face & Upper-Body Redaction:** `PrivacyRedactor` (`backend/app/services/privacy_service.py`) runs OpenCV Haar frontal + profile face cascades (`haarcascade_frontalface_default.xml`, `haarcascade_profileface.xml`) AND a mandatory upper-28% head-region Gaussian blur fallback for every tracked `person_bboxes` bounding box to mitigate steep CCTV camera angles.
- **License Plate & EXIF Stripping:** Runs `haarcascade_russian_plate_number.xml` when present and re-encodes every frame via `cv2.imencode(".jpg", ...)` to strip EXIF/camera telemetry before saving or transmitting.
- **External AI Governance Flag:** When `EXTERNAL_VLM_AUTHORIZED=false`, `ProviderRouter.generate()` and `analyze_candidate_incident()` block external image transmission (`status="skipped"`).

---

## 4. Phase 9 Zero-Trust, DLP, MFA, Egress & Final Security Assessment

### Controls Implemented & Verified (`58/58` pytest pass)
1. **Centralized Permission Matrix (`backend/app/utils/permissions.py`):** Authoritative server-side matrix across 7 roles x 13 domains (`require_permission`).
2. **DLP Service (`backend/app/services/dlp.py`):** Recursive structured field denylist + secret pattern blocking (`nvapi-`, `sk-`, `AIza`, `gsk_`, PEM keys, JWTs, RTSP/PG inline creds) + PII scrubbing + immutable `security_events` logging.
3. **Network Egress Allowlist (`backend/app/services/egress.py`):** HTTPS-only allowlisted destinations; blocks unlisted hosts and `169.254.169.254`.
4. **AI Data Protection Gateway (`router.py`, `settings.py`, `security_ops.py`):** Supports `local_only`, `privacy_redacted_cloud`, and `enterprise_private_inference` modes plus emergency kill switch (`POST /api/security/ai-policy`), keeping strictest policy precedence.
5. **Authentication & Transport Hardening (`auth.py`, `main.py`, `socket_manager.py`, `.dockerignore`, `vite.config.ts`):** RFC 6238 TOTP MFA (`/api/auth/mfa/*`), hashed reset tokens, HttpOnly cookie option, production `/docs` gate, CSP/XFO/nosniff/HSTS headers, 2MB JSON size limit (`413`), WebSocket origin + 50-conn/org cap + 4KB message cap, `.dockerignore`, `sourcemap: false` (`0` `.map` files in `dist/`), and `/dashboard/security-ops` (`SecurityOpsPage.tsx`).

### Final Security Verification Status Table

| Security Domain | Status | Evidence & Unresolved Blockers |
| :--- | :--- | :--- |
| Secret Hygiene (Repo & Git History) | **PASS** | Offline scan found 0 real secrets in tracked working tree or `git log --all -p`. |
| Authentication, Sessions & MFA | **PASS** | JWT rotation/replay wipe, lockout, hashed reset tokens, and TOTP MFA verified (`58/58`). |
| Multi-Tenant Isolation & RBAC | **PASS** | Exhaustive 2-org API & WS penetration tests confirm zero cross-tenant leakage. |
| AI Confidentiality gateway & DLP | **PASS** | Fail-closed DLP, PII redaction, egress allowlist, `local_only`, and kill switch verified (`test_phase9`). |
| Frontend Security & Source Maps | **PASS** | Zero `.map` files in `dist/`; CSP & nosniff/XFO headers active. |
| Frontend Dependency Vulnerabilities | **FAIL** | `npm audit --omit=dev` flagged `4` advisories (`3 high`, `1 moderate`: `react-router`, `react-router-dom`, `ws`, `zod`) — remediation required before GA. |
| Python SAST / Container Scanning | **NOT TESTED** | `pip-audit`, `bandit`, `semgrep`, `gitleaks`, `trivy` not installed locally. |
| Docker / PostgreSQL / Redis Runtime | **NOT TESTED** | `docker`, `psql`, `redis-server` absent on host; live RLS/container scan deferred to staging. |
| Hosted Commercial AI Data Governance | **BLOCKED** | Default `integrate.api.nvidia.com` uses Trial Terms; enterprise customers require `local_only` or private NIM deployment. |
