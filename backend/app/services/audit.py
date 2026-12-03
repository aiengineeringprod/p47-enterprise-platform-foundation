"""Audit service: builds structured audit events and redacts sensitive detail before storage.

Completeness rule enforced by the API layer: every mutation, every authorization denial and every
cross-tenant refusal writes exactly one event in the same database transaction as the change it
describes (or in its own transaction for refusals, which change nothing).
"""

from __future__ import annotations

import re
from typing import Any

from app.services.tenancy import TenantContext

SENSITIVE_KEY = re.compile(r"(key|token|secret|password|authorization|credential)", re.IGNORECASE)
MAX_STRING = 200
OUTCOMES = ("allow", "deny", "replayed", "unknown_outcome", "error")


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            cleaned[key] = "[redacted]" if SENSITIVE_KEY.search(str(key)) else redact(item)
        return cleaned
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, str) and len(value) > MAX_STRING:
        return value[:MAX_STRING] + "...[truncated]"
    return value


def build_event(
    ctx: TenantContext,
    action: str,
    resource_type: str,
    resource_id: str,
    outcome: str,
    reason_code: str = "",
    detail: dict[str, Any] | None = None,
    purpose: str = "",
) -> dict[str, Any]:
    if outcome not in OUTCOMES:
        raise ValueError(f"unknown audit outcome {outcome}")
    return {
        "tenant_id": ctx.tenant_id,
        "actor": ctx.caller,
        "role": ctx.role,
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "outcome": outcome,
        "reason_code": reason_code,
        "policy_version": ctx.policy_version,
        "request_id": ctx.request_id,
        "purpose": purpose,
        "detail": redact(detail or {}),
    }
