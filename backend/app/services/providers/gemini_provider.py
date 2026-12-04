"""Async Google Gemini multimodal provider."""

from __future__ import annotations

import asyncio
import base64
import time
from typing import Any, List, Optional, Sequence

from app.config.settings import Settings
from app.models.intelligence import ProviderCallResult
from app.services.providers.base import (
    BaseMultimodalProvider,
    ProviderConfigurationError,
    run_with_retry_and_timeout,
)


def _decode_data_uri(url: str) -> Optional[tuple[str, bytes]]:
    if not url.startswith("data:") or ";base64," not in url:
        return None
    header, b64_data = url.split(";base64,", 1)
    mime_type = header.replace("data:", "", 1) or "image/jpeg"
    return mime_type, base64.b64decode(b64_data)


class GeminiProvider(BaseMultimodalProvider):
    """Google Gemini provider via google-genai SDK."""

    name = "gemini"

    def __init__(self, settings: Settings, client: Optional[Any] = None) -> None:
        self.settings = settings
        self._client = client

    def is_configured(self) -> bool:
        return bool(self.settings.gemini_api_key or self._client is not None)

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self.settings.gemini_api_key:
            raise ProviderConfigurationError("GEMINI_API_KEY is not configured.")
        from google import genai

        self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        image_urls: Optional[Sequence[str]] = None,
        temperature: float = 0.2,
        max_tokens: int = 2048,
        enable_thinking: bool = False,
        response_json: bool = False,
    ) -> ProviderCallResult:
        client = self._get_client()
        from google.genai import types

        parts: List[Any] = []
        full_prompt = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        parts.append(full_prompt)

        for url in image_urls or []:
            decoded = _decode_data_uri(url)
            if decoded:
                mime_type, raw_bytes = decoded
                parts.append(types.Part.from_bytes(data=raw_bytes, mime_type=mime_type))
            else:
                parts.append(f"[Image URL reference: {url}]")

        config_kwargs = {"temperature": temperature, "max_output_tokens": max_tokens}
        if response_json:
            config_kwargs["response_mime_type"] = "application/json"
        gen_config = types.GenerateContentConfig(**config_kwargs)

        start = time.perf_counter()
        attempts_counter = {"count": 0}

        async def _invoke() -> str:
            attempts_counter["count"] += 1
            aio = getattr(client, "aio", None)
            if aio is not None:
                resp = await aio.models.generate_content(
                    model=self.settings.gemini_model,
                    contents=parts,
                    config=gen_config,
                )
            else:
                resp = await asyncio.to_thread(
                    client.models.generate_content,
                    model=self.settings.gemini_model,
                    contents=parts,
                    config=gen_config,
                )
            return (getattr(resp, "text", None) or "").strip()

        content = await run_with_retry_and_timeout(
            _invoke,
            timeout_seconds=self.settings.ai_timeout_seconds,
            max_retries=self.settings.ai_max_retries,
            backoff_base=self.settings.ai_backoff_base_seconds,
            backoff_max=self.settings.ai_backoff_max_seconds,
            provider_name=self.name,
        )
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)

        return ProviderCallResult(
            content=content,
            reasoning=None,
            provider=self.name,
            model=self.settings.gemini_model,
            latency_ms=latency_ms,
            attempts=attempts_counter["count"],
            fallback_used=False,
        )
