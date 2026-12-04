# SafeCity AI — Unit Economics & Commercial Viability Analysis

**Audit Date:** 2026-12-04  
**Important Methodology Note:** Token consumption and per-call VLM pricing below are derived from **directly measured API responses** (`886` tokens / `$0.000287` per multimodal analysis using SafeCity's `base.py` cost model). Cloud compute, GPU rental, PostgreSQL/Redis managed hosting, object storage, and support expenses are **engineering estimates** because production cloud deployment was not executed on this host.

---

## 1. Directly Measured AI Inference Unit Costs

| Operation | Measured Token Count | Estimated Cost / Call (Code Cost Table) | Notes |
| :--- | :--- | :--- | :--- |
| Live Multimodal Incident Analysis (`IncidentQueueManager`) | `886` tokens (`~553–886`) | `$0.000287` | Measured live via `NvidiaProvider` (`nv-3.5-super`) + `PrivacyRedactor`. |
| Live Text / TensorRT Query | `88–93` tokens | `~$0.00003` | Measured live via `integrate.api.nvidia.com`. |
| RAG `/ask` Synthesis (`Endee` + DB citations) | `~450–900` tokens (est.) | `~$0.0002` | Amortized further by tenant-isolated 120s TTL response cache. |

*Note:* If an enterprise deploys self-hosted NVIDIA NIM containers instead of per-token billing, inference cost becomes fixed GPU rental (`~$700–$1,800/mo` per L4/A10G/H100 node depending on SLA) rather than variable token cost.

---

## 2. Estimated Monthly Operating Cost by Fleet Size

Assumptions (for incident-triggered inference): ~20 triggered multimodal events + ~10 RAG queries per camera per day (~900 AI calls / camera / month); ~500 MB redacted JPEG + short MP4 evidence storage per camera per 30 days.

| Cost Line Item (Monthly USD) | **4 Cameras** (Pilot / Edge Hybrid) | **16 Cameras** | **32 Cameras** | **100 Cameras** | Basis |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Compute & GPU Infrastructure | `$0–$65` *(Edge customer box or 1 small T4/L4 slice)* | `$180` *(2x T4 / 1x L4 shared CV workers)* | `$340` *(2x L4 instances)* | `$980` *(Dedicated GPU inference cluster)* | **Estimate** (grounded in GTX 1650 ceiling: ~4 cams/small GPU) |
| NVIDIA NIM Inference | `~$1.10` *(token eq.; free trial during PoC)* | `~$4.40` *(token eq.)* or `$450` *(dedicated NIM GPU share)* | `~$8.80` *(token eq.)* or `$700` *(NIM node)* | `~$27.50` *(token eq.)* or `$1,400` *(HA NIM)* | **Measured token rate** vs **Estimate** for dedicated NIM |
| Managed PostgreSQL + Redis | `$0` *(shared multi-tenant)* / `$15` | `$45` *(shared pool alloc)* | `$75` *(managed DB + Redis)* | `$190` *(HA PostgreSQL + read replica + Redis)* | **Estimate** |
| Object Storage (S3/Blob) & Bandwidth | `$3` *(~2 GB + RTSP/JPEG egress)* | `$12` *(~8 GB)* | `$24` *(~16 GB)* | `$75` *(~50 GB + egress)* | **Estimate** |
| Notifications (Email/Slack/Webhook + light SMS) | `$2` | `$6` | `$12` | `$35` | **Estimate** |
| Monitoring & Observability (Prometheus/Grafana) | `$5` *(shared alloc)* | `$15` | `$25` | `$65` | **Estimate** |
| Customer Support & Onboarding Alloc | `$25` | `$60` | `$95` | `$220` | **Estimate** |
| **Estimated Total COGS / Month** | **`~$36–$111`** | **`~$322`** *(token API)* / **`~$768`** *(dedicated NIM)* | **`~$571`** *(token API)* / **`~$1,262`** *(dedicated NIM)* | **`~$1,565`** *(token API)* / **`~$2,938`** *(dedicated NIM)* | Mixed Measured AI + Estimated Cloud |

---

## 3. Pricing Sustainability Evaluation (`PLAN_CATALOG` in `billing.py`)

| Tier (`billing.py`) | Monthly Price | Camera Quota | Verdict & Unit Economics Analysis |
| :--- | :--- | :--- | :--- |
| **Starter Pilot (`starter`)** | `$0 / mo` | `4` cameras | **Sustainable strictly as a time-boxed 14–30 day pilot** (or customer-hosted Edge AI Gateway where SafeCity's cloud COGS stays `<$10/mo`). Unbounded free tiers should enforce `7`-day retention and strict AI monthly call caps. |
| **Industrial Growth (`growth`)** | **`$299 / mo`** | Up to `24` cameras | **Profitable ONLY in Hybrid Edge deployment** (customer runs on-prem Edge AI Gateway at `$0` SafeCity GPU cost; SafeCity COGS ~$120/mo -> ~60% gross margin). **Negative margin if SafeCity hosts cloud GPUs for 24 continuous streams** (`24` cloud GPU streams cost `~$260–$380/mo` alone). **Recommendation:** Clarify `$299/mo` as *"up to 24 cameras via Customer Edge Gateway"*, or price Cloud-Stream GPU add-on at `+$25/camera/month`. |
| **Enterprise (`enterprise`)** | **`$999 / mo`** | Up to `250` cameras | **Unsustainable at 250 cloud-streamed cameras** (`250` cameras requires ~`$2,500+` in GPU compute alone). `$999/mo` is economically viable ONLY as a base platform fee for **Hybrid Edge (BYO Edge GPU)** plus per-camera / per-site overage (e.g. `$12–$20/edge-camera/mo` or `$39–$55/cloud-camera/mo`). |

### Commercial Pricing Recommendation
Separate **Platform Base Subscription** from **Stream Compute Delivery Mode**:
- **Hybrid Edge (Recommended for Industrial Plants):** Base SaaS (`$299/mo` Growth / `$999/mo` Enterprise) + `$15/camera/mo` beyond included quota (`>75%` gross margin).
- **Full Cloud RTSP Streaming:** Add `+$30/camera/month` GPU compute surcharge.
