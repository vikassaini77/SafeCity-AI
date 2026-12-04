# SafeCity AI — Confidentiality Policy

1. **Zero Secret Exposure:** Production keys (`NVIDIA_API_KEY`, `JWT_SECRET`, `CAMERA_ENCRYPTION_KEY`, payment/SMTP secrets) must stay strictly in server-side secret stores / `.env` (never `VITE_*`, JS bundles, source maps, logs, or API responses).
2. **CCTV & Evidence Access:** Raw/redacted snapshots and clips are stored privately outside static web mounts and delivered only to authenticated tenant members via HMAC-signed short-lived `/api/media/*` URLs.
3. **Tenant Separation:** Customer footage, incidents, analytics, and vector embeddings remain strictly logically partitioned by validated `organization_id`.
4. **Supplier Data Terms:** Because `integrate.api.nvidia.com` is covered by NVIDIA API Trial Terms (evaluation logging), customers handling confidential or non-redacted video must switch to `local_only` mode or `enterprise_private_inference` backed by private NVIDIA NIM infrastructure.
