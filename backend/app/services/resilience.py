"""Resilience policy: one total deadline, bounded retries for reads, and an explicit unknown outcome
for writes.

- Reads (idempotent) retry on timeout or failure while attempts and deadline remain. Exhaustion is
  reported as dependency_timeout (retryable).
- Writes are attempted once. A timeout means the remote side may have acted, so the result is
  unknown_remote_outcome. It is never retried silently; the caller must reconcile by reading.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PolicyResult:
    status: str  # ok | dependency_timeout | unknown_remote_outcome | dependency_failure
    attempts: int
    elapsed_ms: float
    value: Any = None
    code: str = ""
    retryable: bool = False


async def run_with_policy(
    operation: Callable[[int], Awaitable[Any]],
    *,
    deadline_ms: int,
    max_retries: int,
    idempotent: bool,
    backoff_ms: int = 10,
) -> PolicyResult:
    started = time.monotonic()
    deadline = started + deadline_ms / 1000
    attempts_allowed = 1 + (max_retries if idempotent else 0)
    attempts = 0
    last_error: str | None = None
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        attempts += 1
        try:
            value = await asyncio.wait_for(operation(attempts - 1), timeout=remaining)
            return PolicyResult("ok", attempts, _elapsed(started), value=value)
        except TimeoutError:
            last_error = "timeout"
        except Exception:  # a dependency failure; the class is recorded, not the message
            last_error = "failure"
        if not idempotent:
            if last_error == "timeout":
                return PolicyResult("unknown_remote_outcome", attempts, _elapsed(started),
                                    code="unknown_remote_outcome", retryable=False)
            return PolicyResult("dependency_failure", attempts, _elapsed(started),
                                code="dependency_failure", retryable=True)
        if attempts >= attempts_allowed:
            break
        pause = min(backoff_ms * (2 ** (attempts - 1)) / 1000, max(deadline - time.monotonic(), 0))
        if pause > 0:
            await asyncio.sleep(pause)
    if last_error == "failure":
        return PolicyResult("dependency_failure", attempts, _elapsed(started), code="dependency_failure", retryable=True)
    return PolicyResult("dependency_timeout", attempts, _elapsed(started), code="dependency_timeout", retryable=True)


def _elapsed(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)
