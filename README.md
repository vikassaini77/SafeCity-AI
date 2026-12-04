<div align="center">
  <img src="assets/images/logo_v2.png" width="200" alt="SafeCity AI Logo">
  <br />

# 🏙️ SafeCity AI

**Enterprise Video Intelligence and Industrial Safety Automation Platform**  
*Turn existing cameras into intelligent safety systems.*

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/release/python-3100/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.136+-009688.svg?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-18.3-61DAFB.svg?logo=react&logoColor=black)](https://reactjs.org/)
[![NVIDIA Nemotron](https://img.shields.io/badge/AI-NVIDIA%20Nemotron-76B900.svg?logo=nvidia&logoColor=white)](https://build.nvidia.com/)
[![OpenCV](https://img.shields.io/badge/OpenCV-4.12-5C3EE8.svg?logo=opencv&logoColor=white)](https://opencv.org/)
[![Security](https://img.shields.io/badge/Security-Zero--Trust%20%2B%20DLP-0ea5e9.svg)](SECURITY.md)

*SafeCity AI is a multi-tenant B2B video intelligence and industrial safety platform combining real-time computer vision (`YOLOv8` / `ONNX Runtime` + `DeepSORT`), no-code spatial safety rules, asynchronous `NVIDIA Nemotron` multimodal triage, tenant-isolated `Endee` RAG search, hybrid Edge AI Gateways, and zero-trust DLP & confidentiality enforcement.*

</div>

---

![SafeCity AI Dashboard](assets/images/dashboard_v2.png)

## 📑 Table of Contents

1. [Product Overview](#-product-overview)
2. [Enterprise Capabilities](#-enterprise-capabilities)
3. [System Architecture](#-system-architecture)
4. [Modular CV Detection Truth Table](#-modular-cv-detection-truth-table)
5. [Project Structure](#-project-structure)
6. [Technology Stack](#-technology-stack)
7. [Installation & Quick Start](#-installation--quick-start)
8. [Environment Configuration](#-environment-configuration)
9. [4-Camera Industrial Pilot Demo](#-4-camera-industrial-pilot-demo)
10. [API Highlights](#-api-highlights)
11. [Measured Benchmarks](#-measured-benchmarks)
12. [Zero-Trust Security, DLP & Privacy](#-zero-trust-security-dlp--privacy)
13. [Testing & Migrations](#-testing--migrations)
14. [Deployment Topologies](#-deployment-topologies)
15. [Documentation Index](#-documentation-index)
16. [Commercial Licensing Notes](#-commercial-licensing-notes)
17. [Author](#-author)

---

## 💡 Product Overview

Manufacturing facilities, warehouses, logistics hubs, and commercial properties rely on thousands of passive CCTV streams where safety anomalies go undetected until after an incident.

**SafeCity AI** turns existing RTSP/ONVIF/IP cameras or edge video streams into an auditable industrial safety automation platform:
* **Non-Blocking Edge & Cloud Vision:** Real-time detection (`YOLOv8` or AGPL-free `DETECTOR_BACKEND=onnx`) decoupled from VLM calls via a bounded async queue (`0.389 ms` enqueue latency).
* **Mandatory Human-in-the-Loop Governance:** AI outputs are framed strictly as qualitative assistance with explicit uncertainty notes (`is_calibrated_probability: false`, `human_review_required: true`) — never autonomous emergency dispatch.
* **Privacy-First AI Gateway:** Automatic face/head/plate redaction (`PrivacyRedactor`), fail-closed Data Loss Prevention (`DLP`), HTTPS egress allowlists, and customer-selectable AI modes (`local_only`, `privacy_redacted_cloud`, `enterprise_private_inference`).

---

## ✨ Enterprise Capabilities

| Capability | Description | Status |
| :--- | :--- | :--- |
| **Multi-Tenant SaaS & 7-Role RBAC** | `Platform → Organization → Site → Camera → Rule → Incident` hierarchy with TOTP MFA & centralized permission matrix. | 🟢 Active |
| **Multi-Camera Isolation** | Isolated `CameraWorker` threads supporting RTSP, ONVIF, IP, NVR, USB, Upload, and Authorized Demo (`demo://`) streams with Fernet-encrypted credentials & SSRF guards. | 🟢 Active |
| **No-Code Spatial Rule Builder** | Interactive polygon zones, line-crossing boundaries, camera homography calibration, shift schedules, versioning, and dry-run testing. | 🟢 Active |
| **NVIDIA Nemotron Multimodal & RAG** | Verified `nvidia/nemotron-3.5-super-vl-120b-a12b` integration via `AsyncOpenAI` with circuit breakers, structured observability, and Endee hybrid citations. | 🟢 Active |
| **Incident Lifecycle & Exports** | `Pending Review → Confirmed → Assigned → In Progress → Resolved → Archived`, comments, false-positive feedback dataset, PDF dossiers, & CSV export. | 🟢 Active |
| **Edge AI Gateway & Offline Spool** | Hardware auto-detection + local SQLite buffer with idempotent cloud sync (`POST /api/edge/sync`). | 🟢 Active |
| **Security Ops & Platform Admin** | Live `/api/system/ai-status`, `/api/security/overview`, emergency external AI kill switch, and cross-tenant `/api/admin/*` management. | 🟢 Active |

---

## 🏗️ System Architecture

```mermaid
graph TD
    subgraph Edge["Cameras & Edge Sites"]
        Cam1["RTSP / ONVIF / IP / Demo"]
        GW["Edge AI Gateway (Offline Spool + Sync)"]
    end

    subgraph CV["Non-Blocking Vision Pipeline"]
        Det["YOLO / ONNX Runtime + DeepSORT"]
        Plugins["Modular Plugins & Spatial Rules"]
        Queue["Bounded Async Incident Queue (<1ms enqueue)"]
    end

    subgraph Security["Zero-Trust AI & Data Protection"]
        Redactor["PrivacyRedactor (Face/Head/Plate Blur + EXIF Strip)"]
        DLP["DLP Engine + HTTPS Egress Allowlist"]
        NIM["NVIDIA NIM (Nemotron 3.5 Super VL)"]
    end

    subgraph Data["Tenant-Isolated Persistence & UI"]
        DB["PostgreSQL / SQLite (Alembic Migrations)"]
        Vec["Endee Hybrid Vector Store"]
        WS["Authenticated Tenant WebSockets"]
        UI["React 18 Enterprise Dashboard"]
    end

    Cam1 --> Det --> Plugins --> Queue
    GW -->|HMAC / Scoped API Key| DB
    Queue --> Redactor --> DLP --> NIM
    NIM --> DB
    DB --> Vec
    DB --> WS --> UI
```

---

## 🎯 Modular CV Detection Truth Table

All 24 detection plugins are transparently categorized in `GET /api/detection/plugins` (`backend/app/inference/plugins/`):

| Status Label | Capabilities Included | Model / Requirement Notes |
| :--- | :--- | :--- |
| **`active`** | `restricted_zone`, `blocked_exit`, `unauthorized_zone`, `line_crossing`, `unattended_object`, `crowd_density`, `occupancy_monitoring`, `violence_detection`, `weapon_detection` (`knife`/`scissors` COCO proxy), plus 7 operational counters (`vehicle_counting`, `people_counting`, `queue_length`, `parking_occupancy`, `loading_bay_activity`, `zone_utilization`, `traffic_flow`) | Powered by COCO detections (`YOLODetector.infer_full()` / `OnnxObjectDetector`) + `DeepSORT` + deterministic geometry/persistence rules. |
| **`experimental`** | `worker_fall`, `forklift_proximity`, `unsafe_vehicle`, `accident_detection` | Heuristic geometry/velocity + COCO vehicle/person proxies; domain-specific precision weights recommended before SLA commitments. |
| **`unavailable`** | `ppe_helmet`, `ppe_vest`, `ppe_compliance`, `smoke_fire` | Disabled by default — standard COCO `yolov8n.pt` lacks helmet/vest/fire classes (`docs/KNOWN_LIMITATIONS.md`). |

---

## 📁 Project Structure

```text
SafeCity-AI/
├── backend/
│   ├── alembic/                    # Schema migrations (baseline + observability + security)
│   ├── app/
│   │   ├── config/                 # Settings & AI data protection policies
│   │   ├── edge_gateway/           # Hardware probe, offline spool, edge sync agent
│   │   ├── inference/              # YOLO / ONNX detectors, DeepSORT, EventEngine & 24 plugins
│   │   ├── routes/                 # Auth/MFA, Orgs, Cameras, Rules, Incidents, Ask, Edge, Admin, Security Ops
│   │   ├── services/               # ProviderRouter, NvidiaProvider, DLP, Egress, Orchestrator, Endee RAG
│   │   └── utils/                  # Auth, RBAC permissions matrix, Alembic-backed SQLAlchemy DB, exporters
│   ├── benchmarks/                 # Multi-camera & pipeline benchmarking suite
│   ├── tests/                      # 58 automated tests (Phases 1-9 security, tenant isolation, observability)
│   ├── alembic.ini
│   └── requirements.txt
├── frontend/
│   ├── src/pages/                  # Dashboard, LiveFeeds, Cameras, Rules, Alerts, Search, Admin, SecurityOps, System
│   └── vite.config.ts              # Production bundle with sourcemap: false
├── docs/                           # 25+ Architecture, Security, Performance, Licensing & Pilot Audit docs
├── monitoring/                     # Grafana dashboard JSON template & Prometheus /metrics integration
├── .dockerignore
├── .env.example
├── docker-compose.yml
└── SECURITY.md
```

---

## 🛠️ Technology Stack

| Layer | Technology |
| :--- | :--- |
| **Frontend** | React 18, TypeScript, Tailwind CSS, Zustand, Recharts, Vite (no production source maps) |
| **Backend** | Python 3.10+ / 3.13, FastAPI, Uvicorn, SQLAlchemy, Alembic |
| **Computer Vision** | OpenCV, ONNX Runtime (`MIT`) / Ultralytics YOLOv8 (`AGPL-3.0` default), DeepSORT |
| **Multimodal & RAG** | NVIDIA Nemotron (`nvidia/nemotron-3.5-super-vl-120b-a12b`), `all-MiniLM-L6-v2` (offline deterministic fallback supported), Endee SQL-backed Vector DB |
| **Security & Hardening** | bcrypt, HS256 JWT + SHA-256 Refresh Rotation, RFC 6238 TOTP MFA, Fernet Encryption, DLP Engine, HTTPS Egress Allowlist |
| **Observability** | Structured JSON AI Telemetry (`safecity.ai_observability`), Prometheus `/metrics`, Grafana Dashboard |

---

## 🚀 Installation & Quick Start

### 1. Clone & Configure Environment
```bash
git clone https://github.com/vikassaini77/SafeCity-AI.git
cd SafeCity-AI
cp .env.example .env
```

### 2. Backend Setup
```bash
cd backend
python -m venv venv
# Windows: venv\Scripts\activate | Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

### 3. Frontend Setup
```bash
cd ../frontend
npm install
npm run dev
```

*(Note: If port `8000` is free, run Uvicorn on `8000` and configure `VITE_API_URL` / `VITE_WS_URL` accordingly.)*

---

## ⚙️ Environment Configuration

Key flags in [`.env.example`](.env.example):

```env
APP_ENV=development
DETECTOR_BACKEND=onnx                  # Set 'onnx' + ONNX_MODEL_PATH for AGPL-free commercial deployment
AI_PRIMARY_PROVIDER=nvidia
NVIDIA_API_KEY=your_nvidia_api_key_here
NVIDIA_BASE_URL=https://integrate.api.nvidia.com/v1
NVIDIA_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b

# Strict Confidentiality & Fallback Governance
AI_PROCESSING_MODE=privacy_redacted_cloud   # local_only | privacy_redacted_cloud | enterprise_private_inference
AI_EXTERNAL_KILL_SWITCH=false
ALLOW_PROVIDER_FALLBACK=false
FALLBACK_AUTHORIZED=false
PRIVACY_REDACTION_ENABLED=true
EXTERNAL_VLM_AUTHORIZED=true
EMBEDDING_ALLOW_DOWNLOAD=false
```

---

## 🏭 4-Camera Industrial Pilot Demo

SafeCity AI includes an **Authorized Demonstration Mode** (`demo://`) that requires zero customer CCTV hardware:

```http
POST /api/cameras/pilot-demo
Authorization: Bearer <access_token>
Content-Type: application/json

{ "site_name": "Warehouse Alpha (Pilot)", "auto_start": true }
```

This idempotently provisions 4 synthetic camera feeds (`Forklift Bay`, `Loading Dock`, `Emergency Exit A`, `Perimeter Gate`) and 4 starter industrial rules. Follow [`docs/CUSTOMER_PILOT_GUIDE.md`](docs/CUSTOMER_PILOT_GUIDE.md) for walkthrough steps.

---

## 🔌 API Highlights

| Endpoint | Method | Role Scope | Purpose |
| :--- | :--- | :--- | :--- |
| `/api/auth/*` & `/api/auth/mfa/*` | `POST` | Public / Auth | Registration, email verify, login with TOTP MFA, refresh rotation, logout |
| `/api/cameras` & `/api/cameras/pilot-demo` | `GET`/`POST` | Member / Admin+ | Multi-camera onboarding, health telemetry, encrypted credentials, 4-cam pilot bootstrap |
| `/api/rules` & `/api/rules/{id}/test` | `GET`/`POST` | Safety Mgr+ | Spatial polygon/line rules, schedules, dry-run validation |
| `/api/incidents` & `/api/incidents/{id}/export/pdf` | `GET`/`PATCH` | Operator+ | Full incident lifecycle workflow, CSV & PDF dossier export |
| `/ask`, `/ask/vision`, `/api/search/hybrid` | `POST` | Analyst+ | Tenant-isolated RAG with Endee + SQL filters & `[INC-*]`/`[EVT-*]` citations |
| `/api/orchestrator/*` | `GET`/`POST` | Analyst+ | Deterministic workflow orchestration & schema-validated tenant tool calling |
| `/api/system/ai-status` | `GET` | Org/Platform Admin | Live NVIDIA provider status, latency, token/success metrics, and circuit breaker state |
| `/api/security/*` | `GET`/`POST` | Org/Platform Admin | DLP violations, blocked egress/cross-tenant feed, AI mode & emergency kill switch |
| `/api/admin/*` | `GET`/`PATCH` | Platform Super Admin | Cross-tenant customer subscriptions, edge gateway fleet, and model availability |

---

## 📊 Measured Benchmarks

Directly measured on host **`NVIDIA GeForce GTX 1650` (4096 MiB VRAM)** using `YOLOv8n` + `DeepSORT` + 24 plugins (`640x480` synthetic frames, `docs/PERFORMANCE_BENCHMARKS.md`):

| Streams | Nemotron VLM | Measured FPS / Cam | Aggregate FPS | P50 Latency | P95 Latency | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1 Camera** | Disabled | `29.10` | `29.10` | `19.89 ms` | `28.06 ms` | Single-stream max `49.3 FPS` |
| **2 Cameras** | Disabled | `23.82` | `47.64` | `34.95 ms` | `47.34 ms` | `0` dropped frames |
| **4 Cameras** | Disabled | **`10.47`** | `41.86` | `69.96 ms` | `82.94 ms` | Meets 10 FPS industrial pilot target |
| **4 Cameras** | **Live Enabled** | **`6.18`** | `24.73` | `105.58 ms` | `237.60 ms` | Async enqueue `0.389 ms`; NIM VLM `~2.93–3.10 s` |
| **8 Cameras** | Disabled | `3.18` | `25.45` | `147.54 ms` | `331.32 ms` | Thread/ReID contention slows FPS |
| **16 Cameras** | Disabled | `0.00` *(stalled)* | `0.00` | — | — | Per-camera DeepSORT MobileNetV2 embedder contention |

*NVIDIA Live Text Check:* `1150.42–1605.15 ms` (`88–93` tokens, `HTTP 200`); *NVIDIA Live Multimodal Check:* `2102.99–3100.28 ms` (`553–886` tokens, `HTTP 200`).

---

## 🛡️ Zero-Trust Security, DLP & Privacy

- **Automated DLP & Egress Control:** Blocks synthetic/live API keys (`nvapi-`, `sk-`, `AIza`, `gsk_`), private keys, JWTs, passwords, and unapproved domains (`egress.py`, `dlp.py`) across AI prompts and webhook notifications.
- **No Sensitive Browser Leaks:** Vite builds set `sourcemap: false` (`0` `.map` files in `dist/`); FastAPI disables Swagger `/docs` in `APP_ENV=production` and sets `CSP`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store`.
- **Signed Evidence Media:** Static `/events` serving removed; evidence assets require short-lived HMAC-signed `/api/media/*` tokens scoped to tenant ownership.

---

## 🧪 Testing & Migrations

```bash
# Run full 58-test backend security, tenant-isolation, observability, and functional suite
cd backend && python -m pytest tests/ -v

# Verify Alembic database migrations
cd backend && python -m alembic upgrade head

# Verify TypeScript compilation and zero-sourcemap production frontend bundle
cd frontend && npm run typecheck && npm run build
```

---

## ☁️ Deployment Topologies

- **Cloud / Staging:** `docker-compose up --build -d` (FastAPI backend, React/Nginx frontend, PostgreSQL; optional `--profile celery` for Redis + Celery workers).
- **Hybrid Edge (Recommended for Industrial Plants):** Run `python -m app.edge_gateway.agent` onsite near RTSP cameras so heavy video inference stays on customer hardware while syncing redacted metadata to the SaaS control plane.
- **Air-Gapped / Strict Privacy:** Set `AI_PROCESSING_MODE=local_only` to disable all external AI calls cleanly while preserving local CV detection.

---

## 📚 Documentation Index

- **Production Readiness & Benchmarks:** [PRODUCTION_READINESS_AUDIT.md](docs/PRODUCTION_READINESS_AUDIT.md), [PERFORMANCE_BENCHMARKS.md](docs/PERFORMANCE_BENCHMARKS.md), [UNIT_ECONOMICS.md](docs/UNIT_ECONOMICS.md), [KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md)
- **NVIDIA Integration:** [NVIDIA_INTEGRATION_AUDIT.md](docs/NVIDIA_INTEGRATION_AUDIT.md)
- **Security & Zero-Trust:** [SECURITY.md](SECURITY.md), [SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md), [THREAT_MODEL.md](docs/THREAT_MODEL.md), [ZERO_TRUST_ARCHITECTURE.md](docs/ZERO_TRUST_ARCHITECTURE.md), [DATA_CLASSIFICATION.md](docs/DATA_CLASSIFICATION.md), [DATA_LOSS_PREVENTION.md](docs/DATA_LOSS_PREVENTION.md), [SECURITY_RELEASE_CHECKLIST.md](docs/SECURITY_RELEASE_CHECKLIST.md)
- **Operations & Onboarding:** [CUSTOMER_PILOT_GUIDE.md](docs/CUSTOMER_PILOT_GUIDE.md), [DEPLOYMENT_GUIDE.md](docs/DEPLOYMENT_GUIDE.md), [SECURE_DEPLOYMENT.md](docs/SECURE_DEPLOYMENT.md), [INCIDENT_RESPONSE_PLAN.md](docs/INCIDENT_RESPONSE_PLAN.md)

---

## 📝 Commercial Licensing Notes

- SafeCity AI application source code in this repository is governed by its repository terms alongside third-party open-source dependencies (`FastAPI`, `React`, `ONNX Runtime`, `Apache-2.0` `sentence-transformers`).
- **Important Commercial Notice:** Default `DETECTOR_BACKEND=yolo` uses `ultralytics==8.3.240` (**AGPL-3.0**). Commercial SaaS deployments must switch `DETECTOR_BACKEND=onnx` with permissively licensed `.onnx` weights (or hold an Ultralytics commercial license) and migrate off `integrate.api.nvidia.com` free trial tier to dedicated/paid NVIDIA NIM endpoints. See [`docs/COMMERCIAL_LICENSES.md`](docs/COMMERCIAL_LICENSES.md).

---

## 👨‍💻 Author

**Vikas Saini**
* Software Engineer & AI Architect
* 🌐 GitHub: [@vikassaini77](https://github.com/vikassaini77)
* 💼 LinkedIn: [Vikas Saini](https://linkedin.com/in/vikassaini77)
* 📧 Email: vikassaini77@gmail.com
