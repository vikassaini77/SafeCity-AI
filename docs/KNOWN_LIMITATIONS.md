# SafeCity AI — Known Limitations & Industrial CV Capabilities Truth Table

**Audit Date:** 2026-12-04  
This document records every technical, model, hardware, and external environment limitation identified during verification so engineering, sales, and pilot customers operate with complete transparency.

---

## 1. Industrial Safety Detection Capabilities Validation

Base edge detection uses `YOLOv8n` (`yolov8n.pt` pretrained on Microsoft COCO 80 classes) + `DeepSort` (`deep-sort-realtime==1.3.2`) + deterministic geometry/kinematic rules.

| Capability | Plugin ID | Model Architecture & Weights | Current Status | Accuracy / Evaluation Notes | Known Limitations |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Helmet Detection** | `ppe_helmet` | Custom weights required (`none` bundled) | **`unavailable`** | N/A (not trained) | COCO `yolov8n.pt` has no hard-hat/helmet class. Disabled by default until commercial PPE model weights are loaded. |
| **Safety Vest Detection** | `ppe_vest` | Custom weights required (`none` bundled) | **`unavailable`** | N/A (not trained) | COCO lacks high-vis vest classes; will not emit false "working" PPE detections. |
| **PPE Compliance** | `ppe_compliance` | Composite (`ppe_helmet` + `ppe_vest`) | **`unavailable`** | N/A | Blocked until helmet and vest classifiers are integrated. |
| **Smoke & Fire Detection** | `smoke_fire` | Custom weights required (`none` bundled) | **`unavailable`** | N/A | Previous color-saturation comment removed; requires thermal or smoke/fire-trained CV weights. |
| **Worker Fall Detection** | `worker_fall` | Person bbox aspect ratio + pose-height heuristic over COCO `person` | **`experimental`** | Synthetic unit test passed; no public fall benchmark precision/recall claim | Horizontal aspect ratio can confuse crouching workers or occluded camera angles without dedicated fall-pose classifier. |
| **Forklift Proximity** | `forklift_proximity` | Homography/scalar distance between `person` & vehicle/forklift labels | **`experimental`** | Synthetic homography test passed | COCO lacks a `forklift` class (`car`/`truck` proxies exist; true forklift detection requires custom forklift-class weights). Requires manual 4-point camera homography calibration for meter precision. |
| **Accident Detection** | `accident_detection` | Pairwise box overlap + sharp speed deceleration (`DeepSort` + COCO vehicles/persons) | **`experimental`** | Heuristic unit tests pass; no crash dataset mAP benchmark | Sudden camera shake or overlapping vehicles may cause false triggers; requires human review + VLM triage. |
| **Potential Physical Altercations** | `violence_detection` / `EventEngine` | `DeepSort` proximity (`<120px`) + erratic velocity (`>8px/frame`) for `>=5` frames | **`active`** (kinetic heuristic) | Regression test passed on synthetic tracks | Measures rapid proximity interactions, not true action-recognition pose semantics; hugging/running in crowds can trigger candidate review events. |
| **Restricted-Zone Intrusion** | `restricted_zone` | Polygon point-in-polygon + temporal persistence over `YOLOv8n`/`ONNX` `person` | **`active`** | Verified in rule engine & unit tests | Accuracy tracks underlying `person` detector recall under lighting/occlusion. |
| **Blocked Emergency Exit** | `blocked_exit` | Stationary object/vehicle/person occupancy inside exit polygon over `min_duration` | **`active`** | Verified on synthetic dwell frames | Requires stationary object bounding box detection (`backpack`, `suitcase`, `car`, `truck`, `person`). |

---

## 2. Scalability, Infrastructure & Licensing Limitations

1. **Per-Node Camera Ceiling (GTX 1650 4 GB VRAM):** Verified up to **4 cameras at ~10.47 FPS/cam** (`6.18 FPS/cam` with active VLM bursts). **8 cameras drops to 3.18 FPS/cam**, and **16 simultaneous camera workers stalled (`0.0 FPS`)** because each worker instantiates an independent `DeepSort` MobileNetV2 embedder.
2. **PostgreSQL, Redis & Docker Not Live-Tested Locally:** `docker`, `psql`, and `redis-server` were absent on this Windows workstation; PostgreSQL connection pooling and Alembic upgrades (`a992f8df087e`, `38bca73d0431`) were tested on SQLite only and must be smoke-tested on staging PostgreSQL/Redis before GA.
3. **Hosted NVIDIA Endpoint Limits:** `integrate.api.nvidia.com` is NVIDIA's free prototyping tier (~40 RPM limit, trial logging terms). Paid multi-tenant SLA requires private/dedicated NVIDIA NIM hosting.
4. **Ultralytics AGPL-3.0 Default:** Running with `DETECTOR_BACKEND=yolo` executes AGPL-3.0 code; commercial distribution requires switching `DETECTOR_BACKEND=onnx` with non-AGPL weights (`ONNX_MODEL_PATH`).
5. **No End-to-End Browser UI Test Suite / Live Payment Keys:** Frontend uses `tsc --noEmit` + `vite build` verification rather than Playwright E2E tests; billing webhooks are validated in HMAC sandbox mode only.
