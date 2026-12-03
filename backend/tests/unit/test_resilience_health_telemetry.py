"""Resilience policy semantics, readiness reporting, and tenant-filtered traces."""

import asyncio
import time

from app.services.health import check_readiness
from app.services.resilience import run_with_policy
from app.services.telemetry import TENANT_ATTR, Telemetry


async def forever(_attempt):
    await asyncio.sleep(10)


async def test_read_that_recovers_after_one_transient_failure_reports_two_attempts():
    async def flaky(attempt):
        if attempt == 0:
            raise ConnectionError("transient")
        return "value"

    result = await run_with_policy(flaky, deadline_ms=500, max_retries=2, idempotent=True)
    assert (result.status, result.attempts, result.value) == ("ok", 2, "value")


async def test_read_timeout_is_bounded_by_the_total_deadline():
    started = time.monotonic()
    result = await run_with_policy(forever, deadline_ms=80, max_retries=2, idempotent=True)
    elapsed = time.monotonic() - started
    assert result.status == "dependency_timeout"
    assert result.retryable is True
    assert elapsed < 0.5  # never the sum of every attempt's sleep


async def test_write_timeout_is_unknown_outcome_and_is_never_retried():
    calls = []

    async def slow_write(attempt):
        calls.append(attempt)
        await asyncio.sleep(10)

    result = await run_with_policy(slow_write, deadline_ms=80, max_retries=2, idempotent=False)
    assert result.status == "unknown_remote_outcome"
    assert result.code == "unknown_remote_outcome"
    assert result.retryable is False
    assert calls == [0]


async def test_write_failure_is_reported_once_without_retry():
    async def broken(attempt):
        raise ConnectionError("down")

    result = await run_with_policy(broken, deadline_ms=500, max_retries=2, idempotent=False)
    assert result.status == "dependency_failure"
    assert result.attempts == 1


async def test_zero_retry_budget_gives_exactly_one_read_attempt():
    async def broken(attempt):
        raise ConnectionError("down")

    result = await run_with_policy(broken, deadline_ms=500, max_retries=0, idempotent=True)
    assert result.attempts == 1


async def test_readiness_reports_a_failing_and_a_hung_check_as_not_ready():
    async def failing():
        raise RuntimeError("boom")

    async def hung():
        await asyncio.sleep(10)

    report = await check_readiness({"db": failing, "cache": hung}, timeout_seconds=0.05)
    assert report.ready is False
    assert report.checks == {"db": "failed: RuntimeError", "cache": "timeout"}


async def test_readiness_is_ready_when_every_check_passes():
    async def ok():
        return None

    report = await check_readiness({"db": ok})
    assert report.ready is True and report.checks == {"db": "ok"}


def test_recent_spans_are_filtered_to_the_requesting_tenant():
    telemetry = Telemetry(buffer_size=50)
    with telemetry.tracer.start_as_current_span("acme.work") as span:
        span.set_attribute(TENANT_ATTR, "acme")
    with telemetry.tracer.start_as_current_span("globex.work") as span:
        span.set_attribute(TENANT_ATTR, "globex")
    names = [s["name"] for s in telemetry.recent_spans("acme")]
    assert names == ["acme.work"]
    assert "platform.tenant_id" not in telemetry.recent_spans("acme")[0]["attributes"]
    telemetry.shutdown()


def test_span_buffer_is_bounded():
    telemetry = Telemetry(buffer_size=3)
    for index in range(10):
        with telemetry.tracer.start_as_current_span(f"s{index}") as span:
            span.set_attribute(TENANT_ATTR, "acme")
    assert len(telemetry.exporter.spans) == 3
    telemetry.shutdown()
