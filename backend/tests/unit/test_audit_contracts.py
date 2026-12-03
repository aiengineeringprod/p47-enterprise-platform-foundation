"""Audit redaction, event construction and request contract boundaries."""

import pytest
from pydantic import ValidationError

from app.contracts import FlagUpdate, ProbeRequest, ResourceCreate, SessionRequest
from app.services.audit import build_event, redact
from tests.support import ctx


def test_redaction_removes_secret_named_fields_at_any_depth():
    cleaned = redact({"api_key": "abc", "nested": {"Authorization": "Bearer x", "ok": 1}, "list": [{"token": "t"}]})
    assert cleaned == {"api_key": "[redacted]", "nested": {"Authorization": "[redacted]", "ok": 1},
                       "list": [{"token": "[redacted]"}]}


def test_long_strings_are_truncated_so_detail_stays_small():
    cleaned = redact({"note": "x" * 500})
    assert cleaned["note"].endswith("...[truncated]")
    assert len(cleaned["note"]) < 300


def test_event_carries_actor_policy_version_and_outcome_from_context():
    event = build_event(ctx("acme", "admin"), "resource.create", "resource", "r1", "allow")
    assert event["tenant_id"] == "acme"
    assert event["actor"] == "acme-admin"
    assert event["policy_version"] == "2026-12-03.1"
    assert event["request_id"] == "req-test"


def test_unknown_outcome_label_is_rejected():
    with pytest.raises(ValueError):
        build_event(ctx("acme"), "resource.create", "resource", "r1", "maybe")


def test_resource_create_refuses_smuggled_tenant_id():
    with pytest.raises(ValidationError):
        ResourceCreate(kind="service", name="x", tenant_id="globex")


@pytest.mark.parametrize("payload", [
    {"kind": "Service", "name": "x"},          # uppercase kind
    {"kind": "service", "name": ""},           # empty name (boundary)
    {"kind": "service", "name": "x" * 121},    # one past the name limit
    {"kind": "service", "name": "x", "labels": {str(i): "v" for i in range(11)}},  # eleven labels
    {"kind": "service", "name": "x", "labels": {"k" * 41: "v"}},                  # long label key
])
def test_resource_create_boundaries_are_enforced(payload):
    with pytest.raises(ValidationError):
        ResourceCreate(**payload)


def test_resource_create_accepts_exact_limits():
    body = ResourceCreate(kind="service", name="x" * 120, labels={str(i): "v" for i in range(10)})
    assert len(body.labels) == 10


def test_flag_update_refuses_extra_fields_and_non_boolean_values():
    with pytest.raises(ValidationError):
        FlagUpdate(enabled=True, tenant_id="globex")
    with pytest.raises(ValidationError):
        FlagUpdate(enabled="yes")


def test_session_role_is_limited_to_known_roles():
    assert SessionRequest(tenant="acme", role="viewer").role == "viewer"
    with pytest.raises(ValidationError):
        SessionRequest(tenant="acme", role="root")
    with pytest.raises(ValidationError):
        SessionRequest(tenant="Acme!", role="viewer")


def test_probe_request_rejects_unknown_behaviour():
    with pytest.raises(ValidationError):
        ProbeRequest(behaviour="explode", operation="read")
