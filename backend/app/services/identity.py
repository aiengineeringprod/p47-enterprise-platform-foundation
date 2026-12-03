"""Identity service: maps an X-API-Key to a tenant, caller and role.

Keys are compared as SHA-256 digests with a constant-time comparison. The tenant comes only from the
matched key entry; no request field can change it. Keys are never logged or returned, except by the
fixture-only session endpoint when fixture_mode is on.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from dataclasses import dataclass

from app.services.errors import PlatformError

ROLE_RANK = {"viewer": 1, "admin": 2}


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    caller: str
    role: str


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class IdentityService:
    def __init__(self, auth_keys: Mapping[str, Mapping[str, str]], keep_plaintext: bool = False) -> None:
        self._entries: list[tuple[str, Principal]] = []
        self._plaintext: dict[tuple[str, str], str] = {}
        for key, entry in auth_keys.items():
            principal = Principal(entry["tenant_id"], entry["caller"], entry["role"])
            self._entries.append((_digest(key), principal))
            if keep_plaintext:
                self._plaintext[(principal.tenant_id, principal.role)] = key

    def authenticate(self, presented: str | None) -> Principal:
        if not presented:
            raise PlatformError("unauthenticated", "X-API-Key header is required")
        candidate = _digest(presented)
        matched: Principal | None = None
        for stored, principal in self._entries:
            if hmac.compare_digest(candidate, stored):
                matched = principal
        if matched is None:
            raise PlatformError("unauthenticated", "the API key is not recognised")
        return matched

    def fixture_key(self, tenant_id: str, role: str) -> str | None:
        """Fixture mode only. Returns the configured key for a tenant and role, if one exists."""
        return self._plaintext.get((tenant_id, role))

    def tenants(self) -> list[str]:
        return sorted({principal.tenant_id for _, principal in self._entries})


def require_role(principal: Principal, role: str) -> None:
    if ROLE_RANK[principal.role] < ROLE_RANK[role]:
        raise PlatformError("forbidden", f"this operation needs the {role} role")
