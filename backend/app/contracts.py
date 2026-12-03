"""Versioned API contracts. Request bodies forbid unknown fields, so a client cannot smuggle a
tenant_id, role or other authority into a write. Responses never carry API keys or secrets."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

TENANT_PATTERN = r"^[a-z][a-z0-9-]{1,30}$"
KIND_PATTERN = r"^[a-z][a-z_]{1,39}$"
FLAG_PATTERN = r"^[a-z][a-z_]{2,39}$"
IDEM_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,128}$")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ResourceCreate(StrictModel):
    kind: str = Field(pattern=KIND_PATTERN, description="Resource kind, lowercase with underscores.",
                      examples=["service"])
    name: str = Field(min_length=1, max_length=120, examples=["Checkout API"])
    labels: dict[str, str] = Field(default_factory=dict, max_length=10,
                                   description="Up to ten short string labels.", examples=[{"tier": "gold"}])

    @field_validator("labels")
    @classmethod
    def _label_sizes(cls, value: dict[str, str]) -> dict[str, str]:
        for key, item in value.items():
            if len(key) > 40 or len(item) > 80:
                raise ValueError("label keys are at most 40 characters and values at most 80")
        return value


class ResourceUpdate(StrictModel):
    name: str = Field(min_length=1, max_length=120, examples=["Checkout API v2"])


class ResourceView(BaseModel):
    id: str = Field(examples=["6f1c2a0e-6d1c-4e8a-9a3b-2c1f0b7d1e11"])
    tenant_id: str = Field(examples=["acme"])
    kind: str
    name: str
    labels: dict[str, str]
    created_at: datetime


class FlagUpdate(StrictModel):
    enabled: StrictBool = Field(examples=[True])


class FlagView(BaseModel):
    key: str = Field(examples=["audit_export"])
    enabled: bool
    default: bool
    source: str = Field(description="platform default or tenant override", examples=["tenant override"])


class AuditEventView(BaseModel):
    id: str
    occurred_at: datetime
    actor: str
    role: str
    action: str
    resource_type: str
    resource_id: str
    outcome: Literal["allow", "deny", "replayed", "unknown_outcome", "error"]
    reason_code: str
    policy_version: str
    request_id: str
    purpose: str = Field(default="", description="Purpose of use declared with the request; empty when none applied.",
                         examples=["service_operations"])
    detail: dict[str, Any]


class BucketView(BaseModel):
    scope: Literal["tenant", "caller"]
    capacity: float = Field(description="Maximum tokens the bucket holds.", examples=[60])
    refill_per_second: float = Field(description="Tokens added per second, up to the capacity.", examples=[10])
    available: float = Field(description="Tokens available now (a request needs one whole token).", examples=[42.5])
    retry_after: int = Field(description="Seconds until one whole token is available; 0 when a request would pass.")


class RateLimitView(BaseModel):
    tenant: BucketView
    caller: BucketView


class PurposesView(BaseModel):
    tenant_id: str = Field(examples=["acme"])
    header: str = Field(default="X-Purpose", description="Send the chosen value in this header on data-access requests.")
    purposes: list[str] = Field(description="Allowed purposes of use for this tenant. Empty means none are permitted.")


class SessionRequest(StrictModel):
    tenant: str = Field(pattern=TENANT_PATTERN, examples=["acme"])
    role: Literal["viewer", "admin"] = Field(examples=["admin"])


class FixtureSession(BaseModel):
    tenant_id: str
    role: str
    api_key: str = Field(description="Fixture mode only. Never returned when fixture_mode is off.")


class SessionView(BaseModel):
    tenant_id: str = Field(examples=["acme"])
    caller: str = Field(examples=["acme-admin"])
    role: str
    policy_version: str
    request_id: str


class TenantView(BaseModel):
    id: str
    display_name: str
    created_at: datetime | None = None


class ProbeRequest(StrictModel):
    behaviour: Literal["ok", "slow", "flaky", "fail"] = Field(
        description="Simulated downstream: ok, slow (past the deadline), flaky (first attempt fails), fail (always).",
        examples=["flaky"],
    )
    operation: Literal["read", "write"] = Field(examples=["write"])


class ProbeResult(BaseModel):
    status: str
    operation: str
    attempts: int
    elapsed_ms: float
    code: str
    retryable: bool
    next_step: str


class ConfigItemView(BaseModel):
    path: str
    value: Any
    source: str
    secret: bool


class ConfigView(BaseModel):
    environment: str
    items: list[ConfigItemView]


class ReadyView(BaseModel):
    ready: bool
    checks: dict[str, str]
    environment: str
    version: str


class ErrorBody(BaseModel):
    code: str = Field(examples=["forbidden"])
    message: str = Field(examples=["this operation needs the admin role"])


class ErrorEnvelope(BaseModel):
    error: ErrorBody
    request_id: str
