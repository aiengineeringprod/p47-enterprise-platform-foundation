"""Token-bucket rate limiting per tenant and per caller.

Every authenticated request consults two buckets: one for its tenant and one for its caller inside that
tenant. The request passes only when both hold a whole token, and only then are both charged. A refused
request charges neither bucket, so a caller held back by the tenant bucket does not also drain its own.

Bucket keys include the tenant, so one tenant's traffic never changes another tenant's state. Caller keys
come from the configured AUTH_KEYS entries, so the number of buckets is bounded by configuration. Failed
authentication is not counted here; it never reaches this module.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

Clock = Callable[[], float]


@dataclass(frozen=True)
class BucketSpec:
    capacity: float
    refill_per_second: float

    def __post_init__(self) -> None:
        if self.capacity < 1:
            raise ValueError("a bucket needs a capacity of at least one token")
        if self.refill_per_second <= 0:
            raise ValueError("a bucket needs a positive refill rate")


@dataclass
class TokenBucket:
    spec: BucketSpec
    clock: Clock = field(default=time.monotonic, repr=False)
    tokens: float = field(init=False)
    updated_at: float = field(init=False)

    def __post_init__(self) -> None:
        self.tokens = float(self.spec.capacity)  # a new bucket starts full
        self.updated_at = self.clock()

    def _refill(self) -> None:
        now = self.clock()
        elapsed = max(0.0, now - self.updated_at)
        self.tokens = min(float(self.spec.capacity), self.tokens + elapsed * self.spec.refill_per_second)
        self.updated_at = now

    def available(self) -> float:
        self._refill()
        return self.tokens

    def seconds_until_token(self) -> float:
        """Zero when a token is available now, otherwise the time until the next whole token."""
        self._refill()
        if self.tokens >= 1:
            return 0.0
        return (1.0 - self.tokens) / self.spec.refill_per_second

    def take(self) -> None:
        """Spend one token. The caller must have checked that one is available."""
        self._refill()
        if self.tokens < 1:
            raise RuntimeError("take() called on an empty bucket")
        self.tokens -= 1


@dataclass(frozen=True)
class Decision:
    allowed: bool
    scope: str  # "" when allowed; "tenant" or "caller" names the bucket that refused
    retry_after: int  # whole seconds, at least 1 when refused, 0 when allowed


class RateLimiter:
    def __init__(self, tenant: BucketSpec, caller: BucketSpec, clock: Clock = time.monotonic) -> None:
        self._tenant_spec = tenant
        self._caller_spec = caller
        self._clock = clock
        self._tenants: dict[str, TokenBucket] = {}
        self._callers: dict[tuple[str, str], TokenBucket] = {}
        self._lock = threading.Lock()

    def _buckets(self, tenant_id: str, caller: str) -> tuple[TokenBucket, TokenBucket]:
        tenant_bucket = self._tenants.get(tenant_id)
        if tenant_bucket is None:
            tenant_bucket = self._tenants[tenant_id] = TokenBucket(self._tenant_spec, self._clock)
        caller_key = (tenant_id, caller)
        caller_bucket = self._callers.get(caller_key)
        if caller_bucket is None:
            caller_bucket = self._callers[caller_key] = TokenBucket(self._caller_spec, self._clock)
        return tenant_bucket, caller_bucket

    def check(self, tenant_id: str, caller: str) -> Decision:
        with self._lock:
            tenant_bucket, caller_bucket = self._buckets(tenant_id, caller)
            tenant_wait = tenant_bucket.seconds_until_token()
            caller_wait = caller_bucket.seconds_until_token()
            if tenant_wait == 0 and caller_wait == 0:
                tenant_bucket.take()
                caller_bucket.take()
                return Decision(allowed=True, scope="", retry_after=0)
            scope, wait = ("tenant", tenant_wait) if tenant_wait >= caller_wait else ("caller", caller_wait)
            return Decision(allowed=False, scope=scope, retry_after=max(1, math.ceil(wait)))

    def snapshot(self, tenant_id: str, caller: str) -> dict[str, dict[str, float | int | str]]:
        """Current state of both buckets without spending a token."""
        with self._lock:
            tenant_bucket, caller_bucket = self._buckets(tenant_id, caller)
            return {
                "tenant": _view("tenant", self._tenant_spec, tenant_bucket),
                "caller": _view("caller", self._caller_spec, caller_bucket),
            }

    def bucket_count(self) -> int:
        with self._lock:
            return len(self._tenants) + len(self._callers)


def _view(scope: str, spec: BucketSpec, bucket: TokenBucket) -> dict[str, float | int | str]:
    wait = bucket.seconds_until_token()
    return {
        "scope": scope,
        "capacity": spec.capacity,
        "refill_per_second": spec.refill_per_second,
        "available": round(bucket.available(), 3),
        "retry_after": 0 if wait == 0 else max(1, math.ceil(wait)),
    }
