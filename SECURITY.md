# Security Policy (`SECURITY.md`)

SafeCity AI treats confidentiality, multi-tenant isolation, camera stream security, and AI data protection as foundational platform guarantees.

## Supported Security Architecture Controls
- **Zero-Trust API Authorization:** Every protected HTTP and WebSocket route requires an authenticated tenant-scoped JWT (`ACCESS_TOKEN_EXPIRE_MINUTES=60`) or scoped `ApiKeyDB` token checked against the server-side RBAC matrix in [permissions.py](file:///c:/Users/hp/Desktop/SafeCity-AI/backend/app/utils/permissions.py).
- **Multi-Tenant Isolation:** Organization scope is derived from validated membership/API key records, never trusted unverified from client headers.
- **Data Loss Prevention & Egress Allowlist:** Outgoing AI prompts, webhooks, and notifications pass through [dlp.py](file:///c:/Users/hp/Desktop/SafeCity-AI/backend/app/services/dlp.py) and [egress.py](file:///c:/Users/hp/Desktop/SafeCity-AI/backend/app/services/egress.py) (fail-closed on credentials).
- **Camera Credential & Evidence Protection:** Stream URLs/credentials are Fernet-encrypted at rest, masked in API responses, validated against SSRF, and served only via HMAC-signed short-lived `/api/media/*` URLs.

## Reporting a Vulnerability
Do **not** open public GitHub issues for suspected security vulnerabilities or credential exposure. Contact your designated SafeCity AI Security Officer / Platform Administrator with reproduction steps, affected tenant/environment details, and sanitized logs only (never transmit live API keys or raw customer footage).
