# SafeCity AI — Multi-Tenant Data Isolation Specification

Hierarchy enforced: **Platform -> Organization (`organization_id`) -> Site (`site_id`) -> Camera (`camera_id`) -> Rule (`SafetyRuleDB`) -> Incident (`EventDB` / `IncidentIntelligenceDB`)**.

1. **Server-Derived Org Context:** `get_auth_context()` resolves `organization_id` exclusively from verified JWT membership (`OrgMembershipDB`) or scoped `ApiKeyDB`. Spoofed `X-Organization-Id` headers return `403` and log `cross_tenant_blocked` into `security_events`.
2. **Scoped Persistence & Cache Keys:**
   - SQLite/PostgreSQL queries filter every tenant resource by `organization_id`. (Note: native PostgreSQL Row-Level Security DDL policies should be layered on staging PostgreSQL DB roles when `psql` is provisioned.)
   - `EndeeClient` filters vector search on `organization_id`.
   - `ProviderRouter` TTL response cache keys hash `organization_id` into `cache_key`.
   - `ConnectionManager` WebSockets map every socket to `ctx.organization_id` and broadcast strictly within tenant boundary (`code=1008` on mismatch).
3. **Cross-Tenant Verification:** Verified end-to-end across 2 organizations for cameras, sites, incidents, PDFs, signed media URLs, edge gateways, billing events, AI usage/status, and WebSockets (`test_phase8_readiness_security.py`).
