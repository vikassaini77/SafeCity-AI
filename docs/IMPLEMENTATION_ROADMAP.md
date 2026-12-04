# SafeCity AI — Implementation Roadmap (Phases 0–6)

## Phase Overview & Acceptance Gates

| Phase | Goal | Key Acceptance Criteria |
| :--- | :--- | :--- |
| **Phase 0 — Repository Audit** | Inspect full codebase, baseline tests/hardware, document architecture & risks | All 6 `docs/*.md` completed; `pytest` baseline (17/17) & hardware metrics recorded |
| **Phase 1 — Sellable Industrial Safety MVP** | Modular detection plugins, multi-camera RTSP/upload supervisor, polygon/line rules, incident lifecycle, human review, multi-channel notifications | Per-camera isolated workers; 1 failed camera doesn't stall others; zone/line rules fire accurately; full incident lifecycle + Slack/Email/Webhook mock/adapter tests pass |
| **Phase 2 — SaaS Foundation (Multi-Tenancy & Auth)** | Organization -> Site -> Camera -> Rule -> Incident schema, Alembic migrations, RBAC (7 roles), JWT refresh/revocation, SSRF/CORS/upload hardening, onboarding wizard | Cross-tenant isolation tests prove zero data/WS/vector/media leakage; unauthenticated `/events` removed; `tsc` & `pytest` security tests pass |
| **Phase 3 — AI Intelligence & Hybrid Video Search** | Nemotron circuit breaker, token/cost ledger, response cache, persistent Endee + SQL hybrid search, automated PDF/CSV reports, real analytics | `/ask` & `/search/hybrid` filter by tenant/site/camera/time/severity with citations; system operates cleanly when Nemotron is offline |
| **Phase 4 — Edge AI Gateway** | Standalone Edge Gateway agent, hardware auto-detection (CPU/CUDA/ONNX/TRT), local redaction, SQLite offline buffer, idempotent sync | Disconnect/reconnect sync tests pass with zero duplicate incidents; heartbeat & gateway version visible in UI |
| **Phase 5 — Commercialization & Frontend Redesign** | Enterprise UI redesign (public site, real customer console, platform admin), sandbox Razorpay/Stripe billing, metered quotas, synthetic demo | Zero `mockData.ts` in customer app; zero non-functional buttons; webhook signature + idempotency tests pass |
| **Phase 6 — Enterprise Hardening & Pilot** | Observability (Prometheus/Grafana), CI/CD vulnerability scanning, load/chaos tests, license resolution (Ultralytics AGPL replacement/licensing), 14-day pilot | Load test passes target camera concurrency; security regression green; pilot playbook & commercial license signed off |

---

## Detailed Phase 1 Implementation Plan (Small, Testable Increments)

Phase 1 will be delivered in **5 small increments** so each change is verified without breaking existing features:

### Increment 1.1 — Detection Plugin Architecture & Industrial Safety Evaluators (**Completed**)
- **Scope**: Created `backend/app/inference/plugins/` (`__init__.py`, `base.py`, `geometry.py`, `industrial.py`, `security.py`, `operational.py`, `registry.py`) and `backend/tests/test_phase1_1_plugins.py`.
- **Verified Results**: `python -m pytest backend/tests/ -v` passed **22/22** tests (`6.79s`), covering 24 plugins, honest `unavailable`/`experimental` status labeling, 4-point homography calibration, polygon temporal verification, line-crossing directionality, unattended objects, non-biometric counters, and `EventEngine` regression.
- **Known Limitations**: Specialized PPE (`ppe_helmet`, `ppe_vest`, `ppe_compliance`) and `smoke_fire` plugins require validated external weights (`PPE_WEIGHTS_PATH` / `FIRE_WEIGHTS_PATH`) before activation; `worker_fall`, `forklift_proximity`, `unsafe_vehicle`, and `accident_detection` remain `experimental` heuristics until custom industrial weights/datasets are validated; `DetectionPluginRegistry` is not yet wired into `camera_manager` / `stream.py` (scheduled for Increment 1.2/1.3).

### Increment 1.2 — Multi-Camera Stream Manager & Safe Video Ingestion (**Completed**)
- **Scope**: Created `backend/app/utils/security.py`, `backend/app/services/camera_manager.py`, `backend/app/routes/cameras.py`, `backend/tests/test_phase1_2_cameras.py`; extended `backend/app/utils/database.py` with `CameraDB`; hardened `backend/app/routes/stream.py` and `backend/app/main.py`.
- **Verified Results**: `python -m pytest backend/tests/ -v` passed **25/25** tests (`20.45s`), verifying Fernet credential encryption, stream URL masking, SSRF blocking (`file://`, `169.254.169.254`, loopback), upload/path-traversal rejection, Camera CRUD + maintenance mode, isolated multi-camera workers, and automatic reconnection.
- **Known Limitations**: Real ONVIF WS-Discovery/SOAP probing is not yet implemented (ONVIF cameras connect via validated RTSP/HTTP profile URLs); camera endpoints currently remain open without Phase 2 tenant/RBAC auth guards; `/events` static mount remains active until Phase 2 signed media URLs replace it.

### Increment 1.3 — Safety Rule Builder Engine & Persistence (**Completed**)
- **Scope**: Added `SafetyRuleDB` & `RuleAuditLogDB` in `backend/app/utils/database.py`, `backend/app/services/rule_engine.py`, `backend/app/routes/rules.py`, `backend/tests/test_phase1_3_rules.py`, and wired `rule_evaluator` into `CameraWorker` (`camera_manager.py`) and `main.py`.
- **Verified Results**: `python -m pytest backend/tests/ -v` passed **28/28** tests (`18.16s`), verifying schedule modes (`always`, `working_hours`, `after_hours`, overnight `custom`), geometry validation, version incrementing, audit snapshots, multi-rule concurrent evaluation, and `/api/rules/{id}/test` dry-run simulation.
- **Known Limitations**: Rule scheduling uses server local time until Phase 2 site-timezone binding; interactive SVG polygon/line drawing UI is scheduled for Increment 1.5; notification dispatch on escalation policies is scheduled for Increment 1.4.

### Increment 1.4 — Full Incident Lifecycle & Notification Dispatch (**Completed**)
- **Scope**: Extended `EventDB` and added `IncidentCommentDB` & `NotificationLogDB` in `backend/app/utils/database.py`; created `backend/app/utils/exporters.py`, `backend/app/services/notifications/` (`__init__.py`, `dispatcher.py`), `backend/app/routes/incidents.py`, and `backend/tests/test_phase1_4_incidents_notifications.py`; registered router in `main.py`.
- **Verified Results**: `python -m pytest backend/tests/ -v` passed **30/30** tests (`25.36s`), verifying full lifecycle transitions (`pending_review -> confirmed -> assigned -> in_progress -> resolved -> archived`, `false_positive`), timeline comments, filtering, CSV & valid PDF 1.4 export, strictly human-verified feedback dataset export, and mocked multi-channel notification routing, quiet-hours bypass, dedup, retries, and ack.
- **Known Limitations**: Live Slack/Teams/Telegram/WhatsApp HTTP adapters are stubbed to safe `mocked` mode by default until customer webhook/API tokens are configured in Phase 5; automatic escalation timer background sweep is not yet wired to a periodic scheduler.

### Increment 1.5 — Frontend Industrial Safety Wiring (Cameras, Rules, Incidents) (**Completed**)
- **Scope**: Rewired `frontend/src/pages/CamerasPage.tsx` to real `/api/cameras/*` APIs (register, test connection, start/stop, maintenance toggle, delete); created `frontend/src/pages/RulesPage.tsx` (interactive SVG polygon/line Safety Rule Builder, rule dry-run testing, audit history, and honest plugin capability catalog); wired `AlertsPage.tsx` and `AlertFeed.tsx` to `/api/incidents/{id}/lifecycle` and PDF investigation reports; updated `App.tsx`, `Sidebar.tsx`, and `types/index.ts`.
- **Verified Results**: `npm run build` (`vite build`) succeeded (`✓ 3001 modules transformed`, `19.18s`); `tsc --noEmit` reported zero errors in `CamerasPage.tsx`, `RulesPage.tsx`, and `types/index.ts`; `python -m pytest backend/tests/ -v` passed **30/30** tests (`25.27s`).
- **Known Limitations**: `LiveFeedsPage.tsx`, `AnalyticsPage.tsx`, `ReportsPage.tsx`, `SystemPage.tsx`, and `IntelligenceCenterPage.tsx` still contain legacy mock data until Phase 3/5; multi-tenant login/RBAC guards and signed media URLs are scheduled for **Phase 2**.

---

## Detailed Phase 2 Implementation Plan & Progress

### Increment 2.1 — Multi-Tenant Schema, 7-Role RBAC & Auth Hardening (**Completed**)
- **Scope**: Added `OrganizationDB`, `SiteDB`, `OrgMembershipDB`, `SessionDB`, `ApiKeyDB`, `AuditLogDB` plus `organization_id`/`site_id` columns and non-destructive `ALTER TABLE` migrations on `UserDB`, `CameraDB`, `SafetyRuleDB`, `EventDB`, `IncidentIntelligenceDB` in `backend/app/utils/database.py`. Rewrote `backend/app/utils/auth.py` and `backend/app/routes/auth.py` for 7-role RBAC, rotating refresh tokens with reuse revocation, email verification, brute-force rate limiting, production `JWT_SECRET` enforcement, avatar validation, and API key auth. Added `backend/app/routes/orgs.py` (`/api/orgs/*`, `/api/sites`) and explicit CORS allowlist in `main.py`.
- **Verified Results**: `python -m pytest backend/tests/ -v` passed **33/33** tests (`42.37s`).
- **Known Limitations**: Existing camera/rule/incident/intelligence/Endee/WebSocket endpoints remained single-tenant until **Increment 2.2**.

### Increment 2.2 — Strict Tenant Isolation, Protected Signed Media & WebSocket Rooms (**Completed**)
- **Scope**: Enforced `AuthContext`/`require_roles` + `organization_id` isolation across `cameras.py`, `rules.py`, `incidents.py`, `events.py`, `intelligence.py`, `ingest.py`, `search.py`, `ask.py`, `stream.py`, `trtc.py`, and `/analyze-upload`; updated `endee_client.py`, `retriever.py`, `rag_pipeline.py`, `notification_dispatcher`, `incident_queue.py`, `incident_analyzer.py`, `camera_manager.py`, and `database.py` to propagate and filter strictly by `organization_id`; scoped `ConnectionManager` (`socket_manager.py`) + `/ws` to authenticated per-organization rooms; removed public `/events` static mount and added HMAC-signed & tenant-verified `backend/app/routes/media.py` (`/api/media/sign`, `/api/media/{file_path:path}`); lazy-loaded `stream.py` YOLO init via `_get_stream_pipeline()`. Added `backend/tests/test_phase2_2_tenant_isolation.py`.
- **Verified Results**: From `backend/`, `python -m pytest tests/ -v` passed **35/35** tests (`59.53s`), proving unauthenticated rejections (`401`/`404`/`1008`), cross-tenant `404`/`403` isolation across CRUD/PDF/Endee/media/WebSockets, and camera quota enforcement (`403`).
- **Known Limitations**: In-memory Endee store resets across process restarts unless persistent Endee HTTP service is connected (scheduled for **Phase 3**).

### Increment 2.3 — Frontend Multi-Tenant Auth, Signed Media, Onboarding Wizard & Workspace UI (**Completed**)
- **Scope**: Added `GET /api/orgs` in `backend/app/routes/orgs.py` (with coverage in `test_phase2_1_auth_orgs.py`) for active organization listing/switching. Built single-flight JWT refresh-rotation & `X-Organization-Id` headers (`frontend/src/lib/api.ts`), `<ProtectedImage>` signed/authenticated media renderer (`frontend/src/components/ui/ProtectedImage.tsx`), multi-tenant `useAuthStore` + org switching + `safecity:auth-expired` handling (`frontend/src/store/authStore.ts`, `frontend/src/types/index.ts`), and authenticated tenant WebSocket + signed media wiring in `useSafeCityAPI.ts`. Replaced direct unauthenticated `fetch()` calls and PDF/snapshot links across `CamerasPage.tsx`, `RulesPage.tsx`, `AlertsPage.tsx`, `AlertFeed.tsx`, `IncidentIntelligencePanel.tsx`, `ChatbotWidget.tsx`, `VideoUpload.tsx`, `CameraFeed.tsx`, and `LiveFeedsPage.tsx`. Added Organization + Industry fields to `RegisterPage.tsx`, 4-step Onboarding Wizard (`frontend/src/pages/OnboardingPage.tsx`), Workspace/Sites/Team-RBAC/API-Keys/Audit-Logs console (`frontend/src/pages/OrganizationPage.tsx`), and Navbar Org Switcher + Sidebar/App routes (`Navbar.tsx`, `Sidebar.tsx`, `App.tsx`).
- **Verified Results**: From `backend/`, `python -m pytest tests/ -v` passed **35/35** tests (`67.66s`); from `frontend/`, `npx tsc --noEmit` reported **0** errors across all 20 Increment 2.3 files, and `npm run build` (`vite build`) succeeded (`✓ 3004 modules transformed`, `41.97s`).
- **Known Limitations**: Forgot-password / reset-password routes use relative paths and rely on reverse proxy or dev proxy if not pointed to `API_URL`; legacy `AnalyticsPage.tsx`, `ReportsPage.tsx`, `SystemPage.tsx`, and `IntelligenceCenterPage.tsx` still contain legacy placeholder data pending **Phase 3 & Phase 5** rewiring; pre-existing TypeScript warnings remain in untouched legacy files outside Increment 1.5/2.3.

---

## Detailed Phase 3 Implementation Plan & Progress

### Increment 3.1 — Circuit Breakers, Token/Cost Ledger, Cache, Persistent Endee & Hybrid Search (**Completed**)
- **Scope**: Added `CircuitBreaker`, `ProviderCircuitOpenError`, token/cost estimation (`base.py`, `nvidia_provider.py`), bounded tenant-isolated `ResponseCache`, and automatic usage recording (`AiUsageLogDB`) in `backend/app/services/providers/router.py`; added `EndeeVectorDB` SQLite-backed persistence synced into `EndeeClient` (`endee_client.py`) plus multi-filter support (`camera_id`, `site_name`, `event_type`, `severity`, `start_time`, `end_time`) in `retriever.py`, `search.py`, and `ask.py`; implemented `POST /search/hybrid` (`run_hybrid_video_search` in `rag_pipeline.py`), `GET /api/intelligence/usage` (`intelligence.py`), and real SQL operational metrics `GET /api/analytics/summary` (`incidents.py` + `database.py`), plus auto-indexing completed VLM analyses into Endee (`incident_analyzer.py`). Added `backend/tests/test_phase3_1_intelligence_hybrid_search.py`.
- **Verified Results**: From `backend/`, `python -m pytest tests/ -v` passed **38/38** tests (`54.49s`), proving circuit-breaker tripping/short-circuiting/half-open recovery, tenant-isolated cache hits vs zero cross-tenant leakage, persistent Endee survival across simulated restart, metadata/facility hybrid search with `[EVT-*]` citations and degraded fallback, and real SQL analytics computation.
- **Known Limitations**: Token counts on streaming calls without provider `usage` chunks fall back to ~4 chars/token heuristic estimation; visual embedding generation for image-to-image search without `all-MiniLM-L6-v2` relies on text/VLM incident summaries unless CLIP/SigLIP vision embeddings are enabled; frontend search/analytics/reports UI (`VideoSearchPage`, `AnalyticsPage`, `ReportsPage`) is scheduled for **Increment 3.2**.

### Increment 3.2 — Hybrid Video Search UI, Real Facility Analytics & Automated Reports (**Completed**)
- **Scope**: Created `frontend/src/pages/VideoSearchPage.tsx` (`/dashboard/search`) wired to `POST /search/hybrid` with tenant site/camera/event/severity/date filters, evidence-grounded citations, signed snapshot previews, clip playback, and PDF dossier downloads. Rewrote `frontend/src/pages/AnalyticsPage.tsx` (removing `mockData`) to display real SQL `/api/analytics/summary` metrics, cross-facility comparisons, and `/api/intelligence/usage` token/cost/cache & circuit breaker telemetry. Rewrote `frontend/src/pages/ReportsPage.tsx` (removing `mockData`) for authenticated PDF incident dossiers, CSV exports, human-verified ML feedback dataset exports, and on-demand `/ask` executive safety briefs. Registered routes in `App.tsx` and `Sidebar.tsx`.
- **Verified Results**: From `frontend/`, `npx tsc --noEmit` reported **0** errors across all 5 Increment 3.2 files and `npm run build` (`vite build`) passed (`✓ 3005 modules transformed`, `45.15s`); from `backend/`, `python -m pytest tests/ -v` passed **38/38** tests (`71.92s`).
- **Known Limitations**: `SystemPage.tsx`, `LiveFeedsPage.tsx`, and `IntelligenceCenterPage.tsx` still contain legacy placeholder widgets scheduled for **Phase 4 & Phase 5** rewiring; pre-existing TypeScript warnings remain in untouched legacy files.

---

## Detailed Phase 4 Implementation Plan & Progress

### Increment 4.1 — Standalone Edge AI Gateway, Offline Spool & System Health Telemetry (**Completed**)
- **Scope**: Created `backend/app/edge_gateway/` (`__init__.py`, `hardware.py`, `spool.py`, `agent.py`) providing CPU/CUDA/ONNX/TensorRT hardware auto-detection, pre-transmission local `PrivacyRedactor` face/person redaction, bounded SQLite offline event buffering (`edge_pending_events`), and idempotent sync. Extended `backend/app/utils/database.py` (`EdgeGatewayDB`, `EventDB.idempotency_key`), created `backend/app/routes/edge.py` (`/api/edge/heartbeat`, `/api/edge/sync`, `/api/edge/gateways`, `/api/system/health`), and mounted it in `main.py`. Rewired `frontend/src/pages/SystemPage.tsx` (removing `mockData`) to live hardware/queue telemetry and connected Edge Gateways. Added `backend/tests/test_phase4_edge_gateway.py`.
- **Verified Results**: From `frontend/`, `npx tsc --noEmit` reported **0** errors on `SystemPage.tsx` and `npm run build` (`vite build`) passed (`✓ 3005 modules transformed`, `31.76s`); from `backend/`, `python -m pytest tests/ -v` passed **40/40** tests (`74.16s`), proving hardware auto-detection, local redaction before spooling, disconnect/reconnect partial failure recovery with zero duplicate incidents, and strict cross-tenant isolation.
- **Known Limitations**: Edge Gateway runs as an embeddable Python package/agent callable via CLI or supervisor rather than a pre-built Docker/systemd appliance image; `LiveFeedsPage.tsx` and `IntelligenceCenterPage.tsx` still reference legacy `mockData` items pending **Phase 5**.

---

## Detailed Phase 5 Implementation Plan & Progress

### Increment 5.1 — Subscription Plans, Sandbox Billing, Metered Quotas & Mock Cleanup (**Completed**)
- **Scope**: Added `BillingEventDB`, `apply_billing_event_idempotent_db`, and `list_billing_events_db` in `backend/app/utils/database.py`. Created `backend/app/routes/billing.py` (`/api/billing/plans`, `/api/billing/history`, `/api/billing/sandbox-checkout`, `/api/billing/webhook` with HMAC-SHA256 verification and replay idempotency) and mounted it in `main.py`. Built `frontend/src/pages/BillingPage.tsx` (`/dashboard/billing` + Sidebar/App routes) showing metered camera quotas, AI cost metering, plan tiers (`starter`, `growth`, `enterprise`), and sandbox checkout. Removed `mockData.ts` from customer dashboard views (`DashboardPage.tsx`, `LiveFeedsPage.tsx`, `AlertsPage.tsx`), leaving only `LandingPage.tsx` synthetic marketing showcase. Added `backend/tests/test_phase5_billing.py`.
- **Verified Results**: From `frontend/`, `npx tsc --noEmit` reported **0** errors across all 6 Phase 5 files and `npm run build` (`vite build`) passed (`✓ 3006 modules transformed`, `21.55s`); from `backend/`, `python -m pytest tests/ -v` passed **41/41** tests (`59.16s`), proving RBAC enforcement (`403`), HMAC signature verification (`401`), idempotent webhook replay deduplication, and metered camera quota upgrades (`4 -> 24 -> 250`).
- **Known Limitations**: Billing runs strictly in sandbox mode (`stripe_sandbox` / `razorpay_sandbox`); live payment gateway credentials/SDKs are intentionally not activated without explicit production deployment approval.

---

## Detailed Phase 6 Implementation Plan & Progress

### Increment 6.1 — Observability, CI/CD, Commercial Detector Mitigation, Load Verification & Pilot Playbook (**Completed**)
- **Scope**: Implemented Prometheus exposition endpoint `/metrics` and HTTP timing middleware (`backend/app/routes/observability.py`, `backend/app/main.py`), Grafana starter dashboard (`monitoring/grafana_dashboard.json`), GitHub Actions CI + secret-leak scan workflow (`.github/workflows/ci.yml`), AGPL-free `OnnxObjectDetector` factory (`backend/app/inference/onnx_detector.py`, `DETECTOR_BACKEND=onnx` wired into `camera_manager.py`), 14-day customer rollout playbook (`docs/PILOT_PLAYBOOK.md`), and `backend/tests/test_phase6_hardening_load.py` (Prometheus metrics, ONNX decoding, and 6-camera concurrent worker load test).
- **Verified Results**: From `backend/`, `python -m pytest tests/ -v` passed **44/44** tests (`71.18s`); from `frontend/`, `npm run build` (`vite build`) passed (`✓ 3006 modules transformed`, `28.41s`).
- **Pre-Commercialization Operational Prerequisites**:
  1. Supply commercial ONNX weights (`ONNX_MODEL_PATH`) with `DETECTOR_BACKEND=onnx` OR procure an Ultralytics Enterprise license before commercial GA distribution.
  2. Supply validated custom weights (`PPE_WEIGHTS_PATH`, `FIRE_WEIGHTS_PATH`) for PPE helmet/vest and smoke/fire plugins currently marked `unavailable`.
  3. Set production secrets (`JWT_SECRET`, `CAMERA_ENCRYPTION_KEY`, `BILLING_WEBHOOK_SECRET`, commercial NVIDIA NIM API agreement, and live Stripe/Razorpay credentials when transitioning out of sandbox).

## Phase 7 (Enterprise Gap-Closure Verification Pass)
- Added deterministic agent/service orchestrator & tenant-scoped controlled tool calling (`backend/app/services/orchestrator.py`, `backend/app/routes/orchestrator.py`) covering 7 specialized domain services (`vision_intelligence`, `incident_investigation`, `safety_policy_evaluation`, `reporting`, `notifications`, `camera_health`, `operational_analytics`) and a 4-stage incident triage workflow with human-in-the-loop and emergency-dispatch guardrails.
- Added `platform_super_admin` API (`backend/app/routes/admin.py`) and UI (`frontend/src/pages/PlatformAdminPage.tsx` routed at `/dashboard/platform-admin` with conditional `Sidebar.tsx` link) for cross-tenant customer management, subscription overrides, gateway fleet monitoring, and model health telemetry.
- Configured Alembic database migrations (`backend/alembic.ini`, `backend/alembic/env.py`, baseline migration `backend/alembic/versions/a992f8df087e_baseline_enterprise_schema.py`) covering all 18 ORM tables.
- Added regression & migration tests (`backend/tests/test_phase7_orchestrator_admin_alembic.py`).
