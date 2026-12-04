# SafeCity AI — Data Loss Prevention (DLP) Specification

Implemented in [dlp.py](file:///c:/Users/hp/Desktop/SafeCity-AI/backend/app/services/dlp.py) and enforced across AI requests ([router.py](file:///c:/Users/hp/Desktop/SafeCity-AI/backend/app/services/providers/router.py)) and outbound webhooks/notifications ([dispatcher.py](file:///c:/Users/hp/Desktop/SafeCity-AI/backend/app/services/notifications/dispatcher.py)).

## Detection Mechanisms
1. **Structured Field Allowlist/Denylist (`SENSITIVE_FIELD_NAMES`):** Recursively blocks/redacts keys including `password`, `hashed_password`, `api_key`, `nvidia_api_key`, `jwt_secret`, `camera_encryption_key`, `private_key`, `refresh_token`, `access_token`, `stream_credentials`, `card_number`, `cvv`, `ssn`.
2. **Credential Pattern Scanners (`SECRET_PATTERNS`, fail-closed):** Detects `nvapi-*`, `sk-*`, `AIza*`, `gsk_*`, PEM `PRIVATE KEY` blocks, JWT tokens (`eyJ...`), inline `rtsp://user:pass@` URLs, and inline `postgresql://user:pass@` URIs.
3. **PII Scrubber (`PII_PATTERNS`):** Redacts email addresses, phone numbers, and payment card numbers before external prompt dispatch.
4. **Fail-Closed Policy & Audit:** Raising `DLPViolationError` aborts outbound AI/webhook calls and writes a privacy-safe event (`dlp_blocked`) to `security_events` without storing the secret itself. Verified by `test_phase9_security_dlp_confidentiality.py`.
