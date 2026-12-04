# SafeCity AI — Security Incident Response Plan

## 1. Emergency AI Kill Switch (Zero Downtime to Local Detection)
Engage immediately if external AI credential leakage or policy violation is suspected:
- **Per-Tenant:** `POST /api/security/ai-policy` with `{"ai_kill_switch": true, "ai_mode": "local_only"}` (or click **Engage Kill Switch** in `/dashboard/security-ops`).
- **Platform-Wide:** Set `AI_EXTERNAL_KILL_SWITCH=true` (halts all external VLM/LLM calls while YOLOv8/ONNX, DeepSORT, rules, and local alerts continue uninterrupted).

## 2. Incident Playbooks
1. **Credential / API Key Compromise:** Engage kill switch -> rotate affected `NVIDIA_API_KEY` / `JWT_SECRET` / `CAMERA_ENCRYPTION_KEY` -> revoke active sessions (`POST /api/auth/logout` or `SessionDB` mass revoke) & compromised `ApiKeyDB` prefixes -> inspect `security_events` and `audit_logs`.
2. **Cross-Tenant Data Exposure:** Capture `request_id` / `audit_logs` / `security_events` (`cross_tenant_blocked`) -> isolate affected endpoint -> verify org ownership filters -> notify impacted org owners with root cause and preserved evidence.
3. **Unauthorized Camera / RTSP Access:** Place camera in `maintenance_mode=true` (`PATCH /api/cameras/{id}`) -> rotate RTSP credentials -> verify `validate_camera_source` SSRF logs -> review `/api/media/*` access logs.
4. **Account Takeover:** Admin revokes sessions -> user completes password reset (which atomically revokes all active `SessionDB` tokens) -> enroll TOTP MFA (`/api/auth/mfa/enroll`).
