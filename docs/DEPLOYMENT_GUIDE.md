# SafeCity AI — Deployment, Database & Operations Guide

SafeCity AI supports **Cloud**, **Hybrid (On-Prem Edge AI Gateway + Cloud Control Plane)**, and **On-Premises** topologies.

---

## 1. Environment & Commercial Licensing Configuration

Create `.env` from `.env.example` and configure required production values:

```env
APP_ENV=production
JWT_SECRET=<random-64-char-secret>
CAMERA_ENCRYPTION_KEY=<dedicated-fernet-or-32byte-secret>

# Database (PostgreSQL recommended for production)
DATABASE_URL=postgresql://safecity:<strong-password>@postgres:5432/safecity
DB_POOL_SIZE=10
DB_MAX_OVERFLOW=20
DB_POOL_RECYCLE=1800

# Object Detection Backend
# Use 'onnx' + permissive commercial ONNX weights to avoid Ultralytics AGPL-3.0 in commercial builds:
DETECTOR_BACKEND=onnx
ONNX_MODEL_PATH=/models/rtdetr_industrial.onnx

# AI Intelligence (NVIDIA NIM)
AI_PRIMARY_PROVIDER=nvidia
NVIDIA_API_KEY=<production-nim-or-enterprise-key>
NVIDIA_BASE_URL=https://integrate.api.nvidia.com/v1   # Replace with private/dedicated NIM URL for commercial SLA
NVIDIA_MODEL=nvidia/nemotron-3.5-super-vl-120b-a12b

# Strict Privacy & Fallback Governance
PRIVACY_REDACTION_ENABLED=true
PRIVACY_BLUR_FACES=true
PRIVACY_BLUR_PLATES=true
EXTERNAL_VLM_AUTHORIZED=true
ALLOW_PROVIDER_FALLBACK=false
FALLBACK_AUTHORIZED=false
EMBEDDING_ALLOW_DOWNLOAD=false
```

---

## 2. Database Setup & Alembic Migrations

> **Verification Status Notice:** Alembic schema migrations were validated on SQLite (`a992f8df087e` + `38bca73d0431`). Live PostgreSQL execution was **NOT TESTED** on this audit host because `psql` and `docker` are not installed locally. Run the steps below against a PostgreSQL staging instance before customer go-live.

```bash
cd backend
export DATABASE_URL="postgresql://safecity:<password>@localhost:5432/safecity"
python -m alembic upgrade head
```

### Connection Pooling (`backend/app/utils/database.py`)
- SQLite uses `check_same_thread=False`.
- PostgreSQL automatically configures `QueuePool` with `pool_pre_ping=True`, `pool_size=DB_POOL_SIZE` (default `10`), `max_overflow=DB_MAX_OVERFLOW` (default `20`), and `pool_recycle=1800`.

### Backup, Restoration & Retention Procedures
- **PostgreSQL Backup:** `pg_dump -Fc "$DATABASE_URL" > safecity_$(date +%F).dump`
- **PostgreSQL Restore:** `pg_restore --clean --if-exists -d "$DATABASE_URL" safecity_backup.dump`
- **Media / Evidence Retention:** FastAPI startup calls `purge_expired_artifacts(events_dir, raw_retention_hours, incident_retention_days)` and `purge_expired_intelligence_records()` automatically; schedule daily cron/Celery purge for long-running servers.

---

## 3. Running Cloud vs. Hybrid Edge Architecture

### Cloud Control Plane (`docker-compose.yml`)
1. `docker compose up -d postgres backend frontend`
2. Optional Redis + Celery worker profile for out-of-process VLM queues:  
   `docker compose --profile celery up -d`

### Hybrid On-Prem Edge AI Gateway
Deploy the Edge agent on industrial site hardware (e.g. Jetson / plant workstation on same LAN as RTSP cameras):
```bash
python -m app.edge_gateway.agent \
  --cloud-url https://api.your-safecity-domain.com \
  --api-key <tenant-scoped-api-key> \
  --gateway-id gw-plant-a1 \
  --site "Plant Alpha"
```
If the plant's WAN/internet disconnects, the Edge Gateway persists redacted incident payloads into its local SQLite spool (`EdgeOfflineSpool`) and performs idempotent batch replay via `POST /api/edge/sync` (`idempotency_key`) upon reconnect.

---

## 4. Observability & Health Checks
- Health: `GET /` and `GET /api/system/health`
- AI Runtime Status (Admin-only): `GET /api/system/ai-status`
- Prometheus Metrics: `GET /metrics` (`http_requests_total`, `http_request_duration_seconds`, Grafana template in [grafana_dashboard.json](file:///c:/Users/hp/Desktop/SafeCity-AI/monitoring/grafana_dashboard.json))
