"""Token-bucket behaviour (drain, refill, cap, Retry-After), tenant isolation of the limit, and rate-limit config."""

import pytest

from app.config import CONFIG_DIR, ConfigError, load_config
from app.services.rate_limit import BucketSpec, RateLimiter, TokenBucket
from tests.support import environ_for, mint_keys

KEYS = mint_keys()
BASE_ENV = environ_for("postgresql+asyncpg://p47:x@127.0.0.1:1/p47_test", KEYS)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_a_new_bucket_starts_full_and_each_take_drains_one_token():
    bucket = TokenBucket(BucketSpec(capacity=3, refill_per_second=1), FakeClock())
    assert bucket.available() == 3
    for expected in (2, 1, 0):
        bucket.take()
        assert bucket.available() == expected
    assert bucket.seconds_until_token() == pytest.approx(1.0)
    with pytest.raises(RuntimeError):
        bucket.take()


def test_a_bucket_refills_at_its_rate_and_never_holds_more_than_its_capacity():
    clock = FakeClock()
    bucket = TokenBucket(BucketSpec(capacity=3, refill_per_second=2), clock)
    for _ in range(3):
        bucket.take()
    clock.advance(0.25)  # half a token at 2 per second
    assert bucket.available() == pytest.approx(0.5)
    assert bucket.seconds_until_token() == pytest.approx(0.25)
    clock.advance(0.25)  # one whole token
    assert bucket.seconds_until_token() == 0
    clock.advance(100)
    assert bucket.available() == 3  # capped at capacity, however long it sat idle


def test_a_refused_check_reports_retry_after_in_whole_seconds_and_charges_nothing():
    clock = FakeClock()
    limiter = RateLimiter(tenant=BucketSpec(10, 10), caller=BucketSpec(1, 0.5), clock=clock)
    assert limiter.check("acme", "acme-admin").allowed
    refused = limiter.check("acme", "acme-admin")
    assert (refused.allowed, refused.scope, refused.retry_after) == (False, "caller", 2)
    assert limiter.snapshot("acme", "acme-admin")["tenant"]["available"] == 9  # the refusal did not charge the tenant


def test_waiting_the_retry_after_delay_restores_access():
    clock = FakeClock()
    limiter = RateLimiter(tenant=BucketSpec(100, 100), caller=BucketSpec(1, 0.5), clock=clock)
    limiter.check("acme", "acme-admin")
    denied = limiter.check("acme", "acme-admin")
    clock.advance(denied.retry_after)
    assert limiter.check("acme", "acme-admin").allowed


def test_the_tenant_bucket_is_shared_by_its_callers_and_isolated_from_other_tenants():
    clock = FakeClock()
    limiter = RateLimiter(tenant=BucketSpec(2, 1), caller=BucketSpec(10, 10), clock=clock)
    assert limiter.check("acme", "acme-admin").allowed
    assert limiter.check("acme", "acme-viewer").allowed  # a second caller spends the shared tenant token
    third = limiter.check("acme", "acme-admin")
    assert (third.allowed, third.scope) == (False, "tenant")
    assert limiter.check("globex", "globex-viewer").allowed  # another tenant is untouched
    assert limiter.snapshot("globex", "globex-viewer")["tenant"]["available"] == 1


def test_a_caller_bucket_is_scoped_to_its_tenant_so_equal_names_do_not_collide():
    limiter = RateLimiter(tenant=BucketSpec(100, 100), caller=BucketSpec(1, 0.1), clock=FakeClock())
    assert limiter.check("acme", "shared-name").allowed
    assert not limiter.check("acme", "shared-name").allowed
    assert limiter.check("globex", "shared-name").allowed
    assert limiter.check("acme", "other-caller").allowed


def test_the_snapshot_reports_both_buckets_without_spending_tokens():
    limiter = RateLimiter(tenant=BucketSpec(5, 1), caller=BucketSpec(3, 0.5), clock=FakeClock())
    for _ in range(3):
        limiter.snapshot("acme", "acme-admin")
    view = limiter.snapshot("acme", "acme-admin")
    assert view["caller"] == {"scope": "caller", "capacity": 3, "refill_per_second": 0.5, "available": 3.0, "retry_after": 0}
    assert view["tenant"]["available"] == 5.0
    assert limiter.bucket_count() == 2


def test_bucket_specs_must_allow_one_request_and_a_positive_refill():
    with pytest.raises(ValueError):
        BucketSpec(capacity=0, refill_per_second=1)
    with pytest.raises(ValueError):
        BucketSpec(capacity=1, refill_per_second=0)


def test_limits_come_from_base_then_overlay_then_environment_with_provenance():
    snap = load_config(BASE_ENV, CONFIG_DIR)
    assert snap.settings.rate_caller_capacity == 60
    assert next(i for i in snap.items if i.path == "rate_limits.caller.capacity").source == "base.json"

    prod = load_config({**BASE_ENV, "PLATFORM_ENV": "prod"}, CONFIG_DIR)
    assert prod.settings.rate_caller_capacity == 30
    assert next(i for i in prod.items if i.path == "rate_limits.caller.capacity").source == "overlays/prod.json"

    forced = load_config({**BASE_ENV, "PLATFORM_RATE_LIMITS__CALLER__CAPACITY": "3"}, CONFIG_DIR)
    assert forced.settings.rate_caller_capacity == 3
    assert next(i for i in forced.items if i.path == "rate_limits.caller.capacity").source == "environment PLATFORM_*"


def test_a_zero_refill_rate_is_refused_at_startup():
    with pytest.raises(ConfigError, match="rate_limits"):
        load_config({**BASE_ENV, "PLATFORM_RATE_LIMITS__CALLER__REFILL_PER_SECOND": "0"}, CONFIG_DIR)
