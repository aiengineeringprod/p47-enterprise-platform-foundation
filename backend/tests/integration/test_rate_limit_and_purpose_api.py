"""Rate limiting (429, Retry-After, tenant isolation, refill, metrics) and purpose of use over HTTP, against PostgreSQL.

Each test builds its own app with the limits it needs through PLATFORM_* overrides, so buckets start full
and no test can drain another test's budget.
"""

import asyncio
from contextlib import asynccontextmanager

import pytest
from httpx import ASGITransport, AsyncClient

from app.db import drop_schema, make_engine
from app.main import create_app
from tests.support import data_header, header, settings_for

pytestmark = pytest.mark.db

ACME_RESOURCE = "6f1c2a0e-6d1c-4e8a-9a3b-2c1f0b7d1e11"
GLOBEX_RESOURCE = "7a2d3b1f-7e2d-4f9b-8b4c-3d2e1c8e2f21"


@asynccontextmanager
async def running_app(db_url, keys, **env):
    engine = make_engine(db_url)
    await drop_schema(engine)
    application = create_app(settings_for(db_url, keys, **env), engine)
    async with application.router.lifespan_context(application):
        async with AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as http:
            yield http


async def audit_rows(client, keys, tenant="acme", role="admin", **params):
    response = await client.get("/api/v1/audit", headers=header(keys, tenant, role), params={"limit": 200, **params})
    assert response.status_code == 200, response.text
    return response.json()


# -- rate limiting ------------------------------------------------------------------------

async def test_an_empty_caller_bucket_returns_429_with_retry_after_and_the_error_envelope(db_url, keys):
    async with running_app(db_url, keys, PLATFORM_RATE_LIMITS__CALLER__CAPACITY="3",
                           PLATFORM_RATE_LIMITS__CALLER__REFILL_PER_SECOND="0.01") as client:
        h = header(keys, "acme")
        for _ in range(3):
            assert (await client.get("/api/v1/session", headers=h)).status_code == 200
        response = await client.get("/api/v1/session", headers={**h, "X-Request-ID": "limit-test-1"})
        assert response.status_code == 429
        retry_after = int(response.headers["Retry-After"])
        assert 90 <= retry_after <= 100  # one token at 0.01 per second, allowing for elapsed time
        body = response.json()
        assert body["error"]["code"] == "rate_limited"
        assert "caller" in body["error"]["message"]
        assert body["request_id"] == "limit-test-1" == response.headers["X-Request-ID"]


async def test_health_endpoints_are_never_rate_limited(db_url, keys):
    async with running_app(db_url, keys, PLATFORM_RATE_LIMITS__CALLER__CAPACITY="1",
                           PLATFORM_RATE_LIMITS__CALLER__REFILL_PER_SECOND="0.01") as client:
        h = header(keys, "acme")
        assert (await client.get("/api/v1/session", headers=h)).status_code == 200
        assert (await client.get("/api/v1/session", headers=h)).status_code == 429
        assert (await client.get("/health/live")).status_code == 200


async def test_the_tenant_bucket_is_shared_by_its_callers_and_does_not_throttle_other_tenants(db_url, keys):
    async with running_app(db_url, keys, PLATFORM_RATE_LIMITS__TENANT__CAPACITY="3",
                           PLATFORM_RATE_LIMITS__TENANT__REFILL_PER_SECOND="0.01",
                           PLATFORM_RATE_LIMITS__CALLER__CAPACITY="50") as client:
        assert (await client.get("/api/v1/session", headers=header(keys, "acme"))).status_code == 200
        assert (await client.get("/api/v1/session", headers=header(keys, "acme"))).status_code == 200
        assert (await client.get("/api/v1/session", headers=header(keys, "acme", "viewer"))).status_code == 200
        refused = await client.get("/api/v1/session", headers=header(keys, "acme", "viewer"))
        assert refused.status_code == 429
        assert "tenant" in refused.json()["error"]["message"]
        assert int(refused.headers["Retry-After"]) >= 1
        assert (await client.get("/api/v1/session", headers=header(keys, "globex", "viewer"))).status_code == 200


async def test_a_refill_restores_access_after_the_retry_window(db_url, keys):
    async with running_app(db_url, keys, PLATFORM_RATE_LIMITS__CALLER__CAPACITY="1",
                           PLATFORM_RATE_LIMITS__CALLER__REFILL_PER_SECOND="20") as client:
        h = header(keys, "acme")
        assert (await client.get("/api/v1/session", headers=h)).status_code == 200
        refused = await client.get("/api/v1/session", headers=h)
        assert refused.status_code == 429 and refused.headers["Retry-After"] == "1"
        await asyncio.sleep(0.1)  # two tokens at 20 per second
        assert (await client.get("/api/v1/session", headers=h)).status_code == 200


async def test_rate_limit_state_is_visible_to_the_caller_and_denials_are_counted_without_identifiers(db_url, keys):
    async with running_app(db_url, keys, PLATFORM_RATE_LIMITS__CALLER__CAPACITY="3",
                           PLATFORM_RATE_LIMITS__CALLER__REFILL_PER_SECOND="0.01") as client:
        state = (await client.get("/api/v1/rate-limit", headers=header(keys, "acme"))).json()
        assert state["tenant"]["scope"] == "tenant" and state["tenant"]["capacity"] == 200
        assert state["caller"]["capacity"] == 3 and state["caller"]["retry_after"] == 0
        assert state["caller"]["available"] == pytest.approx(2, abs=0.01)  # this request spent one of three
        assert (await client.get("/api/v1/session", headers=header(keys, "acme"))).status_code == 200
        assert (await client.get("/api/v1/session", headers=header(keys, "acme"))).status_code == 200
        assert (await client.get("/api/v1/session", headers=header(keys, "acme"))).status_code == 429

        metrics = await client.get("/api/v1/ops/metrics", headers=header(keys, "globex"))
        assert metrics.status_code == 200
        body = metrics.json()
        assert body["counters"]["ratelimit.denied.caller"] >= 1
        assert body["counters"]["ratelimit.allowed"] >= 1
        assert body["rate_limit_buckets"] >= 2
        assert "acme" not in metrics.text and "globex" not in metrics.text


# -- purpose of use ---------------------------------------------------------------------------

async def test_every_resources_operation_refuses_a_missing_purpose_with_422_and_audits_each_refusal(db_url, keys):
    async with running_app(db_url, keys) as client:
        created = await client.post("/api/v1/resources", headers=data_header(keys, "acme"),
                                    json={"kind": "service", "name": "Purpose probe"})
        rid = created.json()["id"]
        h = header(keys, "acme")
        refusals = [
            await client.get("/api/v1/resources", headers=h),
            await client.get(f"/api/v1/resources/{ACME_RESOURCE}", headers=h),
            await client.post("/api/v1/resources", headers=h, json={"kind": "service", "name": "No purpose"}),
            await client.patch(f"/api/v1/resources/{rid}", headers=h, json={"name": "No purpose"}),
            await client.delete(f"/api/v1/resources/{rid}", headers=h),
        ]
        for response in refusals:
            assert response.status_code == 422, response.text
            assert response.json()["error"]["code"] == "validation_error"
            assert "X-Purpose" in response.json()["error"]["message"]
        still_there = await client.get(f"/api/v1/resources/{rid}", headers=data_header(keys, "acme"))
        assert still_there.status_code == 200  # the refused delete and rename changed nothing
        assert still_there.json()["name"] == "Purpose probe"
        missing = [e for e in await audit_rows(client, keys) if e["reason_code"] == "purpose_missing"]
        assert len(missing) == 5 and all(e["outcome"] == "deny" for e in missing)


async def test_a_blank_purpose_counts_as_missing(db_url, keys):
    async with running_app(db_url, keys) as client:
        response = await client.get("/api/v1/resources", headers=data_header(keys, "acme", purpose="   "))
        assert response.status_code == 422


@pytest.mark.parametrize("purpose", ["research", "made_up", "Service_Operations", "x" * 200])
async def test_a_purpose_outside_the_tenants_allowlist_is_refused_and_the_attempt_is_audited(db_url, keys, purpose):
    async with running_app(db_url, keys) as client:
        response = await client.get("/api/v1/resources", headers=data_header(keys, "acme", purpose=purpose))
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "validation_error"
        denial = next(e for e in await audit_rows(client, keys, action="resource.list")
                      if e["reason_code"] == "purpose_not_allowed")
        assert denial["outcome"] == "deny"
        assert denial["detail"]["purpose"] == purpose


async def test_the_allowlist_is_per_tenant(db_url, keys):
    async with running_app(db_url, keys) as client:
        ok = await client.get("/api/v1/resources", headers=data_header(keys, "acme", purpose="customer_support"))
        assert ok.status_code == 200
        refused = await client.get("/api/v1/resources", headers=data_header(keys, "globex", purpose="customer_support"))
        assert refused.status_code == 422
        assert (await client.get("/api/v1/resources", headers=data_header(keys, "globex", purpose="research"))).status_code == 200
        assert (await client.get("/api/v1/resources", headers=data_header(keys, "initech", purpose="research"))).status_code == 422


async def test_a_tenant_whose_allowlist_is_emptied_by_configuration_cannot_reach_its_data(db_url, keys):
    async with running_app(db_url, keys, PLATFORM_PURPOSES__ALLOWLIST__INITECH="[]") as client:
        purposes = (await client.get("/api/v1/purposes", headers=header(keys, "initech"))).json()
        assert purposes["purposes"] == []
        assert (await client.get("/api/v1/resources", headers=data_header(keys, "initech"))).status_code == 422


async def test_the_purpose_is_recorded_on_the_audit_event_of_each_data_access(db_url, keys):
    async with running_app(db_url, keys) as client:
        created = await client.post("/api/v1/resources",
                                    headers=data_header(keys, "acme", purpose="customer_support"),
                                    json={"kind": "service", "name": "Recorded"})
        assert created.status_code == 201
        rid = created.json()["id"]
        read = await client.get(f"/api/v1/resources/{rid}", headers=data_header(keys, "acme", purpose="audit_review"))
        assert read.status_code == 200
        listed = await client.get("/api/v1/resources", headers=data_header(keys, "acme", purpose="service_operations"))
        assert listed.status_code == 200

        events = {(e["action"], e["resource_id"]): e for e in await audit_rows(client, keys)}
        assert events[("resource.create", rid)]["purpose"] == "customer_support"
        assert events[("resource.read", rid)]["purpose"] == "audit_review"
        assert events[("resource.list", "-")]["purpose"] == "service_operations"
        assert events[("resource.list", "-")]["detail"]["count"] >= 1


async def test_the_purposes_endpoint_lists_only_the_callers_own_allowlist(db_url, keys):
    async with running_app(db_url, keys) as client:
        acme = (await client.get("/api/v1/purposes", headers=header(keys, "acme", "viewer"))).json()
        assert acme == {"tenant_id": "acme", "header": "X-Purpose",
                        "purposes": ["audit_review", "customer_support", "service_operations"]}
        initech = (await client.get("/api/v1/purposes", headers=header(keys, "initech"))).json()
        assert initech["purposes"] == ["service_operations"]


async def test_openapi_documents_the_purpose_header_and_the_new_operations(db_url, keys):
    async with running_app(db_url, keys) as client:
        spec = (await client.get("/openapi.json")).json()
        get_parameters = spec["paths"]["/api/v1/resources"]["get"]["parameters"]
        assert any(p["in"] == "header" and p["name"] == "X-Purpose" and p["required"] is False for p in get_parameters)
        assert "/api/v1/purposes" in spec["paths"] and "/api/v1/rate-limit" in spec["paths"]
        assert "422" in spec["paths"]["/api/v1/resources"]["post"]["responses"]
        assert "429" in spec["info"]["description"] and "Retry-After" in spec["info"]["description"]
