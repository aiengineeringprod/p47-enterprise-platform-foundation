# ADR 0002: Tenant isolation is enforced twice, in the repository and in PostgreSQL

Status: accepted.

Context. An application filter is the usual control, but one forgotten `WHERE` clause leaks data. A
database role with owner privileges bypasses row policies unless the policy is forced.

Decision. Every repository query filters by the context tenant, and writes take the tenant from the
context. Each tenant table also has row-level security with FORCE, and each transaction binds
app.tenant_id with set_config. A session that has not bound the tenant sees no rows.

Consequences. Tests prove both layers: the repository refuses cross-tenant writes and reads, and a raw
unbound session returns zero rows while a cross-tenant insert fails the policy. Superusers bypass row
security even with FORCE, so the application must connect as a non-superuser owner. Seeding also binds
each tenant in turn. Cross-tenant administration would need a separate, audited role, which is deferred.
