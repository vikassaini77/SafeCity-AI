# SafeCity AI — Formal Confidential Data Classification Standard

| Classification | Examples | Storage & Encryption | Retention Policy | External Transmission Policy |
| :--- | :--- | :--- | :--- | :--- |
| **Public** | Marketing pages, open-source notices, `PLAN_CATALOG` pricing | Public CDN / Nginx (`frontend/dist`) | Static release lifecycle | Unrestricted |
| **Internal** | Anonymized Prometheus `/metrics`, architectural diagrams, CV plugin metadata | Controlled internal repo / Grafana | 90 days metrics rolling | Never sent to unapproved third parties |
| **Confidential** | Customer org profiles, site names/layouts, incident summaries, analytics, AI chat history, Endee vectors, billing history | Tenant-isolated SQL (`organizations`, `sites`, `events`, `endee_vectors`, `billing_events`), TLS in transit | `INCIDENT_RETENTION_DAYS` (`7` Starter, `30` Growth, `90–365` Enterprise) | Permitted only over HTTPS to allowlisted tenant integrations; stripped of raw PII via DLP |
| **Restricted** | API keys (`NVIDIA_API_KEY`, `OPENAI_API_KEY`, `JWT_SECRET`), DB URLs, TOTP MFA secrets, RTSP/ONVIF camera credentials, raw unredacted CCTV footage, employee PII | Environment secret manager, Fernet-encrypted DB columns (`credentials_encrypted`, `mfa_secret_enc`), private local storage only (`/api/media/sign` TTL) | `RAW_RETENTION_HOURS` (`168h` max raw artifacts, auto-purged) | **PROHIBITED externally.** Faces/plates blurred via `PrivacyRedactor` before VLM if authorized; DLP blocks credentials **fail-closed**. |
