# SafeCity AI — Enterprise Production & Commercial Readiness Audit

**Audit Date:** 2026-12-04  
**Scope:** End-to-end production readiness, security, scalability, NVIDIA Nemotron integration, database readiness, commercial licensing, unit economics, and 4-camera pilot readiness on target workspace `c:\Users\hp\Desktop\SafeCity-AI`.

---

## 1. Executive Verdict

**Can SafeCity AI support an initial 4-camera paying industrial pilot today under strict human-in-the-loop supervision?**  
**CONDITIONAL GO (Authorized Pilot / Pre-Production Controlled Rollout)** — **NO-GO for unrestricted multi-tenant 16+ camera commercial self-serve production** until P0 blockers (`P0-1`, `P0-2`, `P0-3`) below are resolved.

- **Measured Software Strength:** Multi-tenant API/WebSocket isolation (`54/54` backend tests pass), zero TypeScript errors, clean Vite production build, working live NVIDIA Nemotron text/multimodal/RAG/queue integration, encrypted RTSP credentials, privacy redaction, and 4-camera synthetic pilot mode (`POST /api/cameras/pilot-demo`).
- **Measured Pilot Ceiling on Audited Host Hardware (`NVIDIA GeForce GTX 1650`, 4 GB VRAM):** **4 cameras at 10.47 FPS/cam** (`6.18 FPS/cam` with active concurrent frame encode + queue submission). **16-camera concurrency failed (`0.0 FPS` within 3.0s window)** due to per-camera `DeepSort` ReID embedder initialization contention.

---

## 2. Final Category Readiness Matrix

| Category | Status | Evidence Summary |
| :--- | :--- | :--- |
| AI inference (NVIDIA Nemotron) | **PASS** | Live `integrate.api.nvidia.com` calls returned HTTP 200 (`private/nvidia/nemotron-3.5-super-120b-a12b`), RAG & VLM queue verified; trial-tier hosting remains a P0 commercial migration item. |
| Computer vision accuracy | **PARTIAL** | Person/weapon(knife proxy)/vehicle geometry/zones work over `YOLOv8n` + `DeepSort`; PPE helmet/vest/smoke-fire are honestly labeled `unavailable`, and fall/forklift/accident remain `experimental` without custom fine-tuned weights. |
| Multi-camera scalability | **PARTIAL** | `1` cam (`29.10 FPS`), `2` cams (`23.82 FPS/cam`), `4` cams (`10.47 FPS/cam`) pass on GTX 1650; `8` cams degrades (`3.18 FPS/cam`); `16` cams stalled (`0.0 FPS` during 3s window). |
| Backend reliability | **PASS** | Non-blocking `IncidentQueueManager` (`0.389 ms`), camera reconnect backoff, corrupted-frame recovery, queue backpressure, Celery-to-asyncio fallback, and 8-thread concurrent DB writes verified. |
| Frontend functionality | **PASS** | `tsc --noEmit` (0 errors), `vite build` (3007 modules), live `/api/system/ai-status` runtime card, `/dashboard/platform-admin`, and zero mock dashboard arrays on core views. |
| Database readiness | **PARTIAL** | SQLite + 2 Alembic revisions (`a992f8df087e`, `38bca73d0431`) + PostgreSQL `QueuePool` tuning verified in code; live PostgreSQL & Redis servers **NOT TESTED** (`psql`/`redis-server`/`docker` not installed on host). |
| Tenant isolation | **PASS** | 2-org direct API + WebSocket penetration suite verified zero cross-tenant leakage across cameras, sites, incidents, signed media, vector DB, billing, AI usage, edge gateways, and RBAC. |
| Cybersecurity | **PASS** | Fernet RTSP credential encryption, SSRF private/link-local/scheme blocks, JWT refresh replay revocation, upload sanitization, and admin-only AI telemetry enforced. |
| Privacy | **PASS** | `PrivacyRedactor` blurs Haar faces + upper-28% person head bbox, strips EXIF via JPEG re-encode, purges expired files, and blocks external frames if `EXTERNAL_VLM_AUTHORIZED=false`. |
| Commercial licensing | **BLOCKED (conditional)** | Code/runtime supports `DETECTOR_BACKEND=onnx` (`MIT` runtime), but `ultralytics==8.3.240` (`AGPL-3.0`) is default unless customer supplies commercial ONNX weights; hosted `integrate.api.nvidia.com` is trial-tier only; `deep-sort-realtime` metadata lists `UNKNOWN`. |
| Billing | **PARTIAL** | Quota enforcement (`4`/`24`/`250` cameras), HMAC webhook verification, idempotency, and audit logging verified in sandbox mode; live Stripe/Razorpay processor keys & PCI checkout **NOT TESTED**. |
| Customer onboarding | **PASS** | Registration + email verification, org onboarding, RBAC team invites, scoped API keys, and 1-click 4-camera pilot bootstrap (`POST /api/cameras/pilot-demo`) verified. |
| Deployment | **NOT TESTED** | `docker-compose.yml`, `alembic`, and CI workflow exist, but `docker`, `psql`, and `redis-server` are absent on this host so container stack boot was not executed live. |
| Operational costs | **PARTIAL** | Inference token costs directly measured (`$0.000287` per 886-token VLM call); cloud compute/bandwidth/DB/storage modeled as transparent estimates requiring live staging billing validation. |

---

## 3. Prioritized Issue Register (`P0`–`P3`)

### P0 — Production / Commercial Blockers
1. **`P0-1` NVIDIA Hosted Trial Endpoint Terms & ~40 RPM Cap:** `https://integrate.api.nvidia.com/v1` is governed by NVIDIA Trial API Terms (shared evaluation logging, no SLA, ~40 RPM limit). Commercial multi-tenant customers must migrate to self-hosted NVIDIA NIM containers on dedicated GPUs or a paid commercial endpoint.
2. **`P0-2` Ultralytics `AGPL-3.0` License Contamination Risk:** Default `DETECTOR_BACKEND=yolo` executes `ultralytics==8.3.240` (`AGPL-3.0`). Commercial SaaS distribution must deploy `DETECTOR_BACKEND=onnx` with `MIT`-licensed `onnxruntime` and permissively licensed `.onnx` model weights (e.g., Apache-2.0 RT-DETR / commercial YOLO license).
3. **`P0-3` Missing Trained Industrial Weights for `unavailable`/`experimental` Plugins:** Hard hat (`ppe_helmet`), high-vis vest (`ppe_vest`), smoke/fire (`smoke_fire`), and `forklift` classes do not exist in standard COCO `yolov8n.pt`. Customer contracts must exclude these plugins until domain-trained commercial weights are deployed and evaluated.

### P1 — Engineering Gaps Addressed / Required Before Scale
4. **`P1-1` (Fixed in Audit) PostgreSQL Pooling & Alembic Observability Schema:** Added `QueuePool` (`pool_pre_ping=True`, `pool_size=10`, `max_overflow=20`, `pool_recycle=1800`) and Alembic migration `38bca73d0431`. Live PostgreSQL + Redis + Docker Compose smoke run remains `BLOCKED` locally until deployed on Docker/cloud host.
5. **`P1-2` (Fixed in Audit) COCO Vehicle Propagation & Authorized 4-Cam Demo Stream:** Added `YOLODetector.infer_full()` + `SyntheticDemoCapture` + `POST /api/cameras/pilot-demo` so COCO vehicles reach industrial/operational plugins and pilots run without customer CCTV.
6. **`P1-3` DeepSort Per-Camera ReID Embedder Bottleneck (>8 Cameras):** Instantiating separate PyTorch MobileNetV2 embedders inside each `Tracker()` caused 16-camera startup contention (`0.0 FPS` over 3s). Recommend shared/batched ReID extraction or IOU/ByteTrack-style lightweight association for >4 cameras per node.

### P2 — Operational Enhancements
7. **`P2-1` Live Payment Gateway Activation:** Wire `stripe` / `razorpay` SDK secrets cleanly on staging (currently sandbox HMAC webhooks only).
8. **`P2-2` Scale Endee Vector Store Beyond 50k Vectors:** `EndeeClient` currently loads SQLite/SQL rows into an in-memory Python cosine list; migrate to `pgvector` or external Endee engine for multi-million-incident scale.

### P3 — Dependency Maintenance
9. **`P3-1` Remaining Pytest Third-Party Warnings (3 warnings):** `starlette.testclient` `httpx` warning and `deep_sort_realtime` `pkg_resources` deprecation warning are inside upstream site-packages; in-repo `datetime.utcnow()` warning in `incident_builder.py` was resolved (`54/54` pass).
