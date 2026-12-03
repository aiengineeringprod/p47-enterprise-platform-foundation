# Architecture

## Purpose
P47 is the shared platform foundation that other agent projects build on. It answers four questions before
any agent acts: who is calling, which tenant owns the data, why the data is being touched, and what is switched on.
It also records the evidence, limits how fast any one tenant or caller can drive it, and keeps working when
dependencies fail.

## Components
| Component | Location | Responsibility |
|---|---|---|
| Configuration service | `backend/app/config.py`, `backend/config/` | Layered settings (code, base.json, overlay, PLATFORM_ variables), provenance, secret redaction, validation of limits and the purpose allowlist |
| Identity | `backend/app/services/identity.py` | X-API-Key to tenant, caller and role; constant-time digest comparison |
| Rate limiting | `backend/app/services/rate_limit.py` | Token buckets per tenant and per caller; `Decision` with the refusing scope and Retry-After seconds |
| Purpose of use | `backend/app/services/purpose.py` | Allowlist parsing per tenant and the missing or not-allowed decision for `X-Purpose` |
| Tenancy | `backend/app/services/tenancy.py` | TenantContext, the tenant-scoped repository and `tenant_session` (binds RLS) |
| Feature flags | `backend/app/services/feature_flags.py` | Declared flags, platform defaults, tenant overrides (pure resolution) |
| Audit | `backend/app/services/audit.py` | Structured events (including the purpose), redaction of secret-named fields, outcome vocabulary |
| Health | `backend/app/services/health.py` | Liveness and readiness with a timeout per check |
| Resilience | `backend/app/services/resilience.py` | Total deadline, bounded read retries, single-attempt writes, unknown outcome |
| Telemetry | `backend/app/services/telemetry.py` | OpenTelemetry spans in a bounded buffer; tenant-filtered reads; counters |
| Errors | `backend/app/services/errors.py` | One taxonomy: code, HTTP status and retry flag; optional Retry-After on the error |
| Platform SDK | `backend/app/platform_sdk.py` | The one module other projects import; no web framework dependency |
| HTTP adapter | `backend/app/main.py` | FastAPI routes, auth dependency, rate-limit check, purpose check, transactions, audit writes, error envelope |
| Schema | `backend/app/schema.sql` (copy in `deploy/init.sql`) | Tables (audit events carry `purpose`) and FORCE row-level security policies |
| UI | `frontend/` | Tenant workspace (purpose selector), audit trail (purpose column), flags, config, health and rate-limit state, Knowledge Base, API Explorer, quiz |

## Request path
1. Middleware assigns or accepts an X-Request-ID, rejects bodies over the configured limit, and opens a span.
2. The `principal` dependency maps the key to a tenant, caller and role. A missing or unknown key is a 401. Failed
   authentication does not spend a token.
3. The rate-limit check runs for the authenticated request. An empty tenant or caller bucket is a 429 with a
   `Retry-After` header. Health endpoints are outside this path.
4. The role check runs. A refusal writes a deny audit event in the caller's tenant, then returns 403.
5. On Resources endpoints the purpose check runs: `X-Purpose` must be present and on the tenant's allowlist. A
   missing or disallowed value writes a deny audit event and returns 422.
6. Where relevant, the feature-flag gate runs before any side effect.
7. The handler opens `tenant_session`, which binds `app.tenant_id` in the transaction.
8. The repository queries carry the tenant filter. Writes take the tenant from the context.
9. The mutation, its audit event (with the purpose) and any data-read event commit in the same transaction.
10. The error envelope carries the code and the request ID on every refusal.

## Rate limiting
Two token buckets are consulted for every authenticated request:

- a **tenant** bucket, shared by every caller of that tenant (`rate_limits.tenant`);
- a **caller** bucket, one per API key inside its tenant (`rate_limits.caller`).

A bucket starts full, holds at most its capacity, and refills at `refill_per_second`. A request passes only when both
buckets hold a whole token, and then both are charged. A refused request charges neither, so a caller held back by
the tenant bucket does not also drain its own. The refusal names the bucket (`tenant` or `caller`) and returns 429
with `Retry-After` set to the whole seconds until one token is back (at least 1). The envelope is the standard
`{error: {code: "rate_limited", message}, request_id}`.

Bucket keys include the tenant, so one tenant's traffic never changes another tenant's state. The caller key is
built from the configured AUTH_KEYS entries, so the number of buckets is bounded by configuration.

Limits come from the same layers as every other setting. Base values are in `base.json`; the prod overlay is tighter
for callers (30 with 5 per second, against 60 with 10 per second). Environment variables such as
`PLATFORM_RATE_LIMITS__CALLER__CAPACITY` override both, and the configuration view records the source of each value.
A zero or negative capacity or refill rate stops startup.

Visibility: `GET /api/v1/rate-limit` returns the caller's own two buckets (available tokens, capacity, refill rate and
retry delay) without spending a token. `GET /api/v1/ops/metrics` (admin) returns platform-wide counters:
`ratelimit.allowed`, `ratelimit.denied.tenant`, `ratelimit.denied.caller`, and `rate_limit_buckets`. The counters carry
no tenant identifiers. The Config & Health page shows both views.

Refusals from rate limiting are counted but not written to the audit trail. Writing an audit row for every throttled
request would let a flood of requests drive database writes.

## Purpose of use
Every Resources request (list, read, create, rename, delete) declares why it touches tenant data, in the
`X-Purpose` header. The value must be on the allowlist configured for the caller's tenant (`purposes.allowlist`).

- A tenant with no entry, or an empty list, permits no purpose, so its data access is refused (deny by default).
- A missing or blank value is a 422 with reason `purpose_missing`. A value outside the tenant's list, or one that
  does not match the identifier shape, is a 422 with reason `purpose_not_allowed`. Both are audit events with outcome
  `deny`; the attempted value is kept in the event's detail (truncated at 200 characters, as all detail is).
- An accepted value is stored in the `purpose` column of the audit event for the change or read it describes.
  Successful reads and lists are audited (`resource.read`, `resource.list`), so the trail shows what was accessed and
  why.
- `GET /api/v1/purposes` returns the caller's allowlist, so clients and the workspace choose a permitted value.

The header is checked after the role check, so a viewer's write is still a 403. Scope: the Resources endpoints are the
data-access surface. The audit trail, flags, configuration and operations views are operator views and are not
purpose-gated. A purpose is a declared reason, not a proof of authorization: the role and tenant checks still decide
access, and the purpose makes the stated reason visible in the audit trail.

## Tenant isolation
Two independent layers (see ADR 0002). The repository filters every query and cannot write for another
tenant. PostgreSQL FORCE row-level security applies the same rule to the table owner. A session that has not
bound a tenant sees no rows. Tests cover both layers. The rate-limit buckets and the purpose allowlist are also
keyed by tenant: one tenant's traffic or allowlist cannot affect another's.

## Configuration precedence
Lowest to highest: code defaults, `config/base.json`, `config/overlays/<PLATFORM_ENV>.json`, then
`PLATFORM_<SECTION>__<KEY>` variables. `DATABASE_URL` and `AUTH_KEYS` come only from the environment. The prod
overlay refuses fixture mode at load time. Each effective value records its source. Rate limits and the purpose
allowlist are validated at startup; a malformed value stops the service rather than being ignored.

## Feature flags and audit
Flags are declared in configuration. Tenants override only declared flags; undeclared names are refused and
the attempt is audited. Each mutation, each data read and each refusal writes exactly one audit event. Idempotent
replays write a `replayed` event and return the stored response. Audit events carry the actor, role, policy version,
request ID, outcome and purpose.

## Resilience
Reads: one total deadline shared by all attempts, with retries inside it. Exhaustion is `dependency_timeout`
(retryable). Writes: one attempt. A timeout is `unknown_remote_outcome` (not retryable), and it is never
retried silently (ADR 0003).

## Observability
The request span and child spans (`resilience.call`, and others) carry a tenant attribute. The traces endpoint
returns only the caller's tenant spans. Platform counters are global and carry no tenant identifiers, and include
the rate-limit counters described above.

## Deliberate boundaries
- Fixture identities and local PostgreSQL only; no live Azure, identity provider or Entra authentication.
- No LangGraph or LLM provider: this is a platform foundation, and no model call is required by the PRD slice.
- Rate limits are in memory, per process. Several replicas would each enforce their own buckets, so the effective
  limit would multiply by the replica count. A shared store (for example Redis) is deferred.
- Failed authentication is not rate limited. Brute-force protection for keys belongs in front of the service.
- The purpose allowlist is configuration, not a managed policy service. Purposes are not validated against a
  taxonomy beyond their identifier shape.
- No hash-chained audit log or export pipeline (the `audit_export` flag is a placeholder).
