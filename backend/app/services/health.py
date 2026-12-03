"""Health service. Liveness says the process runs; readiness says it can serve (database reachable,
schema present, configuration loaded). Readiness is bounded by a short timeout so a hung database
turns into a clear not-ready answer instead of a hung probe."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field


@dataclass
class ReadinessReport:
    ready: bool
    checks: dict[str, str] = field(default_factory=dict)


async def check_readiness(
    checks: dict[str, Callable[[], Awaitable[None]]],
    timeout_seconds: float = 2.0,
) -> ReadinessReport:
    report = ReadinessReport(ready=True)
    for name, probe in checks.items():
        try:
            await asyncio.wait_for(probe(), timeout=timeout_seconds)
            report.checks[name] = "ok"
        except TimeoutError:
            report.checks[name] = "timeout"
            report.ready = False
        except Exception as exc:  # readiness reports the failure class, never the message
            report.checks[name] = f"failed: {type(exc).__name__}"
            report.ready = False
    return report
