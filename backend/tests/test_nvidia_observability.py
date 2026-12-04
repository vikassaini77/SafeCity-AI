"""Observability, structured failure logging, request_id/returned_model capture, and /api/system/ai-status RBAC tests."""

from __future__ import annotations

import logging
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.routes.edge import router as edge_router
from app.services.providers.nvidia_provider import NvidiaProvider
from app.services.providers.router import ProviderRouter
from app.utils.auth import AuthContext, get_auth_context


class _ChunkStream:
    def __init__(self, chunks):
        self._chunks = list(chunks)
        self._idx = 0

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._idx >= len(self._chunks):
            raise StopAsyncIteration
        val = self._chunks[self._idx]
        self._idx += 1
        return val


class _FakeNvidiaClient:
    def __init__(self, fail_once: bool = False):
        self.fail_once = fail_once
        self.calls = 0

        async def _create(**_kwargs):
            self.calls += 1
            if self.fail_once:
                raise RuntimeError("Simulated 503 upstream failure")
            c1 = SimpleNamespace(
                id="chatcmpl-test-req-001",
                model="private/nvidia/nemotron-3.5-super-120b-a12b",
                usage=None,
                choices=[SimpleNamespace(delta=SimpleNamespace(content="TensorRT compiles ", reasoning_content=None))],
            )
            c2 = SimpleNamespace(
                id="chatcmpl-test-req-001",
                model="private/nvidia/nemotron-3.5-super-120b-a12b",
                usage=SimpleNamespace(prompt_tokens=20, completion_tokens=10, total_tokens=30),
                choices=[SimpleNamespace(delta=SimpleNamespace(content="models for low latency.", reasoning_content=None))],
            )
            return _ChunkStream([c1, c2])

        self.chat = SimpleNamespace(completions=SimpleNamespace(create=_create))


@pytest.mark.asyncio
async def test_router_structured_observability_logs_success_and_failure(caplog):
    settings = Settings(
        ai_primary_provider="nvidia",
        nvidia_api_key="nvapi-unit-test-secret",
        nvidia_model="nvidia/nemotron-3.5-super-vl-120b-a12b",
        ai_max_retries=0,
    )
    ok_provider = NvidiaProvider(settings, client=_FakeNvidiaClient(fail_once=False))
    router = ProviderRouter(settings=settings, providers={"nvidia": ok_provider})

    with caplog.at_level(logging.INFO, logger="safecity.ai_observability"):
        res = await router.generate(
            prompt="Check latency metrics",
            organization_id="org-obs-1",
            operation="audit_test",
        )

    assert res.request_id == "chatcmpl-test-req-001"
    assert res.requested_model == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert res.returned_model == "private/nvidia/nemotron-3.5-super-120b-a12b"
    assert res.total_tokens == 30

    obs_records = [r for r in caplog.records if r.name == "safecity.ai_observability"]
    assert obs_records
    logged = json.loads(obs_records[-1].message)
    assert logged["provider"] == "nvidia"
    assert logged["request_id"] == "chatcmpl-test-req-001"
    assert logged["returned_model"] == "private/nvidia/nemotron-3.5-super-120b-a12b"
    assert logged["status"] == "success"
    assert "nvapi-unit-test-secret" not in obs_records[-1].message
    assert "Check latency metrics" not in obs_records[-1].message

    # Now verify failed call records failed telemetry row with error_category
    fail_provider = NvidiaProvider(settings, client=_FakeNvidiaClient(fail_once=True))
    fail_router = ProviderRouter(settings=settings, providers={"nvidia": fail_provider})
    with pytest.raises(Exception):
        await fail_router.generate(
            prompt="Trigger failure log",
            organization_id="org-obs-1",
            operation="audit_fail_test",
        )

    from app.utils.database import get_system_ai_status_db

    status = get_system_ai_status_db(organization_id="org-obs-1")
    assert status["total_successful_requests"] >= 1
    assert status["total_failed_requests"] >= 1
    assert status["last_error_category"] is not None


def test_system_ai_status_admin_only_rbac_and_no_secrets(monkeypatch):
    monkeypatch.setenv("AI_PRIMARY_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-super-secret-must-not-leak")
    monkeypatch.setenv("NVIDIA_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b")
    from app.config.settings import get_settings

    get_settings.cache_clear()

    role_state = {"role": "viewer", "super": False}
    app = FastAPI()
    app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        user_id=1,
        email="audit@safecity.io",
        name="Audit User",
        organization_id="org-ai-status",
        role=role_state["role"],
        is_platform_admin=role_state["super"],
    )
    app.include_router(edge_router, prefix="/api")
    client = TestClient(app)

    # Non-admin roles blocked
    for blocked_role in ("viewer", "analyst", "security_operator", "safety_manager"):
        role_state["role"] = blocked_role
        res = client.get("/api/system/ai-status")
        assert res.status_code == 403

    # Admin roles allowed
    role_state["role"] = "org_admin"
    res = client.get("/api/system/ai-status")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["active_provider"] == "nvidia"
    assert body["active_model"] == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert body["nvidia_configured"] is True
    assert "fallback_enabled" in body
    assert "multimodal_supported" in body
    assert "nvapi-super-secret-must-not-leak" not in res.text
    get_settings.cache_clear()
