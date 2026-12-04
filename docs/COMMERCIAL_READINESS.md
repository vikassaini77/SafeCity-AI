# SafeCity AI — Commercial Readiness & Unit Economics

## 1. Pricing Hypotheses & Unit Economics Assumptions

> [!NOTE]
> All pricing tiers below are **initial commercial hypotheses** to validate during 14-day customer pilots. Free developer APIs are excluded from production cost modeling.

### Proposed Plans
| Tier | Target Price | Included Cameras | Core Value |
| :--- | :--- | :--- | :--- |
| **Starter** | ₹2,999 / month (~$36) | Up to 4 cameras | Core safety CV, restricted zones, 7-day retention, email/webhook alerts |
| **Professional** | ₹9,999 / month (~$120) | Up to 16 cameras | PPE/forklift/advanced plugins, Nemotron intelligence, NL search, custom rules, PDF/CSV reports |
| **Enterprise** | Custom | Multi-site / 50+ cameras | Edge Gateways, custom retention, SSO/RBAC, Slack/Teams/WhatsApp, dedicated SLA |

### Estimated Monthly Operating Cost per Camera (Infrastructure + AI)

Assuming **hybrid edge-first deployment** (CV runs on customer edge GPU/mini-PC; cloud handles control plane, storage, and Nemotron analysis only on candidate incidents):
- **Incident Volume Assumption**: ~15 candidate events/camera/day × 30 days = **450 Nemotron VLM calls/camera/month** (after per-camera cooldown + deduplication).
- **Cloud Control Plane & DB (amortized over 50–100 cameras)**: ~₹120–₹200 ($1.50–$2.50) / camera / month (managed Postgres + Redis + small FastAPI instance).
- **Object Storage + Egress (redacted snapshots + 5s clips, 30-day TTL, ~150 MB/cam/mo)**: ~₹15–₹30 ($0.20–$0.35) / camera / month.
- **Commercial VLM Inference Cost (450 multimodal calls @ ~1,500–2,500 input tokens + ~400 output tokens)**: Estimated **₹180–₹450 ($2.20–$5.50) / camera / month** depending on commercial NVIDIA NIM / self-hosted NIM GPU or authorized provider pricing (actual contract rates must be verified with NVIDIA before GA).
- **Estimated Total Cloud COGS (Hybrid)**: **~₹315–₹680 / camera / month**.
  - On **Starter (4 cameras @ ₹2,999/mo)**: Core CV + optional capped VLM quota yields ~75%+ gross margin if VLM calls are gated/tiered or Starter excludes heavy VLM.
  - On **Professional (16 cameras @ ₹9,999/mo = ₹625/cam revenue)**: If every camera triggers 450 VLM calls/mo, gross margin tightens unless **cooldowns + CV pre-filtering keep VLM invocations under ~150–250 calls/camera/month** or tier pricing adjusts to ~₹12,999–₹15,999/mo. Tracking `estimated_cost_usd` per incident in `incident_intelligence` directly protects unit economics.
- **Cloud-Only Video Streaming (if customer has no Edge Gateway)**: Decoding 16 RTSP streams in cloud GPUs adds significant GPU rental + ingress bandwidth costs (~₹800–₹1,500/cam/mo); therefore **Edge Gateway hybrid mode is the recommended commercial architecture** for manufacturing & warehouses.

---

## 2. Payment Integration Strategy
- **India**: **Razorpay** Subscriptions + Payment Links (UPI, NetBanking, Cards, GST-compliant invoicing).
- **International**: **Stripe** Billing + Customer Portal.
- **Engineering Rules**: Sandbox keys only during development; HMAC webhook signature verification + idempotent `billing_events.webhook_event_id` ledger; automatic camera-quota enforcement and 7-day payment grace period before pausing VLM/streaming add-ons (never abruptly locking operators out of historical safety logs).

---

## 3. 14-Day Industrial Safety Pilot Playbook (2–4 Authorized Cameras)

1. **Days 1–2 (Onboarding & Calibration)**: Deploy Edge Gateway or connect 2–4 plant/warehouse cameras (loading bay, forklift aisle, PPE checkpoint). Configure privacy redaction, shift schedules, and polygon safety rules.
2. **Days 3–10 (Shadow + Human Triage)**: Operators review candidate alerts in the AI Incident Intelligence panel (`Confirm`, `False Positive`, `Escalate`). Measure false alarms/camera-hour, Nemotron summary accuracy, and end-to-end alert latency.
3. **Days 11–14 (ROI Review & Conversion)**: Export 14-day PDF executive safety report, review operator hours saved vs. manual monitoring, validate willingness to pay (`Starter` / `Professional`), and capture feedback dataset for offline evaluation.

---

## 4. Unresolved Dependencies Before Commercial GA
1. Commercial license replacement/purchase for `ultralytics` (AGPL-3.0) and verification of `deep-sort-realtime`.
2. Commercial NVIDIA NIM API / Enterprise agreement and verified per-token pricing.
3. Validated labeled industrial datasets/weights for PPE (helmet/vest), forklift proximity, and smoke/fire.
4. Legal review of DPDP Act 2023 / GDPR customer DPA and privacy notice templates.
5. Sandbox Razorpay & Stripe merchant accounts for Phase 5 billing integration.
