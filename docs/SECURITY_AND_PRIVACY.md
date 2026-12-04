# SafeCity AI — Security, Privacy & Compliance Specification

## 1. Threat Model & Mitigations

| Threat | Current Status | Target Control (Phase 1–2) |
| :--- | :--- | :--- |
| **Unauthenticated Media & API Access** | `/events` static mount & `/api/list`, `/ask`, `/stream/*` have no auth | Remove public `/events` static mount; serve snapshots/clips via short-lived HMAC-signed or authenticated `/api/v1/media/{id}` endpoints with tenant verification |
| **Cross-Tenant Data / Vector Leakage** | Single-tenant tables; Endee has no org filter | Mandatory `organization_id` scoping on every DB query, WebSocket room, storage prefix, and Endee vector namespace/filter |
| **Weak JWT Secret & Session Handling** | Hardcoded `"super-secret-safecity-key"` fallback; no revocation | Fail fast in production if `JWT_SECRET` unset/weak; short-lived access tokens (15m) + rotating hashed refresh tokens in `sessions` table |
| **SSRF via Camera RTSP/HTTP URLs** | No URL validation | Enforce `rtsp://`, `rtsps://`, `http://`, `https://` allowlist; block loopback (`127.0.0.0/8`), link-local/cloud metadata (`169.254.169.254`), and private ranges unless explicitly enabled for on-prem Edge Gateways |
| **Path Traversal & Malicious Uploads** | `process_video(path)` & `temp_{file.filename}` unsafe | Restrict uploads to UUID filenames + magic-byte video/image verification + max byte size; remove raw filesystem `path` query ingestion |
| **Prompt Injection via RAG** | Already isolated in `<untrusted_context>` | Retain `<untrusted_context>` isolation, sanitize metadata, enforce tool-calling schemas with tenant RBAC |
| **Camera Credential Exposure** | No encrypted credential storage | Encrypt `stream_url` / camera passwords at rest using Fernet/AES-GCM (`CAMERA_ENCRYPTION_KEY`); mask credentials in all API responses |
| **Brute-Force & API Abuse** | No rate limiting on `/login` or `/ask` | Per-IP + per-account sliding-window rate limits on `/auth/login`, `/forgot-password`, and AI endpoints |
| **CORS Misconfiguration** | `allow_origins=["*"]` + `allow_credentials=True` | Explicit `CORS_ALLOWED_ORIGINS` env allowlist |

---

## 2. Privacy-by-Design Controls

- **Zero Biometrics Policy**: No face recognition, persistent identity re-identification across sites, emotion scoring, or demographic profiling.
- **Automated Redaction**: Faces, upper-body head regions (CCTV angle safeguard), and license plates are blurred via `PrivacyRedactor` and JPEG re-encoded (stripping EXIF) before external VLM transmission or operator intelligence storage.
- **Data Minimization & Retention**: Continuous video streams remain in RAM; only candidate incident windows are saved, with tenant-configurable TTL (`RAW_RETENTION_HOURS`, `INCIDENT_RETENTION_DAYS`) and customer-triggered purge endpoints.
- **Decision-Support Framing**: SafeCity AI never triggers autonomous emergency services or automated HR/disciplinary actions; human verification is mandatory for high-consequence incidents.

---

## 3. Regulatory & Licensing Notes (Unresolved Legal Items)

> [!IMPORTANT]
> SafeCity AI does **not** claim legal certification (GDPR, India DPDP Act 2023, SOC 2, ISO 27001, or FedRAMP) without independent legal/compliance audit and contractual DPAs.

Unresolved items requiring founder/legal sign-off before commercial launch:
1. **Ultralytics AGPL-3.0 License (`ultralytics==8.3.240`)**: Must either purchase an **Ultralytics Enterprise License** OR migrate runtime inference to **ONNX Runtime / TensorRT** (Apache-2.0 / NVIDIA EULA) paired with commercially permissive weights (e.g., Apache-2.0 YOLOX / RT-DETR / RF-DETR or custom-trained commercial weights).
2. **`deep-sort-realtime` License Verification**: Wheel metadata reports `UNKNOWN`; confirm upstream license or swap to MIT/BSD ByteTrack/OC-SORT.
3. **NVIDIA NIM Commercial Terms**: Free developer API credits at `integrate.api.nvidia.com` cannot be used for commercial SaaS production; commercial launch requires **NVIDIA AI Enterprise / commercial NIM API agreement** or self-hosted NIM licensing.
4. **India DPDP Act 2023 & GDPR**: Customer deployments require facility CCTV signage, Data Processing Agreements (DPAs), lawful basis for workplace safety monitoring, and verifiable data-principal deletion workflows.
