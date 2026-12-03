"""Platform SDK: the one module other agent projects import (copy it, or install the package).

It has no FastAPI dependency. It composes the platform services into a small typed surface:
identity -> rate limit -> TenantContext -> tenant_session -> repository, plus flags, audit, resilience and telemetry.
The HTTP layer in app/main.py is a thin adapter over this class.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.config import Settings
from app.db import apply_schema, make_engine, make_sessionmaker
from app.services.audit import build_event
from app.services.feature_flags import FlagState, evaluate
from app.services.health import ReadinessReport, check_readiness
from app.services.identity import IdentityService, Principal
from app.services.rate_limit import BucketSpec, RateLimiter
from app.services.resilience import PolicyResult, run_with_policy
from app.services.telemetry import TENANT_ATTR, Telemetry
from app.services.tenancy import TenantContext, TenantRepository, tenant_session

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "tenants.json"


@dataclass
class PlatformSDK:
    settings: Settings
    engine: AsyncEngine
    sessionmaker: async_sessionmaker
    identity: IdentityService
    telemetry: Telemetry
    rate_limiter: RateLimiter

    @classmethod
    def create(cls, settings: Settings, engine: AsyncEngine | None = None) -> PlatformSDK:
        engine = engine or make_engine(settings.database_url)
        return cls(
            settings=settings,
            engine=engine,
            sessionmaker=make_sessionmaker(engine),
            identity=IdentityService(settings.auth_keys, keep_plaintext=settings.fixture_mode),
            telemetry=Telemetry(settings.trace_buffer_size),
            rate_limiter=RateLimiter(
                tenant=BucketSpec(settings.rate_tenant_capacity, settings.rate_tenant_refill_per_second),
                caller=BucketSpec(settings.rate_caller_capacity, settings.rate_caller_refill_per_second),
            ),
        )

    # -- identity and context -------------------------------------------------
    def context(self, principal: Principal, request_id: str) -> TenantContext:
        return TenantContext(
            tenant_id=principal.tenant_id,
            caller=principal.caller,
            role=principal.role,
            request_id=request_id,
            policy_version=self.settings.policy_version,
        )

    # -- data ---------------------------------------------------------------
    def tenant_session(self, ctx: TenantContext):
        return tenant_session(self.sessionmaker, ctx)

    async def record_denial(self, ctx: TenantContext, action: str, resource_type: str, resource_id: str,
                            reason_code: str, detail: dict[str, Any] | None = None) -> None:
        """Refusals change nothing, so their audit event gets its own committed transaction."""
        event = build_event(ctx, action, resource_type, resource_id, "deny", reason_code, detail)
        async with self.tenant_session(ctx) as repo:
            await repo.add_audit(event)
        self.telemetry.count("authz.denials")

    async def flags_for(self, repo: TenantRepository) -> list[FlagState]:
        return evaluate(self.settings.flag_defaults, await repo.flag_override_map())

    # -- resilience and observability ------------------------------------------
    async def call_dependency(self, operation, *, idempotent: bool) -> PolicyResult:
        self.telemetry.count("dependency.calls")
        result = await run_with_policy(
            operation,
            deadline_ms=self.settings.request_deadline_ms,
            max_retries=self.settings.retry_max_attempts,
            idempotent=idempotent,
        )
        self.telemetry.count(f"dependency.{result.status}")
        return result

    @asynccontextmanager
    async def span(self, name: str, tenant_id: str | None = None, **attributes: Any) -> AsyncIterator[Any]:
        with self.telemetry.tracer.start_as_current_span(name) as span:
            if tenant_id:
                span.set_attribute(TENANT_ATTR, tenant_id)
            for key, value in attributes.items():
                span.set_attribute(key, value)
            yield span

    async def readiness(self) -> ReadinessReport:
        async def database() -> None:
            async with self.engine.connect() as conn:
                await conn.exec_driver_sql("SELECT 1")

        return await check_readiness({"database": database}, timeout_seconds=2.0)

    # -- lifecycle ------------------------------------------------------------
    async def start(self) -> None:
        await apply_schema(self.engine)
        if self.settings.fixture_mode:
            await self.seed_fixtures()

    async def seed_fixtures(self, path: Path = FIXTURES) -> None:
        """Idempotent: fixed ids and ON CONFLICT DO NOTHING, so restarts do not duplicate rows."""
        data = json.loads(await asyncio.to_thread(path.read_text, encoding="utf-8"))
        for tenant in data["tenants"]:
            ctx = TenantContext(tenant["id"], "platform-seed", "admin", "seed", self.settings.policy_version)
            async with self.tenant_session(ctx) as repo:
                await repo.ensure_tenant(tenant["display_name"])
                for resource in tenant["resources"]:
                    await repo.create_resource_if_absent(resource)
                for flag_key, enabled in tenant.get("flag_overrides", {}).items():
                    await repo.set_flag_override(flag_key, bool(enabled), "platform-seed")
                await repo.add_audit(build_event(ctx, "tenant.seed", "tenant", tenant["id"], "allow",
                                                 detail={"resources": len(tenant["resources"])}))

    async def stop(self) -> None:
        await self.engine.dispose()
        self.telemetry.shutdown()
