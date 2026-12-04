# SafeCity AI — Repository Audit (Phase 0 Baseline)

**Audit Date:** 2026-12-03  
**Target Transformation:** Enterprise Video Intelligence and Industrial Safety Automation SaaS  
**Audited Hardware Baseline:**
- **OS:** Windows 11 (`Windows-11-10.0.26300-SP0`)
- **CPU / RAM:** 12 logical cores / 7.35 GB system RAM
- **GPU:** NVIDIA GeForce GTX 1650 (4.0 GB VRAM), PyTorch `2.6.0+cu124` (`CUDA available: True`)

---

## 1. Executive Summary

SafeCity AI currently operates as a **single-tenant prototype / MVP** combining a FastAPI + OpenCV + YOLOv8 + DeepSORT backend, an Endee-backed RAG endpoint upgraded with NVIDIA Nemotron (`nvidia/nemotron-3.5-super-vl-120b-a12b`), and a React/TypeScript frontend. While core live/uploaded video violence & weapon detection, WebSocket alerting, and the Nemotron incident intelligence pipeline function cleanly in single-node development, the system is **not yet commercially multi-tenant, secure for public SaaS, or industrial-safety complete**.

Major blockers to commercial B2B launch include:
1. **No multi-tenancy or RBAC enforcement** (`Organization -> Site -> Camera -> Rule -> Incident` hierarchy is absent; core APIs and `/events` static media are unauthenticated).
2. **AGPL-3.0 licensing risk** from `ultralytics==8.3.240` for closed-source commercial SaaS distribution.
3. **Mocked frontend modules** (`CamerasPage`, `AnalyticsPage`, `ReportsPage`, `SystemPage`, `IntelligenceCenterPage`, and settings tabs use `mockData.ts` / simulated `setTimeout` flows).
4. **Security exposures** (hardcoded fallback JWT secret, `CORS allow_origins=["*"]` with credentials, unvalidated RTSP/local path inputs, unsanitized upload filenames, and unencrypted camera credentials).
5. **Single-model CV coverage** (`yolov8n.pt` COCO classes only — no PPE/helmet/vest, forklift proximity, fall pose classification, fire/smoke, or polygon safety rules).

---

## 2. Feature Inventory: Implemented vs. Partial vs. Missing

| Area | Status | Observed Implementation | Gaps |
| :--- | :--- | :--- | :--- |
| **CV Detection & Tracking** | **Implemented (Basic)** | `YOLODetector` (`yolov8n.pt`, COCO `0=person`, `43=knife`, `76=scissors`, `24=backpack`), `Tracker` (`DeepSort`), `EventEngine` (`VIOLENCE` pairwise proximity `<120px` + speed `>8` for `>=5` frames) in `backend/app/inference/` | Filename `yolo_pose.py` does not actually load pose weights; no PPE, forklift, fall, fire/smoke, zone polygon, line-crossing, or per-camera calibration |
| **Video Ingestion & Streaming** | **Partial** | `run_live_stream` (single global `cv2.VideoCapture(0)`), `process_video` (`/stream/video`, `/analyze-upload`), MJPEG `/stream/live/feed`, rolling MP4/JPG clip saver (`clip_saver.py`) | Single webcam only; no multi-camera worker supervisor, no RTSP/ONVIF manager, no health/FPS/latency telemetry; `process_video(path)` allows arbitrary local path reads |
| **NVIDIA Nemotron Intelligence** | **Implemented (MVP)** | Async `NvidiaProvider` (`AsyncOpenAI`), `ProviderRouter` (timeouts, retries, exponential backoff, RPM limiter, opt-in fallback), `PrivacyRedactor` (face/plate blur), `IncidentQueueManager`, `StructuredIncidentAnalysis` Pydantic validation | Missing circuit breaker, response cache, token/cost ledger, and multi-tenant scoping; `nvidia_enable_thinking` & reasoning token accounting need cost tracking |
| **RAG & Video Search** | **Partial** | `EmbeddingService` (`all-MiniLM-L6-v2`), `EndeeClient` (in-memory cosine store), `rag_pipeline.py` (untrusted-context isolation + `[INC-*]`/`[EVT-*]` citations) | `EndeeClient` is an in-memory Python list placeholder (no persistence across restarts); no tenant filtering, no metadata/time-range/severity hybrid filters, no vision embeddings; `scripts/seed_data.py` payload mismatches `/ingest` schema (`IncidentRequest`) |
| **Incident Management** | **Partial** | `EventDB` + `IncidentIntelligenceDB`, `/api/list`, `/api/intelligence/*`, `pending_review / confirmed / escalated / false_positive` review actions | Missing full lifecycle (`Detected -> Pending Review -> Confirmed -> Assigned -> In Progress -> Resolved -> Archived`), operator assignment, comments, PDF export, and evaluation dataset export |
| **Auth & Multi-Tenancy** | **Partial / Unsafe** | JWT login/register/profile/reset in `routes/auth.py` + `utils/auth.py` (`bcrypt` + `HS256`) | No `organizations`, `sites`, or RBAC enforcement; hardcoded fallback `JWT_SECRET`; no email verification, refresh token rotation, MFA, brute-force lockout, or API keys |
| **Notifications** | **Partial** | `utils/sms.py` (Twilio mock/send) & `utils/email.py` (SMTP password reset) | No Slack, Teams, Telegram, WhatsApp, or generic webhooks; no severity routing, quiet hours, retry queue, or delivery audit |
| **Frontend Dashboard** | **Partial** | Real integrations: Login/Profile (`/api/auth/*`), Alert Feed (`/api/list` + `/ws`), Copilot (`/ask`), Video Upload (`/analyze-upload`), Live Webcam toggle (`/stream/live/*`), `IncidentIntelligencePanel` (`/api/intelligence/*`) | `CamerasPage`, `AnalyticsPage`, `ReportsPage`, `SystemPage`, `IntelligenceCenterPage`, `PricingPage`, and Settings tabs use `mockData.ts` or static UI; `frontend/src/lib/supabase.ts` & `supabase/migrations/` are dead Bolt scaffolding |
| **Edge AI Gateway** | **Missing** | None | No edge agent, offline store-and-forward buffer, heartbeat, or hardware capability auto-detection |
| **Billing & Onboarding** | **Missing** | Static `PricingPage.tsx` (placeholder USD `$499/$1,499`) | No subscription plans, camera quotas, Stripe/Razorpay webhooks, or onboarding wizard |

---

## 3. Existing Nemotron Integration Review

Inspected files:
- `backend/app/config/settings.py`
- `backend/app/models/intelligence.py`
- `backend/app/services/providers/{base,nvidia_provider,openai_provider,gemini_provider,router}.py`
- `backend/app/services/incident_analyzer.py`, `incident_queue.py`, `privacy_service.py`, `rag_pipeline.py`, `llm_service.py`

**Strengths to preserve:**
- Uses `AsyncOpenAI` against `https://integrate.api.nvidia.com/v1` with `nvidia/nemotron-3.5-super-vl-120b-a12b`.
- Non-blocking `IncidentQueueManager` isolates the real-time CV loop from remote VLM latency.
- Dual-gated fallback (`ALLOW_PROVIDER_FALLBACK` + `FALLBACK_AUTHORIZED`) prevents silent data egress.
- `PrivacyRedactor` blurs Haar faces, person head-regions (`top 28%`), and plate regions and re-encodes JPEGs before outbound transmission.
- `StructuredIncidentAnalysis` enforces `is_calibrated_probability = False` and `human_review_required = True`.

**Gaps to address in Phase 3:**
- Add a stateful **circuit breaker** (open/half-open/closed) on `ProviderRouter` to avoid hammering failing endpoints.
- Track **token usage** (from stream `usage` chunks with `stream_options={"include_usage": True}` or estimator fallback) and **estimated USD/INR inference cost** per incident and per tenant.
- Add **response caching** (e.g., TTL cache on identical `/ask` policy queries within a tenant).
- Scope all intelligence records, redacted snapshots, and RAG retrievals strictly by `organization_id`.

---

## 4. Technical Debt, Duplication & Architectural Weaknesses

1. **Dual Divergent Schemas**: `frontend/supabase/migrations/20260606030329_001_initial_schema.sql` (`profiles.full_name`, UUIDs) diverges from FastAPI `backend/app/utils/database.py` (`UserDB.name`, integer IDs) and causes TypeScript mismatches (`Navbar.tsx`, `mockData.ts`).
2. **Legacy Unused Frontend Code & TypeScript Hygiene**: `npm run typecheck` (`tsc --noEmit -p tsconfig.app.json`) fails on pre-existing untouched pages (`App.tsx` `Toaster theme`, unused imports in `AnalyticsPage.tsx`, `DashboardPage.tsx`, `AlertFeed.tsx`, etc.). `vite build` succeeds (`✓ 3000 modules`).
3. **Eager Heavy Imports**: `embedding_service.py` loads `SentenceTransformer('all-MiniLM-L6-v2')` and `stream.py` loads `YOLODetector()` + `DeepSort()` at module import time, slowing test startup and preventing clean multi-worker camera scaling.
4. **Duplicate Stream Loops**: `run_live_stream` and `process_video` in `backend/app/routes/stream.py` duplicate frame-drawing, rolling pre/post buffer recording, DB save, and enqueue logic.
5. **Broken Seed Script**: `scripts/seed_data.py` posts `{incident_id, description, location, timestamp}` to `/ingest`, while `routes/ingest.py` expects `{audio_score, posture, emotion, location}`.
6. **In-Memory Endee Placeholder**: `EndeeClient` (`self.storage = []`) loses all vector embeddings on server restart.
7. **Frontend `useSafeCityAPI` Hardcoded Camera Metadata**: Maps every backend event to `'Main Entrance Camera'` regardless of actual camera/site.

---

## 5. Security Vulnerabilities Identified

| Severity | Finding | Location |
| :--- | :--- | :--- |
| **Critical** | Unauthenticated `/api/list`, `/api/intelligence/*`, `/ask`, `/ingest`, `/search`, `/stream/*`, `/analyze-upload` | `backend/app/routes/*.py`, `main.py` |
| **Critical** | Public static exposure of raw snapshots & MP4 clips at `/events` without auth or tenant checks | `backend/app/main.py` |
| **Critical** | Arbitrary local video path read via `POST /stream/video?path=...` & unsanitized `temp_{file.filename}` write | `backend/app/routes/stream.py`, `main.py` |
| **High** | Hardcoded fallback JWT signing key `"super-secret-safecity-key"` | `backend/app/utils/auth.py` |
| **High** | `CORSMiddleware` configured with `allow_origins=["*"]` and `allow_credentials=True` | `backend/app/main.py` |
| **High** | No SSRF protection for future RTSP/IP camera URL registration (`127.0.0.1`, `169.254.169.254`, private subnets without policy) | Planned camera registry |
| **Medium** | Unrestricted file extension / size on avatar upload (`os.path.splitext(file.filename)[1]`) | `backend/app/routes/auth.py` |
| **Medium** | No brute-force rate limiting on `/api/auth/login` or `/forgot-password` | `backend/app/routes/auth.py` |

---

## 6. Third-Party Dependency & Model License Audit

| Component | Version | License | Commercial SaaS Impact |
| :--- | :--- | :--- | :--- |
| `ultralytics` + `yolov8n.pt` | `8.3.240` | **AGPL-3.0** | **BLOCKER for closed-source commercial SaaS** unless an Ultralytics Commercial License is purchased OR replaced with Apache-2.0/MIT inference runtime (e.g., ONNX Runtime + Apache-2.0 YOLOX / RT-DETR / RF-DETR weights). |
| `nvidia/nemotron-3.5-super-vl-120b-a12b` (NIM) | Hosted API | NVIDIA Developer / NIM Terms | Free NVIDIA API catalog (`integrate.api.nvidia.com`) is for **development/prototyping**, not commercial SLA production. Commercial deployment requires NVIDIA AI Enterprise / paid NIM API or self-hosted NIM licensing. |
| `opencv-python` / `headless` | `4.12.0` | Apache-2.0 | Commercial-friendly. |
| `fastapi`, `pydantic`, `sqlalchemy` | `0.136.3` / `2.12.5` / `2.0.43` | MIT | Commercial-friendly. |
| `openai`, `google-genai`, `groq`, `sentence-transformers` | `2.17.0` / `2.7.0` / `1.2.0` / `5.6.0` | Apache-2.0 | Commercial-friendly (subject to API terms for hosted models). |
| `torch` | `2.6.0+cu124` | BSD-3-Clause | Commercial-friendly. |
| `celery` / `uvicorn` | `5.6.3` / `0.38.0` | BSD-3-Clause | Commercial-friendly. |
| `redis` | `8.0.0` | MIT | Commercial-friendly (Python client); note Redis Server 7.4+ uses RSALv2/SSPLv1 vs Redis 7.0/7.2 BSD-3-Clause or Valkey (BSD-3-Clause). |
| `deep-sort-realtime` | `1.3.2` | **UNKNOWN** in wheel metadata (repo historically MIT/Apache-derived) | Must verify upstream GitHub `LICENSE` file before commercial shipping or replace with MIT/BSD ByteTrack/OC-SORT. |

---

## 7. Baseline Tests & Performance Measurement

- **Automated Backend Suite (`python -m pytest backend/tests/ -v`)**: **17/17 passing** (7.24s) covering async provider mocks, timeouts/retries, 429 rate-limit backoff, unauthorized-fallback rejection, malformed JSON recovery, privacy face redaction, retention cleanup, queue dedup/cooldown/backpressure, `EventEngine` regression, RAG untrusted-context isolation, and intelligence/review APIs.
- **Benchmark Baseline (`python backend/benchmarks/benchmark_pipeline.py --frames 300`)**:
  - `EventEngine` loop before queue hook: `176,439.5` FPS (`300` frames); after non-blocking queue hook: `123,604.3` FPS (sub-millisecond total enqueue overhead).
  - Synthetic VLM evaluation (deterministic mock, `4` samples): `Precision 1.0`, `Recall 1.0`, `F1 1.0`, `FPR 0.0`, `Hallucination Rate 0.0`, `P50 82.4 ms`, `P95 1776.9 ms` (cold Haar XML load on first sample).
- **Frontend Build**: `npm run build` (`vite build`) passes in `24.24s` (`3000 modules`); `tsc --noEmit` fails only on pre-existing untouched legacy files.
- **Note on Live YOLOv8n Hardware Baseline**: On GTX 1650 (4 GB VRAM) + 7.35 GB RAM, `yolov8n.pt` (640x640 FP32/FP16) fits comfortably for 1–4 concurrent sampled streams (~10–25 FPS total budget on 4 GB VRAM); scaling beyond 4 cameras on a single box requires ONNX/TensorRT FP16 + frame sampling (e.g., 5–10 FPS per camera) or Edge Gateway distribution.
