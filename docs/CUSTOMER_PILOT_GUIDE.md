# SafeCity AI — 4-Camera Industrial Safety Pilot Guide

This guide walks an industrial pilot administrator through onboarding, launching an **authorized 4-camera demonstration (or real facility cameras)**, verifying safety detections, running NVIDIA Nemotron analysis, and generating compliance reports — without requiring external customer CCTV footage to evaluate the platform.

---

## Step 1: Register Organization & Verify Account
1. Start backend (`uvicorn app.main:app --host 127.0.0.1 --port 8001`) and frontend (`npm run dev`).
2. Open `/register`, create your organization (e.g., `"Acme Logistics Plant 1"`), verify the email token (`dev_verification_token` returned in dev mode), and sign in at `/login`.
3. Every new tenant automatically starts on the **Starter Pilot** tier (`camera_quota: 4`, `retention_days: 7`).

## Step 2: Launch the 4-Camera Authorized Pilot Mode (No Customer Footage Required)
Option A — **One-Click API Bootstrap**:
```http
POST /api/cameras/pilot-demo
Authorization: Bearer <access_token>
Content-Type: application/json

{
  "site_name": "Warehouse Alpha (Pilot)",
  "auto_start": true
}
```
This idempotently creates:
1. `Pilot Cam 1 - Forklift Bay` (`demo://forklift-bay-1`) + `Forklift Pedestrian Boundary` rule (`critical`)
2. `Pilot Cam 2 - Loading Dock` (`demo://loading-dock-2`) + `Restricted Marshaling Zone` rule (`high`)
3. `Pilot Cam 3 - Emergency Exit A` (`demo://emergency-exit-a`) + `Emergency Exit Obstruction` rule (`critical`)
4. `Pilot Cam 4 - Perimeter Gate` (`demo://perimeter-gate-4`) + `Perimeter Line Crossing` rule (`high`)

Option B — **Manual Onboarding via Dashboard**:
- Open `/dashboard/onboarding` or `/dashboard/cameras` -> Add RTSP/ONVIF camera -> click **Test Connection** -> click **Start Stream**.

## Step 3: Monitor Live Streams & Camera Health
- Open `/dashboard/live-feeds` and `/dashboard/cameras` to inspect MJPEG previews (`GET /api/cameras/{id}/feed`), live FPS, latency, uptime %, and maintenance toggles.
- Open `/dashboard/system` (`org_admin` / `org_owner` / `platform_super_admin`) to confirm **AI Provider & Model Runtime Status** shows `NVIDIA` (`nvidia/nemotron-3.5-super-vl-120b-a12b`), connection health, average latency, and fallback state (`Disabled`).

## Step 4: Configure No-Code Rules & Test Coverage
- Navigate to `/dashboard/rules` to inspect or draw polygon zones (`restricted_zone`, `blocked_exit`) and line boundaries (`line_crossing`), configure overnight shift schedules, and execute **Test Rule (Dry-Run)** before activating.

## Step 5: Incident Detection, Nemotron Analysis & Human Review
- As candidate events trigger, `IncidentQueueManager` routes privacy-redacted keyframes asynchronously (`<1 ms` enqueue) to NVIDIA Nemotron (`StructuredIncidentAnalysis`).
- Open `/dashboard/alerts` to:
  1. Inspect redacted snapshot/video evidence (authenticated signed media URLs).
  2. Read Nemotron's structured summary, visible observations, hazards, and explicit uncertainty notes.
  3. Move incidents through `Pending Review -> Confirmed -> Assigned -> In Progress -> Resolved -> Archived` or mark `false_positive`.

## Step 6: Natural-Language Search, Notifications & Audit Reports
- Open `/dashboard/search` to query historical events across facilities using hybrid SQL + Endee vector search.
- Open `/dashboard/alerts` or `/dashboard/reports` to export PDF incident dossiers (`GET /api/incidents/{id}/export/pdf`) and CSV logs (`GET /api/incidents/export/csv`), or dispatch test Slack/Webhook/Email alerts.
