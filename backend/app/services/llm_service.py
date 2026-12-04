"""Unified multimodal LLM/VLM service backed by the async ProviderRouter."""

from __future__ import annotations

import asyncio
import base64
import mimetypes
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, Optional

import cv2
import numpy as np

from app.config.settings import get_settings
from app.services.privacy_service import PrivacyRedactor
from app.services.providers.router import get_provider_router


def _run_coro_sync(coro):
    """Run an async coroutine safely from synchronous contexts."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


async def async_analyze_image_url(
    image_url: str,
    prompt: str = "Analyze this security camera image for potential safety incidents, hazards, or suspicious activity.",
    system_prompt: str = "You are the SafeCity AI Vision Analyst, an intelligent urban safety assistant.",
    enable_thinking: bool = False,
    preferred_provider: Optional[str] = None,
    organization_id: str = "org-default",
) -> Dict[str, Any]:
    router = get_provider_router()
    result = await router.generate(
        prompt=prompt,
        system_prompt=system_prompt,
        image_urls=[image_url],
        preferred_provider=preferred_provider,
        enable_thinking=enable_thinking,
        organization_id=organization_id,
        operation="vision_analyze",
    )
    return {
        "analysis": result.content,
        "reasoning": result.reasoning,
        "provider": result.provider,
        "model": result.model,
        "returned_model": result.returned_model,
        "request_id": result.request_id,
        "latency_ms": result.latency_ms,
        "fallback_used": result.fallback_used,
    }


async def async_analyze_image_bytes(
    image_bytes: bytes,
    prompt: str = "Analyze this security camera image for potential safety incidents, hazards, or suspicious activity.",
    mime_type: str = "image/jpeg",
    system_prompt: str = "You are the SafeCity AI Vision Analyst, an intelligent urban safety assistant.",
    enable_thinking: bool = False,
    preferred_provider: Optional[str] = None,
    redact_privacy: bool = True,
    organization_id: str = "org-default",
) -> Dict[str, Any]:
    settings = get_settings()
    data_uri: Optional[str] = None
    redaction_applied = False

    if redact_privacy and settings.privacy_redaction_enabled:
        arr = np.frombuffer(image_bytes, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frame is not None:
            redactor = PrivacyRedactor(settings)
            red = redactor.redact_frame(frame)
            data_uri = red.data_uri
            redaction_applied = red.redaction_applied

    if data_uri is None:
        encoded = base64.b64encode(image_bytes).decode("ascii")
        data_uri = f"data:{mime_type};base64,{encoded}"

    res = await async_analyze_image_url(
        image_url=data_uri,
        prompt=prompt,
        system_prompt=system_prompt,
        enable_thinking=enable_thinking,
        preferred_provider=preferred_provider,
        organization_id=organization_id,
    )
    res["redaction_applied"] = redaction_applied
    return res


async def async_analyze_image_path(
    image_path: str,
    prompt: str = "Analyze this security snapshot for potential safety incidents, weapons, violence, or distress.",
    enable_thinking: bool = False,
    preferred_provider: Optional[str] = None,
    redact_privacy: bool = True,
    organization_id: str = "org-default",
) -> Dict[str, Any]:
    path = Path(image_path)
    if not path.is_file():
        raise FileNotFoundError(f"Image file not found: {image_path}")
    mime_type, _ = mimetypes.guess_type(str(path))
    return await async_analyze_image_bytes(
        image_bytes=path.read_bytes(),
        prompt=prompt,
        mime_type=mime_type or "image/jpeg",
        enable_thinking=enable_thinking,
        preferred_provider=preferred_provider,
        redact_privacy=redact_privacy,
        organization_id=organization_id,
    )


async def async_generate_llm_response(
    prompt: str,
    system_prompt: str = "You are a safety AI system.",
    image_url: Optional[str] = None,
    enable_thinking: bool = False,
    preferred_provider: Optional[str] = None,
) -> str:
    router = get_provider_router()
    try:
        result = await router.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            image_urls=[image_url] if image_url else None,
            preferred_provider=preferred_provider,
            enable_thinking=enable_thinking,
        )
        return result.content or "No response content returned by model."
    except Exception as exc:
        return f"LLM Error: {str(exc)}"


def analyze_image_url(
    image_url: str,
    prompt: str = "Analyze this security camera image for potential safety incidents, hazards, or suspicious activity.",
    system_prompt: str = "You are the SafeCity AI Vision Analyst, an intelligent urban safety assistant.",
    enable_thinking: bool = False,
) -> Dict[str, Any]:
    return _run_coro_sync(
        async_analyze_image_url(
            image_url=image_url,
            prompt=prompt,
            system_prompt=system_prompt,
            enable_thinking=enable_thinking,
        )
    )


def analyze_image_bytes(
    image_bytes: bytes,
    prompt: str = "Analyze this security camera image for potential safety incidents, hazards, or suspicious activity.",
    mime_type: str = "image/jpeg",
    system_prompt: str = "You are the SafeCity AI Vision Analyst, an intelligent urban safety assistant.",
    enable_thinking: bool = False,
) -> Dict[str, Any]:
    return _run_coro_sync(
        async_analyze_image_bytes(
            image_bytes=image_bytes,
            prompt=prompt,
            mime_type=mime_type,
            system_prompt=system_prompt,
            enable_thinking=enable_thinking,
        )
    )


def analyze_image_path(
    image_path: str,
    prompt: str = "Analyze this security snapshot for potential safety incidents, weapons, violence, or distress.",
    enable_thinking: bool = False,
) -> Dict[str, Any]:
    return _run_coro_sync(
        async_analyze_image_path(
            image_path=image_path,
            prompt=prompt,
            enable_thinking=enable_thinking,
        )
    )


def generate_llm_response(
    prompt: str,
    system_prompt: str = "You are a safety AI system.",
    image_url: Optional[str] = None,
    enable_thinking: bool = False,
) -> str:
    return _run_coro_sync(
        async_generate_llm_response(
            prompt=prompt,
            system_prompt=system_prompt,
            image_url=image_url,
            enable_thinking=enable_thinking,
        )
    )
