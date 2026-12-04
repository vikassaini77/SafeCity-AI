# SafeCity AI — Measured Multi-Camera Performance Benchmarks

**Benchmark Date:** 2026-12-04  
**Hardware Environment (Measured):**
- **GPU:** `NVIDIA GeForce GTX 1650` (`4096 MiB` VRAM, CUDA enabled)
- **ONNX Runtime Providers Detected:** `['AzureExecutionProvider', 'CPUExecutionProvider']` (no `onnxruntime-gpu` / TensorRT EP installed on host)
- **Detector Tested:** `YOLOv8n` (`yolov8n.pt`, FP32 PyTorch/CUDA via shared `det_lock`) + per-camera `DeepSort` (`Tracker`) + `EventEngine` + `DetectionPluginRegistry` (24 plugins) + OpenCV JPEG encode (`640x480` synthetic frames).

> Every metric below was directly measured during live execution (`bench_cams.py`) on 2026-12-04. Camera counts that failed or stalled are reported transparently without interpolation.

---

## 1. Single-Stream Detector Baseline (`640x480`, 30 Frames)

| Metric | Measured Value |
| :--- | :--- |
| Mean Inference Latency | `20.27 ms` |
| P50 Inference Latency | `18.88 ms` |
| Max Theoretical Single-Stream FPS | `49.3 FPS` |
| P95 Inference Latency | `27.51 ms` |
| GPU Memory Used (`nvidia-smi`) | `608 / 4096 MiB` (`12.11 MiB` PyTorch tensor alloc) |

---

## 2. Multi-Camera Scaling Matrix (3-Second Sustained Runs per Tier)

| Cameras | Nemotron VLM | FPS / Cam | Aggregate FPS | Host CPU | GPU Util | GPU VRAM | Process RAM | P50 Latency | P95 Latency | P99 Latency | Queue Enq / Proc / Depth | Dropped |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | Disabled | `29.10` | `29.10` | `89.0%` | `46%` | `637 MB` | `544.0 MB` | `19.89 ms` | `28.06 ms` | `53.30 ms` | `0 / 0 / 0` | `0` |
| **2** | Disabled | `23.82` | `47.64` | `84.4%` | `52%` | `667 MB` | `584.4 MB` | `34.95 ms` | `47.34 ms` | `77.40 ms` | `0 / 0 / 0` | `0` |
| **4** | Disabled | `10.47` | `41.86` | `69.2%` | `51%` | `719 MB` | `621.3 MB` | `69.96 ms` | `82.94 ms` | `215.49 ms` | `0 / 0 / 0` | `0` |
| **8** | Disabled | `3.18` | `25.45` | `86.7%` | `44%` | `813 MB` | `622.1 MB` | `147.54 ms` | `331.32 ms` | `400.67 ms` | `0 / 0 / 0` | `0` |
| **16** | Disabled | `0.00` (stalled) | `0.00` | `79.6%` | `23%` | `794 MB` | `631.1 MB` | `0.00 ms` | `0.00 ms` | `0.00 ms` | `0 / 0 / 0` | `0` |
| **4** | **Enabled (Live)** | `6.18` | `24.73` | `82.6%` | `38%` | `1133 MB` | `580.4 MB` | `105.58 ms` | `237.60 ms` | `271.09 ms` | `4 / 1 / 1` (4.5s drain) | `0` |

### Key Scaling Takeaways
1. **Verified Commercial Pilot Envelope on GTX 1650 (4 GB VRAM):** **Up to 4 cameras at ~10.47 FPS/cam** (`6.18 FPS/cam` under concurrent VLM trigger bursts).
2. **8-Camera & 16-Camera Bottleneck:** Each `CameraWorker` initializes an independent `DeepSort(max_age=30, n_init=3)` instance which allocates a separate PyTorch MobileNetV2 ReID embedder. At `16` simultaneous threads, worker startup and thread/GIL contention prevented frames from completing within the 3-second test window (`0.00 FPS`).
3. **Async Nemotron Overhead:** `enqueue_from_sync` measured **`0.389 ms`**. Actual live NVIDIA NIM VLM latency averaged **`2927.41 ms`** (multi-frame benchmark run) and **`3100.28 ms`** (single incident queue verification run). Because `IncidentQueueManager` bounds concurrency (`AI_MAX_CONCURRENCY=2`) and rate (`AI_RATE_LIMIT_RPM=20`), API bursts cannot crash or indefinitely block camera capture.

---

## 3. Infrastructure & API Rate Measurements

- **Live NVIDIA Text Inference Latency:** `1150.42 ms` (`ProviderRouter` streaming, `88` tokens) to `1605.15 ms` (direct non-streaming, `93` tokens).
- **Live NVIDIA Multimodal Vision Latency:** `2102.99 ms` (`553` tokens) to `3100.28 ms` (`886` tokens end-to-end with `PrivacyRedactor`).
- **API Requests/Minute Configuration:** Default `AI_RATE_LIMIT_RPM=20` with per-camera cooldown (`10s`) and event deduplication (`15s`), fitting well below NVIDIA trial tier's ~40 RPM practical ceiling for 4 pilot cameras, **but insufficient for 16+ busy cameras without dedicated NIM hosting**.
