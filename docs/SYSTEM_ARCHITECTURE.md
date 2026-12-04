# SafeCity AI — System Architecture

## 1. Architectural Strategy: Modular Monolith + Isolated Inference Workers

To deliver enterprise reliability without premature distributed complexity (no Kafka/Kubernetes initially), SafeCity AI adopts a **modular monolith** control plane (FastAPI + PostgreSQL + Redis/Celery + Endee) paired with **process-isolated camera inference workers** and an optional **Edge AI Gateway**.

```mermaid
flowchart TB
    subgraph CustomerSite["Customer Site / Edge Gateway"]
        CAM["RTSP / ONVIF / IP / USB Cameras"]
        DEC["Stream Manager\n(Isolated Per-Camera Workers + Sampling)"]
        CV["Detection Plugin Engine\n(PPE, Fall, Forklift, Zone, Violence)"]
        RED["Privacy Redactor\n(Face + Plate Blur + Metadata Strip)"]
        BUF["Offline SQLite Buffer\n(Store & Forward)"]
        CAM --> DEC --> CV --> RED --> BUF
    end

    subgraph ControlPlane["SafeCity Cloud / On-Prem Control Plane (FastAPI)"]
        API["Tenant-Isolated REST + Auth/RBAC\n(Rate Limit, SSRF Guard, Audit Log)"]
        WSS["Tenant-Scoped WebSocket Hub"]
        DB[("PostgreSQL (SQLAlchemy + Alembic)\nOrg -> Site -> Camera -> Rule -> Incident")]
        OBJ[("Object Storage (Local / S3)\nEncrypted Clips & Redacted Frames")]
        Q["Redis / Celery Worker Pool\n(Bounded Queues, Cooldowns, Retries)"]
        ENDEE[("Endee Vector DB\nTenant-Scoped Embeddings")]
        NEM["NVIDIA Nemotron Router\n(Circuit Breaker, Token/Cost Ledger)"]
    end

    BUF -->|"TLS + Gateway Token\nIdempotent Sync"| API
    API --> DB
    API --> OBJ
    API --> Q
    Q --> NEM
    NEM --> DB
    Q --> WSS
    API --> ENDEE
```

---

## 2. Proposed Multi-Tenant Database Schema

All tenant-owned tables enforce `organization_id` (UUID/Integer FK) and composite indexes `(organization_id, created_at)` / `(organization_id, status)`.

| Table | Key Columns | Purpose |
| :--- | :--- | :--- |
| `organizations` | `id`, `name`, `slug`, `industry`, `plan_tier`, `camera_quota`, `retention_days`, `privacy_config_json`, `status`, `created_at` | Root tenant entity |
| `sites` | `id`, `organization_id`, `name`, `timezone`, `address`, `shift_config_json`, `created_at` | Physical facility/warehouse |
| `users` | `id`, `email`, `hashed_password`, `name`, `is_verified`, `mfa_enabled`, `mfa_secret_enc`, `is_platform_admin`, `created_at` | Global identity |
| `org_memberships` | `id`, `organization_id`, `user_id`, `role`, `site_scope_json`, `invited_by`, `created_at` | Tenant-scoped RBAC role |
| `sessions` | `id`, `user_id`, `refresh_token_hash`, `revoked`, `expires_at`, `ip_address`, `user_agent` | Token rotation & revocation |
| `api_keys` | `id`, `organization_id`, `name`, `key_prefix`, `key_hash`, `scopes_json`, `last_used_at`, `revoked_at` | Programmatic & gateway auth |
| `edge_gateways` | `id`, `organization_id`, `site_id`, `name`, `hardware_profile_json`, `version`, `status`, `last_heartbeat_at` | Customer edge node registry |
| `cameras` | `id`, `organization_id`, `site_id`, `gateway_id`, `name`, `source_type`, `stream_url_enc`, `credentials_enc`, `zone`, `calibration_json`, `inference_config_json`, `status`, `fps`, `latency_ms`, `uptime_pct`, `last_seen_at` | Multi-camera inventory |
| `safety_rules` | `id`, `organization_id`, `site_id`, `camera_id`, `name`, `rule_type`, `geometry_json`, `classes_json`, `min_duration_sec`, `confidence_threshold`, `schedule_json`, `severity`, `escalation_json`, `version`, `enabled` | No-code rule definitions |
| `incidents` | `id`, `organization_id`, `site_id`, `camera_id`, `rule_id`, `event_type`, `severity`, `lifecycle_status`, `model_name`, `model_version`, `raw_snapshot_key`, `redacted_snapshot_key`, `video_clip_key`, `track_ids_json`, `assigned_to`, `resolution_notes`, `dedup_key`, `detected_at`, `resolved_at`, `retention_expires_at` | Core incident lifecycle |
| `incident_intelligence` | `id`, `organization_id`, `incident_id`, `status`, `provider`, `model`, `fallback_used`, `latency_ms`, `prompt_tokens`, `completion_tokens`, `estimated_cost_usd`, `analysis_json`, `error_message`, `created_at` | Nemotron structured output & cost |
| `incident_comments` | `id`, `organization_id`, `incident_id`, `user_id`, `comment`, `action_type`, `created_at` | Triage timeline & notes |
| `notifications` | `id`, `organization_id`, `incident_id`, `channel`, `recipient`, `status`, `attempts`, `error_message`, `sent_at` | Delivery & escalation tracking |
| `audit_logs` | `id`, `organization_id`, `actor_user_id`, `action`, `resource_type`, `resource_id`, `metadata_json`, `ip_address`, `created_at` | Immutable compliance trail |
| `subscriptions` | `id`, `organization_id`, `provider`, `external_sub_id`, `plan_code`, `status`, `camera_limit`, `trial_ends_at`, `current_period_end` | Monetization & entitlements |
| `billing_events` | `id`, `organization_id`, `provider`, `webhook_event_id`, `event_type`, `payload_json`, `processed_at` | Idempotent Razorpay/Stripe ledger |

---

## 3. API Design Overview (All Tenant-Scoped & Authenticated)

| Group | Endpoints | Notes |
| :--- | :--- | :--- |
| **Auth & Org** | `POST /api/v1/auth/{register,login,refresh,logout,verify-email,forgot-password,reset-password}`, `POST /api/v1/orgs`, `POST /api/v1/orgs/invitations` | JWT access (15m) + rotating refresh (7d), RBAC guards |
| **Sites & Cameras** | `CRUD /api/v1/sites`, `CRUD /api/v1/cameras`, `POST /api/v1/cameras/{id}/test`, `GET /api/v1/cameras/{id}/health`, `GET /api/v1/cameras/{id}/snapshot` | SSRF-guarded URLs, encrypted creds, per-camera telemetry |
| **Rules & Plugins** | `GET /api/v1/detection/plugins`, `CRUD /api/v1/rules`, `POST /api/v1/rules/{id}/test` | Polygon/line validation, versioned rule history |
| **Incidents & Media** | `GET /api/v1/incidents`, `GET /api/v1/incidents/{id}`, `PATCH /api/v1/incidents/{id}/lifecycle`, `POST /api/v1/incidents/{id}/comments`, `GET /api/v1/media/{token}` | Signed short-lived media URLs replacing public `/events` |
| **Intelligence & Search** | `POST /api/v1/ask`, `POST /api/v1/search/hybrid`, `GET /api/v1/intelligence/providers`, `POST /api/v1/intelligence/incidents/{id}/analyze` | Tenant-isolated Endee + SQL filters, citations, cost tracking |
| **Edge Gateway** | `POST /api/v1/gateways/register`, `POST /api/v1/gateways/heartbeat`, `POST /api/v1/gateways/sync-events`, `GET /api/v1/gateways/{id}/config` | Gateway key auth + idempotent `dedup_key` ingestion |
| **Analytics, Reports & Billing** | `GET /api/v1/analytics/summary`, `POST /api/v1/reports/generate`, `GET /api/v1/reports/{id}/download`, `POST /api/v1/billing/webhooks/{razorpay,stripe}` | Real DB aggregations, PDF/CSV exports, signed webhooks |

---

## 4. Detection Plugin & Real-Time Isolation Pattern

- Every camera stream runs in an isolated `CameraStreamWorker` (bounded frame queue `maxsize=4`, dropping stale frames rather than accumulating latency).
- `DetectionRegistry` runs only enabled plugins for that camera (`inference_config_json`) at its configured `target_fps` (e.g., 5–10 FPS).
- `RuleEvaluator` checks polygon containment, line-crossing vector intersection, calibrated ground-plane distance, and temporal persistence (`min_duration_sec`) before emitting a candidate incident.
- Candidate incidents persist immediately to PostgreSQL and broadcast to tenant-scoped WebSocket channels; privacy-redacted keyframes then enter the bounded async Nemotron queue.
