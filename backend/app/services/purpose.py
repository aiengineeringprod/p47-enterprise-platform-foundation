"""Purpose of use: a required declaration on data-access requests, checked against a per-tenant allowlist.

The caller states why it is reading or changing tenant data in the X-Purpose header. The value must be on
the allowlist configured for the caller's tenant (config key `purposes.allowlist`). A tenant with no entry has
no permitted purposes, so every data access from it is refused (deny by default). The accepted purpose is
written to the audit event; a refused attempt is audited with the attempted value in its detail.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

PURPOSE_PATTERN = re.compile(r"^[a-z][a-z_]{2,39}$")
REASON_MISSING = "purpose_missing"
REASON_NOT_ALLOWED = "purpose_not_allowed"


def parse_allowlist(raw: Mapping[str, Any]) -> dict[str, tuple[str, ...]]:
    """Validate the configured allowlist. Raises ValueError with a message that names the tenant."""
    parsed: dict[str, tuple[str, ...]] = {}
    for tenant_id, purposes in raw.items():
        if not isinstance(purposes, list) or not all(
            isinstance(item, str) and PURPOSE_PATTERN.fullmatch(item) for item in purposes
        ):
            raise ValueError(f"purposes for tenant {tenant_id} must be a list of lowercase identifiers")
        parsed[str(tenant_id)] = tuple(sorted(set(purposes)))
    return parsed


def refusal_reason(allowlist: Mapping[str, tuple[str, ...]], tenant_id: str, purpose: str | None) -> str | None:
    """None when the purpose is allowed for this tenant, otherwise the reason code for the refusal."""
    value = (purpose or "").strip()
    if not value:
        return REASON_MISSING
    if value not in allowlist.get(tenant_id, ()):
        return REASON_NOT_ALLOWED
    return None
