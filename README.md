# P47 | Enterprise Platform Foundation

A shared platform layer for agent systems: tenant identity, tenant-scoped data access enforced in the database, layered
configuration with environment overlays, feature flags, a structured audit trail, health and readiness, and a
resilience policy with explicit unknown outcomes. A web workspace shows the tenant boundary, the audit trail and the flag
state, and a Knowledge Base teaches the design.

## Run with Docker Compose (primary path)

```bash
python3 backend/scripts/make_env.py          # writes a local .env with fresh keys (never commit it)
docker compose up --build -d
curl -s http://127.0.0.1:8247/health/ready   # the API is ready when this returns "ready": true
open http://127.0.0.1:5247                   # the workspace UI (nginx serves it and proxies /api)
```

Ports: UI `127.0.0.1:5247`, API `127.0.0.1:8247` (Swagger at `/docs`, spec at `/openapi.json`), PostgreSQL internal to Compose.
Tests in containers: `docker compose --profile test run --rm tests` and `docker compose --profile test run --rm ui-tests`.

> **Verification:** fresh fixture-only Compose CI results are kept separately from
> historical native results in [the verification report](docs/verification.md).
> CI presence is not a hosted Actions run or live Azure verification.

New Compose databases bootstrap `p47` as a **non-superuser, non-BYPASSRLS owner**;
the `postgres` administrator uses a separate `POSTGRES_ADMIN_PASSWORD`. The API
receives only the application connection, so forced RLS applies to its owner role.
If `.env` already exists, add a fresh administrator password without regenerating
existing application keys/passwords. Existing volumes retain their previous roles:
back up and migrate credentials/ownership explicitly, or use a new Compose namespace
for a fresh database. Do not delete existing volumes to apply this change.

## Native run (what was verified)

Requirements: Python 3.11+, Node 20+, PostgreSQL 16 or 17 on `127.0.0.1:55471` with a non-superuser owner role `p47`.

```bash
python3 backend/scripts/make_env.py
python3 -m venv .venv && .venv/bin/pip install -e backend "pytest>=8.3" "pytest-asyncio>=0.25" "httpx>=0.28"
.venv/bin/python backend/scripts/run_native.py          # API on 127.0.0.1:8247 (dev overlay, fixtures seeded)

cd frontend && npm ci && npm run build && npm run preview   # UI on 127.0.0.1:5247, proxies /api to 8247
```

## Screenshots

Current fixture Compose browser capture: [tenant switch and cross-tenant refusal](docs/screenshots/container-tenant-boundary.png).
Portable CI generates fresh admin/viewer identities for all three demonstration
tenants when `.env.example` has no configured identities. Explicit identity mappings
are preserved; the actual local `.env` is never read or changed.

| Tenant workspace | Refusal across the boundary |
|---|---|
| ![Tenant workspace](docs/screenshots/tenant-workspace-acme.png) | ![Cross-tenant refusal](docs/screenshots/tenant-workspace-globex-refusal.png) |
| **Audit trail** | **Feature flags** |
| ![Audit trail](docs/screenshots/audit-trail.png) | ![Feature flags](docs/screenshots/feature-flags.png) |
| **Config and health** | **API Explorer** |
| ![Config and health](docs/screenshots/config-health.png) | ![API Explorer](docs/screenshots/api-explorer.png) |
| **Knowledge: About** | **Knowledge: Code Explained** |
| ![About](docs/screenshots/knowledge-about.png) | ![Code explained](docs/screenshots/knowledge-code-explained.png) |
| **Check My Understanding** | **Mobile** |
| ![Quiz](docs/screenshots/check-my-understanding.png) | ![Mobile](docs/screenshots/mobile-tenant-workspace.png) |

More: [tools](docs/screenshots/knowledge-tools.png), [glossary](docs/screenshots/knowledge-glossary.png).

## Architecture

```text
 key ──► identity ──► TenantContext ──► tenant_session (binds app.tenant_id)
                          │                    │
                  role / flag gates     repository (tenant filter) + FORCE RLS
                          │                    │
                    refusal audit ◄──── mutation + audit event, one transaction
```

Full design: `docs/architecture.md`. Threat model: `docs/threat-model.md`. Decisions: `docs/ADR/`.

Key decisions:
- **The tenant comes from the API key only.** Headers and body fields cannot change it (ADR 0001).
- **Isolation is enforced twice:** repository filters plus PostgreSQL row-level security with `FORCE` (ADR 0002).
- **Writes are never retried on timeout.** They report `unknown_remote_outcome` (ADR 0003).
- **`platform_sdk.py`** is the one module other agent projects import. It has no web-framework dependency.

## Configuration

Layers, lowest to highest: code defaults, `backend/config/base.json`, `backend/config/overlays/<PLATFORM_ENV>.json`,
then `PLATFORM_<SECTION>__<KEY>` variables (for example `PLATFORM_LIMITS__REQUEST_DEADLINE_MS=300`). `DATABASE_URL` and
`AUTH_KEYS` come only from the environment. The effective view shows the layer behind every value and redacts secrets.
The prod overlay refuses fixture mode at load time.

Two settings were added for the enterprise foundation:

- **Rate limits** (`rate_limits.tenant` and `rate_limits.caller`, each with `capacity` and `refill_per_second`). Base
  values are 200 and 50 per second for a tenant, 60 and 10 per second for a caller; the prod overlay tightens callers to
  30 and 5 per second. Override with `PLATFORM_RATE_LIMITS__CALLER__CAPACITY=3`, for example.
- **Purposes of use** (`purposes.allowlist`): a map from tenant id to the purposes that tenant may declare. Base values
  are in `backend/config/base.json`. A tenant with no entry is refused all data access.

## Using the API

Every `/api/v1` call sends `X-API-Key`. Resources calls also send `X-Purpose`, one of the values `GET /api/v1/purposes`
returns for the key's tenant:

```bash
KEY=<your key>
curl -s -H "X-API-Key: $KEY" http://127.0.0.1:8247/api/v1/purposes
curl -s -H "X-API-Key: $KEY" -H "X-Purpose: service_operations" http://127.0.0.1:8247/api/v1/resources
curl -s -H "X-API-Key: $KEY" http://127.0.0.1:8247/api/v1/rate-limit      # both buckets, without spending a token
```

- A missing or disallowed purpose returns **422** (`validation_error`) and is audited with reason `purpose_missing` or
  `purpose_not_allowed`.
- An empty bucket returns **429** (`rate_limited`) with a `Retry-After` header in seconds. Health endpoints are not limited.
- Each audit event records the purpose it was made under. `GET /api/v1/audit` returns it for the caller's tenant.

## Tests

```bash
# backend: 134 tests with a database (75 pass and 59 skip without one). Includes rate limiting, purpose of use,
# tenant isolation at the data layer, config precedence and audit completeness
TEST_DATABASE_URL="postgresql+asyncpg://p47:<password>@127.0.0.1:55471/p47_test" \
  .venv/bin/python -m pytest -q backend/tests
# frontend
cd frontend && npm test && npm run typecheck && npm run build
# browser (needs the stack running)
cd frontend && node node_modules/@playwright/test/cli.js test
```

Note: the workspace path contains a colon, which breaks Vitest's jsdom suites on some setups. Running Vitest from a
colon-free copy avoids this. The verification run did that.

## Security

- API keys are compared as SHA-256 digests in constant time. Keys shorter than 24 characters are refused at startup.
- Unknown fields in any request body are a validation error. A tenant or role in a body is never trusted.
- Declared flags only. Undeclared names are refused and the attempt is audited.
- Audit detail redacts secret-named fields at any depth. Config views redact `DATABASE_URL` and `AUTH_KEYS`.
- Every authenticated request spends a token from its tenant and caller buckets. An empty bucket is a 429 with `Retry-After`.
- Resources access needs a declared purpose from the tenant's allowlist. The purpose is recorded on the audit event, and a refused attempt is audited too.
- Fixture endpoints (`/api/v1/fixtures/*`) return 404 unless `fixture_mode` is on. Production refuses fixture mode.
- Body size is limited (413). Errors never include stack traces.
- Local `.env` is git-ignored. No real credential is in this repository.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `AUTH_KEYS is required` at startup | Run `python3 backend/scripts/make_env.py`, or set `AUTH_KEYS` to a JSON object of keys of at least 24 characters. |
| `DATABASE_URL is required` | The database URL is read from the environment only. Use the run scripts or Compose. |
| `ready: false` with `database: failed: ...` | PostgreSQL is not reachable on the URL's host and port. Check `P47_DB_PORT` and that the role is a non-superuser owner. |
| `row-level security` errors from SQL you wrote | A session without `tenant_session` cannot write tenant rows. Use the repository. |
| UI says "The API is not reachable" | The API is not on 8247. Start it, or check the proxy target `P47_API_URL`. |
| Vitest fails with jsdom errors | Run it from a path without a colon. |
| Probe returns 403 | The `dependency_probe` flag is off for that tenant. Turn it on in Feature Flags (admin). |
| Resources return 422 `X-Purpose` | Send `X-Purpose` with a value from `GET /api/v1/purposes`. An empty list means the tenant has no allowed purposes; add them under `purposes.allowlist`. |
| Requests return 429 `rate_limited` | A tenant or caller bucket is empty. Wait the `Retry-After` seconds, or raise the limit under `rate_limits` (or the `PLATFORM_RATE_LIMITS__*` variables). Check `GET /api/v1/rate-limit`. |

## Known limitations and deferred controls

- Fixture identities and local keys only. No real identity provider, Entra authentication, or key rotation.
- Rate limits are token buckets held in memory by one process. Several replicas would each enforce their own, so a shared store is deferred. Failed authentication is not limited.
- Purposes are a per-tenant configured allowlist with an identifier shape. They are not a policy engine or a taxonomy, and the purpose does not replace the role check.
- No hash-chained audit log and no audit export (the `audit_export` flag is a placeholder).
- Tracing is in-process (bounded buffer), not exported to an OTLP collector.
- No LLM or agent orchestration in this slice. The PRD's model-related requirements are out of scope here.
- Compose, nginx and the Azure template were not verified in this environment (see `docs/verification.md`).
- The latency numbers are sequential local measurements, not a load test.

## Documentation

- `docs/architecture.md`, `docs/threat-model.md`, `docs/verification.md`
- `docs/ADR/0001` to `0003`
- `api/openapi.json` (exported from the application code; equal to the live spec)
- `deploy/init.sql` (schema), `deploy/azure/` (template, not validated)

<!-- COMPOSE_CI:START -->
## Portable Compose CI

The [Compose CI workflow](.github/workflows/compose-ci.yml) runs on pull requests,
pushes to `main`/`master`, and manual dispatch. It builds images, executes backend
and frontend tests, starts a fresh fixture stack, and checks readiness, OpenAPI
and Swagger through the UI proxy.
This project also runs Playwright scenarios; install frontend dependencies and Chromium before running locally.

Run the same checks from this project directory:

```bash
python3 .github/scripts/compose_ci.py --project-id p47 --browser
```

CI generates temporary credentials from `.env.example`; it does not read or
overwrite your `.env`. It removes only its own temporary Compose stack and volumes.
Safe summaries, redacted logs and available browser screenshots are written to
`ci-artifacts/` (git-ignored). No Azure credentials or paid model calls are required.

Workflow presence/configuration validation is not a hosted CI success claim,
live Azure verification or production certification.
<!-- COMPOSE_CI:END -->
