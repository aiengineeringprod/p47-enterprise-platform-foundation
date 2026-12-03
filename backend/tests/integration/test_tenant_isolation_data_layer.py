"""Cross-tenant isolation enforced in the data layer: the repository and PostgreSQL row-level security."""

import pytest
from sqlalchemy import text

from app.services.audit import build_event
from app.services.tenancy import TenantRepository, tenant_session
from tests.support import ctx

pytestmark = pytest.mark.db

ACME_RESOURCE = "6f1c2a0e-6d1c-4e8a-9a3b-2c1f0b7d1e11"
GLOBEX_RESOURCE = "7a2d3b1f-7e2d-4f9b-8b4c-3d2e1c8e2f21"


@pytest.fixture
async def seeded(app):
    """The app lifespan has applied the schema and seeded every fixture tenant."""
    return app.state.sdk


async def test_list_returns_only_the_bound_tenants_resources(seeded):
    async with tenant_session(seeded.sessionmaker, ctx("acme")) as repo:
        rows = await repo.list_resources()
    assert rows and all(r["tenant_id"] == "acme" for r in rows)
    assert GLOBEX_RESOURCE not in {str(r["id"]) for r in rows}


async def test_reading_another_tenants_resource_id_returns_nothing(seeded):
    async with tenant_session(seeded.sessionmaker, ctx("acme")) as repo:
        assert await repo.get_resource(GLOBEX_RESOURCE) is None
    async with tenant_session(seeded.sessionmaker, ctx("globex")) as repo:
        assert (await repo.get_resource(GLOBEX_RESOURCE))["name"] == "Lab scheduler"


async def test_update_and_delete_of_another_tenants_row_affect_nothing(seeded):
    async with tenant_session(seeded.sessionmaker, ctx("acme")) as repo:
        assert await repo.rename_resource(GLOBEX_RESOURCE, "hijacked") is False
        assert await repo.delete_resource(GLOBEX_RESOURCE) is False
    async with tenant_session(seeded.sessionmaker, ctx("globex")) as repo:
        assert (await repo.get_resource(GLOBEX_RESOURCE))["name"] == "Lab scheduler"


async def test_created_rows_take_the_tenant_from_context_only(seeded):
    async with tenant_session(seeded.sessionmaker, ctx("initech")) as repo:
        row = await repo.create_resource("service", "Probe", {})
    assert row["tenant_id"] == "initech"


async def test_audit_event_for_another_tenant_is_refused_by_the_repository(seeded):
    forged = build_event(ctx("globex"), "resource.create", "resource", "x", "allow")
    async with tenant_session(seeded.sessionmaker, ctx("acme")) as repo:
        with pytest.raises(PermissionError):
            await repo.add_audit(forged)


async def test_audit_listing_is_scoped_to_the_tenant(seeded):
    async with tenant_session(seeded.sessionmaker, ctx("acme")) as repo:
        await repo.add_audit(build_event(ctx("acme"), "probe.scope", "x", "y", "allow"))
    async with tenant_session(seeded.sessionmaker, ctx("globex")) as repo:
        rows = await repo.list_audit(limit=200)
    assert all(r["tenant_id"] == "globex" for r in rows)


async def test_row_level_security_hides_every_row_from_an_unbound_session(engine, app):
    async with engine.connect() as conn:
        trans = await conn.begin()
        count = (await conn.execute(text("SELECT count(*) FROM resources"))).scalar_one()
        await trans.rollback()
    assert count == 0  # FORCE RLS applies to the owner too; no tenant bound means no rows


async def test_row_level_security_refuses_an_insert_for_another_tenant(engine, app):
    async with engine.connect() as conn:
        trans = await conn.begin()
        await conn.execute(text("SELECT set_config('app.tenant_id', 'globex', true)"))
        with pytest.raises(Exception) as refused:
            await conn.execute(text(
                "INSERT INTO resources (id, tenant_id, kind, name, labels) "
                "VALUES (gen_random_uuid(), 'acme', 'service', 'smuggled', '{}'::jsonb)"
            ))
        await trans.rollback()
    assert "row-level security" in str(refused.value)


def test_repository_cannot_be_built_without_a_tenant_context():
    with pytest.raises(TypeError):
        TenantRepository(session=None, ctx=None)  # type: ignore[arg-type]
