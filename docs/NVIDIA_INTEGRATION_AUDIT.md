# SafeCity AI — NVIDIA Nemotron Integration & Runtime Technical Audit Report

**Audit Date:** 2026-12-04  
**Scope:** End-to-end verification of NVIDIA Nemotron integration across environment configuration, provider routing, live text & multimodal inference, RAG `/ask`, asynchronous incident intelligence, observability, and frontend UI transparency.

---

## 1. Antigravity Coding Agent Model Verification

- **Active Coding Agent Model & Provider:** **NOT VERIFIABLE programmatically from inside the agent session.** SafeCity's workspace environment variables contain `AGY_ENABLE_HUB` and `AGY_REQUIRE_AUTHENTICATED_UI_BOOTSTRAP`, plus a host `OPENAI_API_KEY`, none of which identify the model routing inside the Antigravity desktop harness.
- **How to Verify Manually:** Open the **Antigravity IDE Model Selector** dropdown in the bottom-right / composer toolbar of the chat pane to inspect the currently selected coding model and provider, and whether any NVIDIA Nemotron model is listed in your active Antigravity workspace settings.
- **Coding Agent vs. Application Separation:** SafeCity AI application code invokes `https://integrate.api.nvidia.com/v1` via `NVIDIA_API_KEY` at backend runtime (`NvidiaProvider`), completely independent of whichever coding model powers Antigravity.

---

## 2. Repository & Environment Configuration Audit

### 2.1 Codebase AI Provider Search Findings
| Component | File | Finding |
| :--- | :--- | :--- |
| Typed Settings | `backend/app/config/settings.py` | Loads `AI_PRIMARY_PROVIDER` (default `"nvidia"`), `NVIDIA_API_KEY`, `NVIDIA_BASE_URL` (`https://integrate.api.nvidia.com/v1`), `NVIDIA_MODEL` (`nvidia/nemotron-3.5-super-vl-120b-a12b`), plus dual fallback gate (`ALLOW_PROVIDER_FALLBACK` AND `FALLBACK_AUTHORIZED`). |
| NVIDIA Provider | `backend/app/services/providers/nvidia_provider.py` | Uses `AsyncOpenAI` pointed at `NVIDIA_BASE_URL` with `chat_template_kwargs.enable_thinking`, bounded timeouts (`ai_timeout_seconds`), retries (`ai_max_retries`), and jittered exponential backoff. |
| Provider Router | `backend/app/services/providers/router.py` | Routes to `NvidiaProvider` primary; circuit breaker (3 failures / 30s recovery), RPM rate limiter, concurrency semaphore (`ai_max_concurrency`), tenant-isolated TTL response cache, and strict opt-in fallback chain (`gemini`, `openai`). |
| Secondary Providers | `gemini_provider.py`, `openai_provider.py` | Inactive unless `AI_PRIMARY_PROVIDER` is changed OR both `ALLOW_PROVIDER_FALLBACK=true` and `FALLBACK_AUTHORIZED=true` are explicitly set. Even though `OPENAI_API_KEY` exists in the host environment, `fallback_enabled` is `False` so OpenAI is **never** silently called. |
| Docker & Env | `.env`, `.env.example`, `docker-compose.yml` | `.env` sets `NVIDIA_API_KEY` (`len=70`, starts with `nvapi-`, redacted), `NVIDIA_BASE_URL=https://integrate.api.nvidia.com/v1`, `NVIDIA_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b`. `docker-compose.yml` passes these variables to both `backend` and `celery_worker`. |

---

## 3. Live NVIDIA API Verification Results (No Mocks)

### 3.1 Live Text Inference Test
- **Test Prompt:** `"Explain the purpose of NVIDIA TensorRT in real-time computer vision inference in two sentences."`
- **Requested Provider / Base URL:** `nvidia` / `https://integrate.api.nvidia.com/v1`
- **Requested Model Identifier:** `nvidia/nemotron-3.5-super-vl-120b-a12b`
- **Returned Model Identifier (API response):** `private/nvidia/nemotron-3.5-super-120b-a12b`
- **HTTP Status Code:** `200`
- **Request ID:** `chatcmpl-99d06592-a2a5-4051-b6b2-c95de75f63e3` (`x-request-id`: `2fc7745c-a9ae-4a18-b56f-f9921608f6c0`)
- **Latency:** `1605.15 ms` (direct non-streaming probe); `1150.42 ms` (`ProviderRouter` streaming probe, `request_id`: `chatcmpl-2246e546-6f79-4fc6-8b47-6f2dddcbffc0`)
- **Token Consumption:** `prompt_tokens=36`, `completion_tokens=57`, `total_tokens=93` (streaming probe: `88` total tokens)
- **Fallback Activated:** `False`
- **Observed Response Excerpt:** *"NVIDIA TensorRT optimizes deep learning models for high-performance inference on NVIDIA GPUs by performing layer fusion, precision calibration, and kernel auto-tuning. This reduces latency and increases throughput, enabling real-time computer vision applications to process video streams efficiently with minimal delay."*

### 3.2 Live Multimodal (Vision) Inference Test
- **Input Image:** Authorized OpenCV-generated synthetic test frame (`640x360` JPEG base64 `data:image/jpeg;base64,...`, text `"SYNTHETIC TEST: FORKLIFT BAY 2"` with orange & yellow geometric shapes; zero customer CCTV footage).
- **HTTP Status Code:** `200`
- **Requested → Returned Model:** `nvidia/nemotron-3.5-super-vl-120b-a12b` → `private/nvidia/nemotron-3.5-super-120b-a12b`
- **Request ID:** `chatcmpl-98134d20-da3f-4e44-bf5e-84f244251d5c` (`x-request-id`: `f1b47204-185f-464c-95f2-1a6dfe2bc060`)
- **Latency:** `2102.99 ms`
- **Token Consumption:** `prompt_tokens=350`, `completion_tokens=203`, `total_tokens=553`
- **Visual Understanding Verified:** Correctly identified `"SYNTHETIC TEST: FORKLIFT BAY 2"`, the left solid orange rectangle, and the right yellow rectangular outline while explicitly flagging uncertainty (`"Image is synthetic and abstract; no real-world objects, forklifts, or bays are depicted"`).

---

## 4. End-to-End Pipeline Audits

### 4.1 RAG Pipeline (`User question -> Embedding -> Endee -> Context -> Nemotron -> /ask -> UI`)
- Executed `generate_rag_response` against a live SQLite + Endee test store containing a synthetic `FORKLIFT_PROXIMITY` incident at `Warehouse Alpha` (`cam-bay-2`).
- **Result:** `provider="nvidia"`, `model="nvidia/nemotron-3.5-super-vl-120b-a12b"`, `fallback_used=False`, `degraded=False`, `citations=['INC-1', 'EVT-1']`.
- Grounded response accurately cited both `[INC-1]` and `[EVT-1]` without invoking OpenAI or Gemini.

### 4.2 Real-Time Incident Intelligence (`Camera/Stream -> YOLOv8 -> DeepSORT -> EventEngine -> Keyframe Extraction -> Queue -> Nemotron -> DB -> WS`)
- Verified `CameraWorker._process_frame` (`camera_manager.py`), `run_live_stream` (`stream.py`), and `process_video` (`stream.py`) all enqueue candidate `ACCIDENT` / `VIOLENCE` / industrial events non-blockingly via `incident_queue`.
- Executed live end-to-end `IncidentQueueManager` test on a privacy-redacted synthetic `VIOLENCE` frame:
  - Non-blocking `enqueue_from_sync` returned in **`0.389 ms`**.
  - Background worker invoked real `NvidiaProvider` with `PrivacyRedactor` active (`redaction_applied=True`): `status="completed"`, `provider="nvidia"`, `model="nvidia/nemotron-3.5-super-vl-120b-a12b"`, `fallback_used=False`, `latency_ms=3100.28`, `total_tokens=886` (`$0.000287` est.).

---

## 5. Gaps Discovered & Fixes Implemented

| Issue Found During Audit | Fix Applied | File(s) Modified |
| :--- | :--- | :--- |
| Streaming `NvidiaProvider` did not capture upstream `chunk.id` (`request_id`) or API-returned `chunk.model`. | Extracted `request_id` and `returned_model` from streamed chunks and added them to `ProviderCallResult`. | `backend/app/models/intelligence.py`, `backend/app/services/providers/nvidia_provider.py` |
| `ProviderRouter` only logged/persisted successful calls; failed attempts lacked structured observability rows & `error_category`. | Added structured JSON logging (`safecity.ai_observability`) and DB persistence (`status="success"\|"failed"`, `requested_model`, `returned_model`, `request_id`, `fallback_used`, `error_category`) with no prompts/keys logged. Preserved `get_ai_usage_summary_db` counts over succeeded rows. | `backend/app/services/providers/router.py`, `backend/app/utils/database.py`, Alembic rev `38bca73d0431` |
| Missing admin-only `GET /api/system/ai-status` endpoint required for runtime transparency. | Added `GET /api/system/ai-status` gated by `require_roles("platform_super_admin", "org_owner", "org_admin")`. | `backend/app/routes/edge.py` |
| `/ask` returned HTTP 200 `{"error": ...}` on unhandled exception, and `/ask/vision` / `/events/{id}/analyze` omitted caller `organization_id` in AI metering. | Raised HTTP 500 on unhandled `/ask` failure and propagated `ctx.organization_id` into `llm_service.py` calls. | `backend/app/routes/ask.py`, `backend/app/routes/events.py`, `backend/app/services/llm_service.py` |
| `EmbeddingService._get_model()` attempted blocking HuggingFace Hub network download (~90s hang) when online without cached weights. | Defaulted `SentenceTransformer(..., local_files_only=not allow_download)` (`EMBEDDING_ALLOW_DOWNLOAD=false`) so `/ask` and indexing never stall. | `backend/app/services/embedding_service.py` |
| Frontend pages displayed static `"Nemotron"` labels regardless of runtime provider configuration and lacked `/api/system/ai-status` metrics. | Updated `SystemPage.tsx` with live AI Runtime Status card & conditional NVIDIA Nemotron badge; neutralized static `"Nemotron"` labels in `AnalyticsPage.tsx`, `VideoSearchPage.tsx`, `BillingPage.tsx`, and conditioned badge in `IncidentIntelligencePanel.tsx`. | `frontend/src/pages/SystemPage.tsx`, `AnalyticsPage.tsx`, `VideoSearchPage.tsx`, `BillingPage.tsx`, `IncidentIntelligencePanel.tsx` |

---

## 6. Post-Fix Automated Verification Results

- **Backend Test Suite** (`cd backend; python -m pytest tests/ -v`): **50 passed, 5 warnings in 73.32s** (includes new `tests/test_nvidia_observability.py` covering `request_id`, `returned_model`, failure logging, and `/api/system/ai-status` RBAC).
- **Frontend TypeScript Check** (`cd frontend; npx tsc --noEmit`): **Exited 0** (0 errors).
- **Frontend Production Build** (`cd frontend; npm run build`): **Exited 0** (`3007 modules transformed`, built in `31.80s`).

---

## 7. Final Verification Status Table

| Audit Area | Status | Evidence Summary |
| :--- | :--- | :--- |
| Antigravity active coding agent model detection | **NOT VERIFIABLE** | Not exposed via local env/API inside session; check manually in Antigravity Model Selector UI. |
| Repository & `.env` secret/provider audit | **PASS** | `NVIDIA_API_KEY`, `NVIDIA_BASE_URL`, `NVIDIA_MODEL` loaded from `.env`; dual fallback gate off (`ALLOW_PROVIDER_FALLBACK=false`). |
| Live NVIDIA text inference (`integrate.api.nvidia.com`) | **PASS** | HTTP 200, `private/nvidia/nemotron-3.5-super-120b-a12b`, `request_id` recorded, 88–93 tokens, ~1.15–1.61s. |
| Live NVIDIA multimodal (vision) inference | **PASS** | HTTP 200 on synthetic JPEG base64 frame, accurate visual observation + JSON schema compliance, 553 tokens, 2.10s. |
| End-to-end RAG `/ask` (`Endee` + `Nemotron`) | **PASS** | Real query grounded in `[INC-1]` & `[EVT-1]`, `provider=nvidia`, `fallback_used=False`, `degraded=False`. |
| Non-blocking real-time CV -> Incident Queue -> Nemotron VLM | **PASS** | `enqueue_from_sync` 0.389 ms; worker completed redacted frame analysis via NVIDIA (`886` tokens, `3100.28 ms`). |
| Structured AI observability & admin `GET /api/system/ai-status` | **PASS** | JSON structured logs + DB ledger (`requested_model`, `returned_model`, `request_id`, `status`, `error_category`); 403 for non-admins. |
| Frontend AI model runtime transparency | **PASS** | `SystemPage.tsx` displays live `/api/system/ai-status` metrics and conditional NVIDIA Nemotron status; verified by `tsc` & `vite build`. |
