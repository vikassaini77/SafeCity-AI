# SafeCity AI — 14-Day Industrial Pilot Playbook

## 1. Pilot Success Criteria (Manufacturing & Warehouse)
- **Target Cameras**: 4–12 CCTV streams per pilot facility (loading bays, forklift aisles, restricted electrical/robotics zones, emergency exits).
- **Operational SLA Targets**:
  - Camera worker isolation: 1 disconnected stream does not drop FPS on healthy cameras.
  - Cloud sync resilience: Edge Gateway buffers redacted snapshots locally during WAN outage and syncs idempotently with zero duplicate incidents upon reconnect.
  - Operator triage turnaround: Confirm / escalate / false-positive review on every critical safety alert within configured escalation window.
  - Honest model reporting: Experimental heuristics (`worker_fall`, `forklift_proximity`) and unavailable custom-weight plugins (`ppe_helmet`, `ppe_vest`, `smoke_fire`) clearly disclosed unless validated site weights are mounted.

## 2. Deployment & Onboarding Checklist
1. **Tenant & RBAC Setup**: Register customer organization, verify owner email, create facility Sites with local timezone, and invite `safety_manager`, `security_operator`, and `viewer` accounts.
2. **Network & SSRF Security**: Whitelist facility NVR/RTSP subnets on the on-prem Edge Gateway; ensure camera credentials are encrypted via `CAMERA_ENCRYPTION_KEY`.
3. **Homography & Rule Configuration**:
   - Capture reference snapshot per camera in **Safety Rules** (`/dashboard/rules`).
   - Calibrate 4-point perspective homography where meter-distance alerts apply.
   - Configure polygon zones, tripwires, working/after-hours schedules, cooldowns, and escalation recipients; verify each rule with **Dry-Run Test**.
4. **Privacy & Retention Policy**:
   - Confirm `PRIVACY_REDACTION_ENABLED=true`, `PRIVACY_BLUR_FACES=true`, `PRIVACY_BLUR_PLATES=true`, and customer retention TTL (`RAW_RETENTION_HOURS`, `INCIDENT_RETENTION_DAYS`).
   - Place mandatory workplace CCTV safety notices and sign customer Data Processing Agreement (DPA).

## 3. Commercial License Sign-Off Gate (Before Paid General Availability)
Before distributing commercial on-prem binaries or multi-tenant SaaS subscriptions:
- Resolve `ultralytics==8.3.240` (AGPL-3.0) either by procuring an **Ultralytics Enterprise License** OR setting `DETECTOR_BACKEND=onnx` with `ONNX_MODEL_PATH` pointing to Apache-2.0/MIT-licensed commercial ONNX weights.
- Confirm commercial NVIDIA NIM / NVIDIA AI Enterprise API licensing (replace developer sandbox key).
- Verify `JWT_SECRET`, `BILLING_WEBHOOK_SECRET`, and live Stripe/Razorpay webhook secrets are set in production environment variables.
