"""Tenant-scoped data access. This is the only way application code reaches tenant data.

Two independent enforcement points:
1. The repository. Every query carries WHERE tenant_id = <context tenant>, and tenant_id on writes
   comes from the context, never from request input. The repository cannot be built without a
   TenantContext.
2. PostgreSQL row-level security (schema.sql, FORCE mode). tenant_session() binds app.tenant_id with
   set_config inside the transaction, so the database applies the same rule even to the table owner.
   A session that never binds the tenant sees no rows.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db import audit_events, flag_overrides, idempotency_records, resources, tenants


@dataclass(frozen=True)
class TenantContext:
    tenant_id: str
    caller: str
    role: str
    request_id: str
    policy_version: str


class TenantRepository:
    def __init__(self, session: AsyncSession, ctx: TenantContext) -> None:
        if not isinstance(ctx, TenantContext) or not ctx.tenant_id:
            raise TypeError("a repository needs a TenantContext with a tenant_id")
        self._session = session
        self._ctx = ctx

    @property
    def tenant_id(self) -> str:
        return self._ctx.tenant_id

    async def bind(self) -> None:
        await self._session.execute(
            text("SELECT set_config('app.tenant_id', :tenant, true)"), {"tenant": self._ctx.tenant_id}
        )

    # -- tenant -------------------------------------------------------------
    async def get_tenant(self) -> dict[str, Any] | None:
        row = (await self._session.execute(
            select(tenants).where(tenants.c.id == self.tenant_id)
        )).mappings().first()
        return dict(row) if row else None

    async def ensure_tenant(self, display_name: str) -> None:
        await self._session.execute(text(
            "INSERT INTO tenants (id, display_name) VALUES (:id, :name) ON CONFLICT (id) DO NOTHING"
        ), {"id": self.tenant_id, "name": display_name})

    # -- resources ----------------------------------------------------------
    async def list_resources(self, limit: int = 100) -> list[dict[str, Any]]:
        rows = (await self._session.execute(
            select(resources)
            .where(resources.c.tenant_id == self.tenant_id)
            .order_by(resources.c.created_at, resources.c.id)
            .limit(limit)
        )).mappings().all()
        return [dict(row) for row in rows]

    async def get_resource(self, resource_id: str) -> dict[str, Any] | None:
        try:
            uuid.UUID(resource_id)
        except ValueError:
            return None
        row = (await self._session.execute(
            select(resources).where(resources.c.tenant_id == self.tenant_id, resources.c.id == resource_id)
        )).mappings().first()
        return dict(row) if row else None

    async def create_resource(self, kind: str, name: str, labels: dict[str, str], resource_id: str | None = None) -> dict[str, Any]:
        values: dict[str, Any] = {"tenant_id": self.tenant_id, "kind": kind, "name": name, "labels": labels}
        if resource_id:
            values["id"] = resource_id
        row = (await self._session.execute(insert(resources).values(**values).returning(resources))).mappings().one()
        return dict(row)

    async def delete_resource(self, resource_id: str) -> bool:
        try:
            uuid.UUID(resource_id)
        except ValueError:
            return False
        result = await self._session.execute(
            delete(resources).where(resources.c.tenant_id == self.tenant_id, resources.c.id == resource_id)
        )
        return result.rowcount == 1

    async def create_resource_if_absent(self, resource: dict[str, Any]) -> None:
        await self._session.execute(text(
            "INSERT INTO resources (id, tenant_id, kind, name, labels) "
            "VALUES (:id, :tenant, :kind, :name, CAST(:labels AS jsonb)) ON CONFLICT (id) DO NOTHING"
        ), {
            "id": resource["id"], "tenant": self.tenant_id, "kind": resource["kind"],
            "name": resource["name"], "labels": json.dumps(resource.get("labels", {})),
        })

    async def rename_resource(self, resource_id: str, name: str) -> bool:
        result = await self._session.execute(
            update(resources).where(resources.c.tenant_id == self.tenant_id, resources.c.id == resource_id)
            .values(name=name)
        )
        return result.rowcount == 1

    # -- feature flag overrides -------------------------------------------------
    async def flag_override_map(self) -> dict[str, bool]:
        rows = (await self._session.execute(
            select(flag_overrides.c.flag_key, flag_overrides.c.enabled).where(flag_overrides.c.tenant_id == self.tenant_id)
        )).all()
        return {key: bool(enabled) for key, enabled in rows}

    async def set_flag_override(self, flag_key: str, enabled: bool, actor: str) -> None:
        statement = text(
            "INSERT INTO flag_overrides (tenant_id, flag_key, enabled, updated_by, updated_at) "
            "VALUES (:tenant, :key, :enabled, :actor, now()) "
            "ON CONFLICT (tenant_id, flag_key) DO UPDATE SET enabled = EXCLUDED.enabled, "
            "updated_by = EXCLUDED.updated_by, updated_at = now()"
        )
        await self._session.execute(statement, {"tenant": self.tenant_id, "key": flag_key, "enabled": enabled, "actor": actor})

    # -- audit --------------------------------------------------------------
    async def add_audit(self, event: dict[str, Any]) -> None:
        if event["tenant_id"] != self.tenant_id:
            raise PermissionError("audit event tenant does not match the bound tenant")
        await self._session.execute(insert(audit_events).values(**event))

    async def list_audit(self, limit: int = 50, action_prefix: str | None = None) -> list[dict[str, Any]]:
        statement = select(audit_events).where(audit_events.c.tenant_id == self.tenant_id)
        if action_prefix:
            statement = statement.where(audit_events.c.action.startswith(action_prefix))
        rows = (await self._session.execute(
            statement.order_by(audit_events.c.occurred_at.desc(), audit_events.c.request_id).limit(limit)
        )).mappings().all()
        return [dict(row) for row in rows]

    async def count_audit(self) -> int:
        result = await self._session.execute(
            select(text("count(*)")).select_from(audit_events).where(audit_events.c.tenant_id == self.tenant_id)
        )
        return int(result.scalar_one())

    # -- idempotency ----------------------------------------------------------
    async def get_idempotent(self, idem_key: str) -> dict[str, Any] | None:
        row = (await self._session.execute(
            select(idempotency_records).where(
                idempotency_records.c.tenant_id == self.tenant_id, idempotency_records.c.idem_key == idem_key
            )
        )).mappings().first()
        return dict(row) if row else None

    async def put_idempotent(self, idem_key: str, request_hash: str, status_code: int, response: dict[str, Any]) -> None:
        await self._session.execute(insert(idempotency_records).values(
            tenant_id=self.tenant_id, idem_key=idem_key, request_hash=request_hash,
            status_code=status_code, response=response,
        ))


@asynccontextmanager
async def tenant_session(
    sessionmaker: async_sessionmaker[AsyncSession], ctx: TenantContext
) -> AsyncIterator[TenantRepository]:
    """One transaction, bound to one tenant. Commits on success, rolls back on any exception."""
    async with sessionmaker() as session:
        async with session.begin():
            repo = TenantRepository(session, ctx)
            await repo.bind()
            yield repo
