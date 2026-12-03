"""Adversarial cases: spoofed tenant hints, injection-shaped identifiers, privilege escalation, oversize bodies."""

import pytest

from tests.support import data_header

pytestmark = pytest.mark.db

ACME_RESOURCE = "6f1c2a0e-6d1c-4e8a-9a3b-2c1f0b7d1e11"


async def test_tenant_header_spoofing_does_not_change_the_tenant(client, keys):
    spoofed = {**data_header(keys, "globex", "viewer"), "X-Tenant-Id": "acme", "X-Tenant": "acme"}
    rows = (await client.get("/api/v1/resources", headers=spoofed)).json()
    assert rows and all(r["tenant_id"] == "globex" for r in rows)


async def test_body_tenant_id_is_refused_rather_than_trusted(client, keys):
    response = await client.post("/api/v1/resources", headers=data_header(keys, "globex"),
                                 json={"kind": "service", "name": "x", "tenant_id": "acme"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_role_escalation_through_the_body_is_refused(client, keys):
    response = await client.post("/api/v1/resources", headers=data_header(keys, "acme", "viewer"),
                                 json={"kind": "service", "name": "x", "role": "admin"})
    assert response.status_code == 422  # extra fields are refused before authorization text is even considered


@pytest.mark.parametrize("hostile_id", ["' OR 1=1 --", "../../etc/passwd", "00000000-0000-0000-0000-000000000000x"])
async def test_injection_shaped_resource_ids_are_simply_not_found(client, keys, hostile_id):
    response = await client.get(f"/api/v1/resources/{hostile_id}", headers=data_header(keys, "acme", "viewer"))
    assert response.status_code == 404


async def test_a_viewer_cannot_delete_even_its_own_resource(client, keys):
    response = await client.delete(f"/api/v1/resources/{ACME_RESOURCE}", headers=data_header(keys, "acme", "viewer"))
    assert response.status_code == 403
    still_there = await client.get(f"/api/v1/resources/{ACME_RESOURCE}", headers=data_header(keys, "acme", "viewer"))
    assert still_there.status_code == 200


async def test_a_key_with_surrounding_whitespace_or_a_near_miss_is_refused(client, keys):
    real = keys[("acme", "admin")]
    for presented in [" " + real, real[:-1] + ("A" if real[-1] != "A" else "B")]:
        response = await client.get("/api/v1/session", headers={"X-API-Key": presented})
        assert response.status_code == 401


async def test_oversized_body_is_refused_before_it_is_parsed(client, keys):
    response = await client.post("/api/v1/resources",
                                 headers={**data_header(keys, "acme"), "content-length": "20000"},
                                 content=b"{}")
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


async def test_oversized_idempotency_key_is_a_validation_error(client, keys):
    response = await client.post("/api/v1/resources",
                                 headers={**data_header(keys, "acme"), "Idempotency-Key": "k" * 200},
                                 json={"kind": "service", "name": "x"})
    assert response.status_code == 422


async def test_unknown_routes_return_the_envelope_not_a_stack_trace(client):
    response = await client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_fixture_endpoints_are_absent_when_fixture_mode_is_off(db_url, keys):
    from httpx import ASGITransport, AsyncClient

    from app.db import drop_schema, make_engine
    from app.main import create_app
    from tests.support import settings_for

    settings = settings_for(db_url, keys, PLATFORM_SECURITY__FIXTURE_MODE="false")
    engine = make_engine(db_url)
    await drop_schema(engine)
    application = create_app(settings, engine)
    async with application.router.lifespan_context(application):
        async with AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as http:
            response = await http.post("/api/v1/fixtures/session", json={"tenant": "acme", "role": "admin"})
            assert response.status_code == 404
            assert (await http.get("/api/v1/fixtures/tenants")).status_code == 404
