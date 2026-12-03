"""Shared test helpers. Keys are minted per run; none of them is a real secret."""

from __future__ import annotations

import json
import secrets

from app.config import CONFIG_DIR, load_config
from app.services.tenancy import TenantContext

IDENTITIES = [
    ("acme", "admin"), ("acme", "viewer"),
    ("globex", "admin"), ("globex", "viewer"),
    ("initech", "admin"), ("initech", "viewer"),
]


def mint_keys() -> dict[tuple[str, str], str]:
    return {(tenant, role): secrets.token_urlsafe(32) for tenant, role in IDENTITIES}


def auth_keys_json(keys: dict[tuple[str, str], str]) -> str:
    return json.dumps({
        key: {"tenant_id": tenant, "caller": f"{tenant}-{role}", "role": role}
        for (tenant, role), key in keys.items()
    })


def environ_for(db_url: str, keys: dict[tuple[str, str], str], **extra: str) -> dict[str, str]:
    env = {
        "PLATFORM_ENV": "test",
        "DATABASE_URL": db_url,
        "AUTH_KEYS": auth_keys_json(keys),
    }
    env.update(extra)
    return env


def settings_for(db_url: str, keys: dict[tuple[str, str], str], **extra: str):
    return load_config(environ_for(db_url, keys, **extra), CONFIG_DIR).settings


PURPOSE = "service_operations"  # on the allowlist of every fixture tenant


def header(keys: dict[tuple[str, str], str], tenant: str, role: str = "admin") -> dict[str, str]:
    return {"X-API-Key": keys[(tenant, role)]}


def data_header(keys: dict[tuple[str, str], str], tenant: str, role: str = "admin",
                purpose: str = PURPOSE) -> dict[str, str]:
    """Key plus the X-Purpose header that every Resources request requires."""
    return {**header(keys, tenant, role), "X-Purpose": purpose}


def ctx(tenant: str, role: str = "admin") -> TenantContext:
    return TenantContext(tenant_id=tenant, caller=f"{tenant}-{role}", role=role,
                         request_id="req-test", policy_version="2026-12-03.1")
