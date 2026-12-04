# SafeCity AI — Commercial Licensing & Legal Compliance Audit

**Audit Date:** 2026-12-04  
**Scope:** Package metadata verified via `importlib.metadata`, repository files (`backend/requirements.txt`, `frontend/package.json`), model weights, vector store, and NVIDIA API terms.

---

## 1. Core AI & Computer Vision Dependency Licenses

| Component / Package | Observed Version | License | Commercial SaaS Impact & Mitigation |
| :--- | :--- | :--- | :--- |
| **`ultralytics`** (`YOLODetector`) | `8.3.240` | **AGPL-3.0** | **HIGH RISK (P0):** Strong network copyleft requires open-sourcing SafeCity backend if distributed/offered over network unless a commercial Ultralytics Enterprise License is purchased OR **mitigated by setting `DETECTOR_BACKEND=onnx`**. |
| **`onnxruntime`** (`OnnxObjectDetector`) | `1.27.0` | **MIT License** | Commercial-safe inference engine implemented in `backend/app/inference/onnx_detector.py`; requires pairing with permissively licensed `.onnx` model weights (`ONNX_MODEL_PATH`). |
| **NVIDIA Nemotron Model** (`nvidia/nemotron-3.5-super-vl-120b-a12b`) | NIM hosted | **NVIDIA OpenMDW v1.1** | Weights allow commercial use & product integration when deployed responsibly under OpenMDW v1.1 terms. |
| **NVIDIA Hosted Trial API** (`integrate.api.nvidia.com/v1`) | Build / Trial API | **NVIDIA API Trial Terms** | **HIGH RISK (P0):** Free trial/prototyping service only; inputs/outputs may be logged by NVIDIA; no SLA and rate-limit increases unavailable. Must migrate to self-hosted NVIDIA NIM containers or commercial API contract before paid production. |
| **`deep-sort-realtime`** | `1.3.2` | `UNKNOWN` (PyPI metadata; upstream GitHub is Apache-2.0) | **MEDIUM RISK (P1):** Missing `License` classifier in installed Python wheel metadata; legal review should verify upstream notice or replace with MIT/Apache ByteTrack implementation. |
| **`sentence-transformers`** (`all-MiniLM-L6-v2`) | `5.6.0` | **Apache-2.0** | Commercial-safe; model card & weights on HuggingFace are Apache-2.0; offline SHA-256 deterministic fallback has zero external weights. |
| **`EndeeClient`** (`backend/app/services/endee_client.py`) | In-repo | **First-Party SafeCity Code** | Implemented directly on SQLAlchemy (`endee_vectors` table) + NumPy/math cosine similarity; no external licensed vector DB binary required in current footprint. |
| **YOLO Weight Files (`yolov8n.pt`)** | v8 nano | **Ultralytics AGPL-3.0 / Enterprise** | Downloaded at runtime if `DETECTOR_BACKEND=yolo` is used; must be replaced by Apache-2.0 object detector ONNX weights (e.g. RT-DETR-Apache2 / YOLOX-MIT) in commercial builds. |

---

## 2. Backend & Frontend Third-Party Stack Summary (Observed Metadata)

- **Permissive Backend Packages:**
  - `torch==2.6.0+cu124` (`BSD-3-Clause`), `fastapi==0.136.3` (`MIT`), `sqlalchemy==2.0.43` (`MIT`), `alembic==1.18.4` (`MIT`), `openai==2.17.0` (`Apache-2.0`), `google-genai==2.7.0` (`Apache-2.0`), `cryptography==48.0.0` (`Apache-2.0 OR BSD-3-Clause`), `bcrypt==5.0.0` (`Apache-2.0`), `pyjwt==2.13.0` (`MIT`), `reportlab==4.5.1` (`BSD`).
- **Frontend Stack (`frontend/package.json`):** `react` `^18.3.1`, `vite` `^5.4.2`, `zustand` `^4.5.1`, `recharts` `^2.12.2`, `lucide-react` `^0.344.0`, `tailwindcss` `^3.4.1`, `zod` `^3.22.4` (standard MIT ecosystems); note `trtc-js-sdk` `^4.15.22` (Tencent RTC) is subject to Tencent Cloud RTC SDK terms if activated.

---

## 3. Dataset & Unresolved Commercial Requirements

1. **Industrial Safety Weights Missing:** Standard COCO `yolov8n.pt` does **not** include `helmet`, `safety_vest`, `forklift`, or `smoke/fire` classes. Acquiring/training custom datasets (Roboflow/custom customer imagery under commercial agreements — avoid `CC-BY-NC` academic safety datasets!) is required before enabling `ppe_helmet`, `ppe_vest`, `ppe_compliance`, or `smoke_fire`.
2. **Written Sign-Off Checklist Before General Commercial Release:**
   - Replace `DETECTOR_BACKEND=yolo` with `DETECTOR_BACKEND=onnx` + Apache-2.0/MIT ONNX weights (or obtain signed Ultralytics Commercial License).
   - Transition from `integrate.api.nvidia.com` free tier to paid commercial NIM hosting / NVIDIA AI Enterprise deployment.
   - Verify license file attribution for `deep-sort-realtime` (`1.3.2`) and `trtc-js-sdk` if shipped to customers.
