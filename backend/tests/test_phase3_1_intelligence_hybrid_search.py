"""Phase 3 Increment 3.1 tests: Circuit breaker, TTL cache, token/cost ledger, persistent Endee, hybrid search, and SQL analytics."""

from __future__ import annotations

import datetime
import sys
import types

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

if "app.services.embedding_service" not in sys.modules:
    _stub_emb = types.ModuleType("app.services.embedding_service")
    _stub_emb.embedding_service = types.SimpleNamespace(embed_text=lambda text: [0.3, 0.7, 0.1, 0.2])
    sys.modules["app.services.embedding_service"] = _stub_emb

from app.config.settings import Settings  # noqa: E402
from app.models.intelligence import ProviderCallResult  # noqa: E402
from app.routes.ask import router as ask_router  # noqa: E402
from app.routes.incidents import router as incidents_router  # noqa: E402
from app.routes.intelligence import router as intelligence_router  # noqa: E402
from app.routes.search import router as search_router  # noqa: E402
from app.services import rag_pipeline  # noqa: E402
from app.services.endee_client import EndeeClient, endee_client  # noqa: E402
from app.services.providers.base import ProviderCircuitOpenError, ProviderTimeoutError  # noqa: E402
from app.services.providers.router import ProviderRouter  # noqa: E402
from app.utils import database  # noqa: E402
from app.utils.auth import AuthContext, get_auth_context  # noqa: E402


class _StatefulDummyProvider:
    def __init__(self, name: str = "nvidia", fail: bool = False):
        self.name = name
        self.fail = fail
        self.calls = 0

    def is_configured(self) -> bool:
        return True

    async def generate(self, **kwargs) -> ProviderCallResult:
        self.calls += 1
        if self.fail:
            raise ProviderTimeoutError("upstream timeout")
        return ProviderCallResult(
            content=f"Reply #{self.calls} [EVT-1]",
            provider=self.name,
            model="nvidia/nemotron-3.5-super-vl-120b-a12b",
            latency_ms=25.0,
            prompt_tokens=120,
            completion_tokens=45,
            total_tokens=165,
            estimated_cost_usd=0.000051,
        )


@pytest.mark.asyncio
async def test_circuit_breaker_trips_recovers_and_cache_respects_tenants():
    primary = _StatefulDummyProvider("nvidia", fail=True)
    settings = Settings(ai_primary_provider="nvidia", allow_provider_fallback=False)
    router = ProviderRouter(
        settings,
        providers={"nvidia": primary},
        circuit_failure_threshold=2,
        circuit_recovery_seconds=0.1,
        cache_ttl_seconds=60.0,
    )

    # First 2 failures trip the circuit breaker
    for _ in range(2):
        with pytest.raises(Exception):
            await router.generate("Status check", organization_id="org-a", use_cache=False)

    assert router.circuit_status()["nvidia"]["state"] == "open"

    # Third call short-circuits immediately without hitting upstream provider
    calls_before = primary.calls
    with pytest.raises(ProviderCircuitOpenError):
        await router.generate("Status check", organization_id="org-a", use_cache=False)
    assert primary.calls == calls_before

    # Wait for recovery window -> half_open -> succeeds and closes breaker
    import asyncio

    await asyncio.sleep(0.15)
    primary.fail = False
    r1 = await router.generate("Summarize forklift alerts", organization_id="org-a")
    assert r1.cached is False
    assert router.circuit_status()["nvidia"]["state"] == "closed"

    # Same tenant + same query hits TTL cache (zero extra upstream calls)
    r2 = await router.generate("Summarize forklift alerts", organization_id="org-a")
    assert r2.cached is True
    assert primary.calls == calls_before + 1

    # Different tenant NEVER shares cached response
    r3 = await router.generate("Summarize forklift alerts", organization_id="org-b")
    assert r3.cached is False
    assert primary.calls == calls_before + 2

    # Ledger recorded tenant usage separately
    usage_a = database.get_ai_usage_summary_db("org-a")
    usage_b = database.get_ai_usage_summary_db("org-b")
    assert usage_a["total_requests"] == 2
    assert usage_a["cache_hits"] == 1
    assert usage_a["total_tokens"] == 330
    assert usage_b["total_requests"] == 1
    assert usage_b["cache_hits"] == 0


def test_persistent_endee_survives_restart_with_tenant_isolation():
    endee_client.clear()
    endee_client.insert(
        vector=[1.0, 0.0, 0.0, 0.0],
        metadata={"site_name": "Warehouse A", "camera_id": "cam-wh-1", "severity": "critical"},
        text="Worker without helmet near Warehouse A dock",
        organization_id="org-alpha",
    )
    endee_client.insert(
        vector=[1.0, 0.0, 0.0, 0.0],
        metadata={"site_name": "Plant Beta", "camera_id": "cam-beta-1", "severity": "low"},
        text="Unattended pallet in Plant Beta",
        organization_id="org-beta",
    )

    # Simulate cold process restart using a new EndeeClient instance backed by the same DB
    rehydrated = EndeeClient()
    alpha_hits = rehydrated.search([1.0, 0.0, 0.0, 0.0], organization_id="org-alpha", site_name="Warehouse A")
    assert len(alpha_hits) == 1
    assert "Warehouse A" in alpha_hits[0]["text"]

    # Cross-tenant filter yields zero leakage
    assert rehydrated.search([1.0, 0.0, 0.0, 0.0], organization_id="org-alpha", site_name="Plant Beta") == []


def test_hybrid_search_usage_and_real_analytics_api(monkeypatch):
    endee_client.clear()
    app = FastAPI()
    current_org = {"id": "org-wh"}
    app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        user_id=1, email="safety@wh.io", name="Safety Lead", organization_id=current_org["id"], role="org_owner"
    )
    app.include_router(search_router)
    app.include_router(ask_router)
    app.include_router(intelligence_router, prefix="/api")
    app.include_router(incidents_router, prefix="/api")
    client = TestClient(app)

    now = datetime.datetime.now(datetime.timezone.utc)
    yesterday = (now - datetime.timedelta(days=1)).isoformat()
    today = now.isoformat()

    # Seed Tenant org-wh events across two sites + one other-tenant event
    ev1 = database.add_event_to_db(
        "FORKLIFT_PROXIMITY",
        "/events/FORKLIFT_PROXIMITY/bay2.jpg",
        [1, 2],
        camera_id="cam-bay-2",
        site_name="Warehouse A",
        severity="critical",
        organization_id="org-wh",
    )
    ev2 = database.add_event_to_db(
        "RESTRICTED_ZONE_INTRUSION",
        "/events/RESTRICTED_ZONE_INTRUSION/gate1.jpg",
        [3],
        camera_id="cam-gate-1",
        site_name="Plant North",
        severity="high",
        organization_id="org-wh",
    )
    database.add_event_to_db(
        "FORKLIFT_PROXIMITY",
        "/events/FORKLIFT_PROXIMITY/other.jpg",
        [9],
        camera_id="cam-secret",
        site_name="Warehouse A",
        severity="critical",
        organization_id="org-other",
    )

    # Normalize timestamps on DB rows to ISO UTC for date-range test & trend check
    db = database.SessionLocal()
    try:
        r1 = db.query(database.EventDB).filter(database.EventDB.id == ev1).first()
        r2 = db.query(database.EventDB).filter(database.EventDB.id == ev2).first()
        r1.timestamp = yesterday
        r2.timestamp = today
        db.commit()
    finally:
        db.close()

    # Force degraded fallback inside hybrid search (offline-safe assertion)
    monkeypatch.setattr(
        rag_pipeline,
        "get_provider_router",
        lambda: ProviderRouter(Settings(nvidia_api_key="nvapi-test"), providers={"nvidia": _StatefulDummyProvider("nvidia", fail=True)}),
    )

    resp = client.post(
        "/search/hybrid",
        json={
            "query": "forklift proximity",
            "site_name": "Warehouse A",
            "severity": "critical",
            "include_ai_summary": True,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["degraded"] is True
    assert len(body["matches"]) == 1
    assert body["matches"][0]["event_id"] == ev1
    assert body["matches"][0]["site_name"] == "Warehouse A"
    assert body["matches"][0]["snapshot_path"] == "/events/FORKLIFT_PROXIMITY/bay2.jpg"
    assert "EVT-" in body["answer"]

    # Real analytics endpoint computes per-facility comparison cleanly for org-wh only
    analytics = client.get("/api/analytics/summary?days=7")
    assert analytics.status_code == 200
    a_data = analytics.json()
    assert a_data["total_incidents"] == 2
    sites = {s["site_name"]: s for s in a_data["facility_comparison"]}
    assert set(sites.keys()) == {"Warehouse A", "Plant North"}
    assert sites["Warehouse A"]["critical"] == 1

    # Usage endpoint returns circuit & ledger info cleanly
    usage_resp = client.get("/api/intelligence/usage?days=30")
    assert usage_resp.status_code == 200
    assert "circuits" in usage_resp.json()
    assert "total_cost" not in usage_resp.json()
    assert "estimated_cost_usd" in usage_resp.json()
