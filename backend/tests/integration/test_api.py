"""HTTP contract, authorization, idempotency, flags, resilience and audit completeness, against PostgreSQL."""

import pytest

from tests.support import data_header

pytestmark = pytest.mark.db


async def audit(client, keys, tenant, role="admin", **params):
    response = await client.get("/api/v1/audit", headers=data_header(keys, tenant, role), params={"limit": 200, **params})
    assert response.status_code == 200, response.text
    return response.json()


async def test_health_live_and_ready_report_database_ok(client):
    assert (await client.get("/health/live")).json() == {"status": "ok"}
    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"] == {"database": "ok"}
    assert ready.json()["ready"] is True


async def test_missing_key_is_refused_with_the_error_envelope(client):
    response = await client.get("/api/v1/resources")
    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "unauthenticated"
    assert body["request_id"] and response.headers["X-Request-ID"] == body["request_id"]


async def test_session_reports_the_tenant_from_the_key(client, keys):
    body = (await client.get("/api/v1/session", headers=data_header(keys, "globex", "viewer"))).json()
    assert (body["tenant_id"], body["role"], body["caller"]) == ("globex", "viewer", "globex-viewer")


async def test_viewer_cannot_create_and_the_refusal_is_audited(client, keys):
    response = await client.post("/api/v1/resources", headers=data_header(keys, "acme", "viewer"),
                                 json={"kind": "service", "name": "nope"})
    assert response.status_code == 403
    events = await audit(client, keys, "acme")
    denied = [e for e in events if e["action"] == "resource.create"]
    assert denied and denied[0]["outcome"] == "deny" and denied[0]["reason_code"] == "role_insufficient"


async def test_admin_create_is_visible_only_to_its_tenant(client, keys):
    created = await client.post("/api/v1/resources", headers=data_header(keys, "acme"),
                                json={"kind": "service", "name": "Ledger sync", "labels": {"tier": "gold"}})
    assert created.status_code == 201
    rid = created.json()["id"]
    acme_ids = {r["id"] for r in (await client.get("/api/v1/resources", headers=data_header(keys, "acme", "viewer"))).json()}
    globex_ids = {r["id"] for r in (await client.get("/api/v1/resources", headers=data_header(keys, "globex", "viewer"))).json()}
    assert rid in acme_ids and rid not in globex_ids


async def test_cross_tenant_read_is_not_found_and_leaves_an_audit_trail_in_the_callers_tenant(client, keys):
    response = await client.get("/api/v1/resources/6f1c2a0e-6d1c-4e8a-9a3b-2c1f0b7d1e11",
                                headers=data_header(keys, "globex", "viewer"))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
    globex_events = await audit(client, keys, "globex", "viewer", action="resource.read")
    assert globex_events and globex_events[0]["reason_code"] == "not_found_in_tenant"
    acme_events = await audit(client, keys, "acme", "viewer", action="resource.read")
    assert acme_events == []


async def test_idempotent_create_replays_the_same_response(client, keys):
    headers = {**data_header(keys, "acme"), "Idempotency-Key": "order-2026-0001"}
    body = {"kind": "service", "name": "Replay target"}
    first = await client.post("/api/v1/resources", headers=headers, json=body)
    second = await client.post("/api/v1/resources", headers=headers, json=body)
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    assert any(e["outcome"] == "replayed" for e in await audit(client, keys, "acme"))


async def test_reusing_an_idempotency_key_with_a_different_body_conflicts(client, keys):
    headers = {**data_header(keys, "acme"), "Idempotency-Key": "order-2026-0002"}
    await client.post("/api/v1/resources", headers=headers, json={"kind": "service", "name": "A"})
    response = await client.post("/api/v1/resources", headers=headers, json={"kind": "service", "name": "B"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"
    assert any(e["reason_code"] == "idempotency_key_reused" for e in await audit(client, keys, "acme"))


async def test_flag_override_changes_only_the_tenant_that_set_it(client, keys):
    put = await client.put("/api/v1/flags/tenant_switcher", headers=data_header(keys, "initech"), json={"enabled": False})
    assert put.status_code == 200
    initech = {f["key"]: f for f in (await client.get("/api/v1/flags", headers=data_header(keys, "initech", "viewer"))).json()}
    acme = {f["key"]: f for f in (await client.get("/api/v1/flags", headers=data_header(keys, "acme", "viewer"))).json()}
    assert initech["tenant_switcher"]["enabled"] is False
    assert initech["tenant_switcher"]["source"] == "tenant override"
    assert acme["tenant_switcher"]["enabled"] is True
    assert acme["tenant_switcher"]["source"] == "platform default"


async def test_undeclared_flag_is_not_found_and_audited(client, keys):
    response = await client.put("/api/v1/flags/shadow_mode", headers=data_header(keys, "acme"), json={"enabled": True})
    assert response.status_code == 404
    assert any(e["reason_code"] == "undeclared_flag" for e in await audit(client, keys, "acme"))


async def test_probe_is_refused_when_the_tenant_flag_is_off(client, keys):
    response = await client.post("/api/v1/probes/dependency", headers=data_header(keys, "globex"),
                                 json={"behaviour": "ok", "operation": "read"})
    assert response.status_code == 403
    assert any(e["reason_code"] == "feature_flag_off" for e in await audit(client, keys, "globex"))


@pytest.mark.parametrize(("behaviour", "operation", "status", "attempts"), [
    ("ok", "read", "ok", 1),
    ("flaky", "read", "ok", 2),                    # read recovers on retry
    ("flaky", "write", "dependency_failure", 1),   # write is never retried
    ("slow", "read", "dependency_timeout", 1),     # bounded by the deadline, retryable
    ("slow", "write", "unknown_remote_outcome", 1),  # timeout on a write is unknown, not retried
    ("fail", "write", "dependency_failure", 1),
])
async def test_dependency_policy_outcomes(client, keys, behaviour, operation, status, attempts):
    response = await client.post("/api/v1/probes/dependency", headers=data_header(keys, "acme"),
                                 json={"behaviour": behaviour, "operation": operation})
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["attempts"]) == (status, attempts)


async def test_every_mutation_produces_exactly_one_audit_event_in_order(client, keys):
    h = data_header(keys, "acme")
    created = (await client.post("/api/v1/resources", headers=h, json={"kind": "policy", "name": "Audit A"})).json()
    await client.patch(f"/api/v1/resources/{created['id']}", headers=h, json={"name": "Audit B"})
    await client.put("/api/v1/flags/dependency_probe", headers=h, json={"enabled": True})
    await client.delete(f"/api/v1/resources/{created['id']}", headers=h)
    actions = [e["action"] for e in reversed(await audit(client, keys, "acme", action="resource."))]
    assert actions == ["resource.create", "resource.update", "resource.delete"]
    flag_events = await audit(client, keys, "acme", action="flag.set")
    assert len(flag_events) == 1 and flag_events[0]["detail"] == {"enabled": True}


async def test_audit_events_carry_actor_policy_version_and_request_id(client, keys):
    response = await client.post("/api/v1/resources", headers={**data_header(keys, "acme"), "X-Request-ID": "trace-abc-1"},
                                 json={"kind": "service", "name": "Fields"})
    assert response.status_code == 201
    event = next(e for e in await audit(client, keys, "acme") if e["request_id"] == "trace-abc-1")
    assert event["actor"] == "acme-admin" and event["policy_version"] == "2026-12-03.1"
    assert event["outcome"] == "allow"


async def test_metrics_and_traces_are_operator_only_and_tenant_filtered(client, keys):
    assert (await client.get("/api/v1/ops/metrics", headers=data_header(keys, "acme", "viewer"))).status_code == 403
    await client.post("/api/v1/probes/dependency", headers=data_header(keys, "acme"),
                      json={"behaviour": "ok", "operation": "read"})
    traces = (await client.get("/api/v1/ops/traces", headers=data_header(keys, "globex"))).json()
    assert all(span["name"] != "resilience.call" for span in traces["spans"])
    acme_traces = (await client.get("/api/v1/ops/traces", headers=data_header(keys, "acme"))).json()
    assert any(span["name"] == "resilience.call" for span in acme_traces["spans"])


async def test_config_view_is_admin_only_and_shows_sources_without_secrets(client, keys):
    assert (await client.get("/api/v1/config/effective", headers=data_header(keys, "acme", "viewer"))).status_code == 403
    body = (await client.get("/api/v1/config/effective", headers=data_header(keys, "acme"))).json()
    by_path = {i["path"]: i for i in body["items"]}
    assert by_path["limits.request_deadline_ms"]["source"] == "overlays/test.json"
    assert by_path["database_url"]["value"] == "[redacted]"
    assert "AUTH_KEYS" not in str(body) and "p47_test" not in str(body)


async def test_fixture_session_returns_a_working_key_for_the_requested_identity(client):
    minted = (await client.post("/api/v1/fixtures/session", json={"tenant": "globex", "role": "admin"})).json()
    assert minted["tenant_id"] == "globex"
    session = (await client.get("/api/v1/session", headers={"X-API-Key": minted["api_key"]})).json()
    assert session["tenant_id"] == "globex" and session["role"] == "admin"


async def test_openapi_documents_every_operation_with_summary_and_tags(client):
    spec = (await client.get("/openapi.json")).json()
    operations = [(m, op) for path in spec["paths"].values() for m, op in path.items()]
    assert len(operations) >= 19
    for method, operation in operations:
        assert operation.get("summary"), method
        assert operation.get("tags"), method
    assert spec["info"]["title"].startswith("P47")
