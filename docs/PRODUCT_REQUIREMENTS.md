# SafeCity AI — Product Requirements Document (PRD)

**Product Name:** SafeCity AI  
**Positioning:** Enterprise Video Intelligence and Industrial Safety Automation Platform  
**Tagline:** *Turn existing cameras into intelligent safety systems.*

---

## 1. Target Market & Prioritized Verticals

### Primary Launch Verticals (Phase 1–2 Focus)
1. **Manufacturing Plants**: PPE compliance (hardhats, high-visibility vests), forklift-pedestrian proximity, restricted machinery zones, blocked emergency exits, worker falls.
2. **Warehouses & Logistics Hubs**: Loading bay activity, forklift speed/aisle near-misses, unauthorized dock access, unattended pallets/obstacles, exit obstruction.

### Secondary Expansion Verticals (Phase 3–5)
- Construction sites (temporary edge gateways, perimeter & PPE)
- Commercial buildings, malls, parking operators (occupancy, queue length, vehicle counting, unattended bags)
- Residential communities & security service providers (multi-site SOC console, shift reporting)

### Deployment Topologies
- **Cloud SaaS**: Managed control plane + customer-deployed Edge Gateways or secure RTSP ingress.
- **Hybrid (Recommended for Industrial)**: Local Edge Gateway runs CV inference + privacy redaction on-site; redacted clips/metadata sync to SafeCity Cloud for Nemotron intelligence, search, and multi-site dashboards.
- **On-Premises**: Docker Compose stack + local/private NIM or authorized provider endpoints inside customer VPC/air-gapped plant.

---

## 2. User Personas & RBAC Roles

| Role | Primary Responsibilities | Scope |
| :--- | :--- | :--- |
| **Platform Super Admin** | Tenant provisioning, subscription overrides, gateway fleet & model registry health, feature flags | Cross-tenant platform |
| **Organization Owner** | Billing, subscription upgrades, org deletion/retention policy, admin delegation | Single organization |
| **Organization Admin** | Sites, team invitations, API keys, integrations, SSO/MFA policies | Single organization |
| **Safety Manager** | Safety rule builder, incident escalation/resolution, compliance reports, audit reviews | Assigned sites / org |
| **Security Operator** | Live camera monitoring, incident triage (`Confirm`, `Assign`, `False Positive`, `Escalate`) | Assigned sites |
| **Analyst** | Natural language video search, operational analytics, trend exports | Read + analytics |
| **Read-only Viewer** | View authorized dashboards & approved reports | Read-only |

---

## 3. Core Functional Requirements

### FR-1: Modular Computer Vision Detection Engine
Plugin architecture supporting independent enable/disable, per-camera confidence thresholds, temporal persistence (`min_duration_frames` / `min_duration_sec`), cooldowns, deduplication, severity classification, model version tagging, and latency/FPS telemetry:
- **Industrial Safety**: Helmet (`PPE_NO_HELMET`), safety vest (`PPE_NO_VEST`), worker fall (`WORKER_FALL`), forklift-pedestrian proximity (`FORKLIFT_PROXIMITY`), restricted zone intrusion (`ZONE_INTRUSION`), unsafe vehicle speed/movement, potential smoke/fire (`SMOKE_FIRE`), blocked emergency exit (`BLOCKED_EXIT`).
- **Security & Facility**: Line crossing, unattended object, crowd density, occupancy threshold, physical altercation (`VIOLENCE`), vehicle/workplace accident.
- **Operational Intelligence**: Vehicle counting, non-biometric people counting, queue length, parking occupancy, loading bay utilization, zone dwell/utilization, traffic flow.
- *Accuracy Honesty Policy*: Modules lacking validated trained weights (e.g., custom PPE/forklift/fire weights not yet bundled) MUST expose the full plugin interface and be explicitly labeled `experimental` or `unavailable` until validated weights are loaded.

### FR-2: Multi-Camera Management
- Support RTSP, ONVIF discovery/profiles, IP cameras, NVR channel URLs, USB webcams, uploaded videos, and labeled demonstration streams.
- Registration, SSRF-safe connection testing, isolated per-camera worker supervision with auto-reconnection, FPS & latency tracking, uptime, site/group assignment, resolution/sampling config, AES-encrypted credentials, offline alerts, and maintenance mode.

### FR-3: Non-Blocking NVIDIA Nemotron Intelligence Layer
- Async inference (`AsyncOpenAI`, `nvidia/nemotron-3.5-super-vl-120b-a12b`) triggered **only** on representative, privacy-redacted incident frames (never every video frame).
- Structured JSON validated by Pydantic (`summary`, `visible_observations`, `uncertainty_notes`, `potential_hazards`, `recommended_actions`, `severity_assessment`, `human_review_required`).
- Bounded retries, exponential backoff, circuit breaker, token & cost tracking, response cache, configurable models/providers (`nvidia`, `gemini`, `openai`) with strictly authorized fallback, and full graceful degradation when Nemotron is unreachable.

### FR-4: No-Code Safety Rule Builder
- Visual SVG/Canvas polygon zone & tripwire line drawing over camera snapshots.
- Configurable object classes, minimum duration, confidence threshold, active shift schedules, severity, recipients, escalation policies, rule versioning, test simulation, and audit logs.
- Perspective/calibration metadata (ground-plane pixel-to-meter scale or calibration points) for distance-based rules such as forklift proximity.

### FR-5: Incident Lifecycle & Human-in-the-Loop Triage
- Mandatory workflow: `Detected -> Pending Review -> Confirmed -> Assigned -> In Progress -> Resolved -> Archived` (plus `False Positive` dismissal).
- Evidence viewer (redacted snapshot + video clip), operator comments, assignment, timeline audit log, PDF/CSV export, and curated operator-verified feedback export for offline evaluation (never auto-retraining on unverified feedback).

### FR-6: Natural Language Video Search & Reporting
- Tenant-isolated hybrid search (Endee vector similarity + SQL metadata filtering by time range, shift, site, camera, event type, severity).
- Grounded answers citing stored `[INC-*]` / `[EVT-*]` IDs and clip timestamps; untrusted-context prompt-injection isolation.
- Daily, weekly, monthly, site-comparison, and investigation reports in PDF & CSV.

### FR-7: Edge AI Gateway, Onboarding & Billing
- Lightweight containerized/Python Edge Gateway with local inference, privacy redaction, SQLite offline buffering, and idempotent HTTPS sync.
- 11-step self-service onboarding wizard with synthetic/authorized demo mode.
- Configurable subscription tiers (Starter ₹2,999/mo, Professional ₹9,999/mo, Enterprise Custom), camera metering, and sandboxed Razorpay/Stripe webhooks.

---

## 4. Explicit Non-Goals & Safety Guardrails
- **No biometric face recognition**, employee identity tracking, emotion-based worker scoring, or demographic profiling.
- **No autonomous emergency dispatch** (911/112/fire brigade) or irreversible external actions without human authorization.
- **No calibrated probability claims** on VLM outputs; SafeCity AI is a **safety decision-support platform**.
