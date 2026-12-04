"""Async OpenAI multimodal provider (used only when configured or explicitly authorized)."""

from __future__ import annotations

import time
from typing import Any, Optional, Sequence

from openai import AsyncOpenAI

from app.config.settings import Settings
from app.models.intelligence import ProviderCallResult
from app.services.providers.base import (
    BaseMultimodalProvider,
    ProviderConfigurationError,
    build_multimodal_messages,
    run_with_retry_and_timeout,
)


class OpenAIProvider(BaseMultimodalProvider):
    """OpenAI chat/vision provider using AsyncOpenAI."""

    name = "openai"

    def __init__(self, settings: Settings, client: Optional[AsyncOpenAI] = None) -> None:
        self.settings = settings
        self._client = client

    def is_configured(self) -> bool:
        return bool(self.settings.openai_api_key or self._client is not None)

    def _get_client(self) -> AsyncOpenAI:
        if self._client is not None:
            return self._client
        if not self.settings.openai_api_key:
            raise ProviderConfigurationError("OPENAI_API_KEY is not configured.")
        kwargs = {
            "api_key": self.settings.openai_api_key,
            "timeout": self.settings.ai_timeout_seconds,
            "max_retries": 0,
        }
        if self.settings.openai_base_url:
            kwargs["base_url"] = self.settings.openai_base_url
        self._client = AsyncOpenAI(**kwargs)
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
        messages = build_multimodal_messages(prompt, system_prompt=system_prompt, image_urls=image_urls)
        start = time.perf_counter()
        attempts_counter = {"count": 0}

        async def _invoke() -> Any:
            attempts_counter["count"] += 1
            kwargs = {
                "model": self.settings.openai_model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if response_json:
                kwargs["response_format"] = {"type": "json_object"}
            resp = await client.chat.completions.create(**kwargs)
            return (resp.choices[0].message.content or "").strip()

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
            model=self.settings.openai_model,
            latency_ms=latency_ms,
            attempts=attempts_counter["count"],
            fallback_used=False,
        )
