"""Hardware & AI runtime auto-detection (CPU, CUDA, ONNX Runtime, TensorRT)."""

from __future__ import annotations

import importlib.util
import os
import platform
from typing import Any, Dict, List


def detect_hardware_profile() -> Dict[str, Any]:
    """Detect available compute hardware and select optimal inference runtime without failing on missing libs."""
    cpu_count = os.cpu_count() or 1
    cpu_pct = 0.0
    ram_total_gb = 0.0
    ram_pct = 0.0

    try:
        import psutil  # type: ignore

        cpu_pct = float(psutil.cpu_percent(interval=None))
        vm = psutil.virtual_memory()
        ram_total_gb = round(vm.total / (1024 ** 3), 2)
        ram_pct = float(vm.percent)
    except Exception:
        pass

    cuda_available = False
    gpu_name: str | None = None
    gpu_vram_gb = 0.0
    try:
        import torch  # type: ignore

        cuda_available = bool(torch.cuda.is_available())
        if cuda_available:
            props = torch.cuda.get_device_properties(0)
            gpu_name = str(props.name)
            gpu_vram_gb = round(props.total_memory / (1024 ** 3), 2)
    except Exception:
        pass

    onnx_providers: List[str] = []
    try:
        import onnxruntime as ort  # type: ignore

        onnx_providers = list(ort.get_available_providers())
    except Exception:
        pass

    tensorrt_available = bool(
        importlib.util.find_spec("tensorrt") is not None
        or "TensorrtExecutionProvider" in onnx_providers
    )

    if tensorrt_available and cuda_available:
        recommended_runtime = "tensorrt_fp16"
    elif "CUDAExecutionProvider" in onnx_providers and cuda_available:
        recommended_runtime = "onnx_cuda"
    elif cuda_available:
        recommended_runtime = "pytorch_cuda"
    elif "CPUExecutionProvider" in onnx_providers:
        recommended_runtime = "onnx_cpu"
    else:
        recommended_runtime = "pytorch_cpu"

    return {
        "os": platform.system(),
        "arch": platform.machine(),
        "python_version": platform.python_version(),
        "cpu_cores": cpu_count,
        "cpu_pct": cpu_pct,
        "ram_total_gb": ram_total_gb,
        "ram_pct": ram_pct,
        "cuda_available": cuda_available,
        "gpu_name": gpu_name,
        "gpu_vram_gb": gpu_vram_gb,
        "onnx_providers": onnx_providers,
        "tensorrt_available": tensorrt_available,
        "recommended_runtime": recommended_runtime,
    }
