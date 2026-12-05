# Verification report

## Current fixture Compose/browser release

Run date: 2026-12-05. Namespace: `ci-p47-efc3996e2174`.
Source SHA-256: `2efd68506be9ffa6470531e6c6cda88dbb42e24d9b7c028a18d8e8fd9d006f55`.
The fingerprint matched before/after verification.

| Check | Result |
|---|---|
| Compose configuration, image builds and readiness | passed |
| Backend tests, including forced-RLS isolation | **134 passed, zero skipped** |
| Frontend tests/build/type check | **16 passed, zero skipped** |
| Chromium browser scenarios | **4 passed, zero skipped** |
| Public readiness, OpenAPI and Swagger | passed; **18 paths** |
| Owned stack and temporary-volume cleanup | passed |

```bash
python3 .github/scripts/compose_ci.py --project-id p47 --browser
```

When example identities are empty, the standalone CI runner generates fresh
admin/viewer identities for Acme, Globex and Initech, matching the documented
development setup. Explicit identity mappings are retained. CI never reads or
overwrites the local `.env`; fixture session discovery remains disabled outside
fixture mode.

Browser scenarios now verify Acme-to-Globex switching and cross-tenant refusal,
audit/flags/config navigation, Knowledge Base menu order, quiz grading and the
live API Explorer. The [working container screenshot](screenshots/container-tenant-boundary.png)
shows the current purpose-aware UI and refusal. The earlier screenshot set remains
historical and was not regenerated wholesale.
[JSON/log evidence](../../../quality/ci-checks/p47-browser-release/results.json)
records the source and successful cleanup.

This was a fixture working-tree run with a fresh non-superuser database owner,
not a clean-checkout reproduction, hosted Actions run or independent acceptance.
Existing volumes/roles were not migrated or deleted. Azure/Entra integrations,
multi-replica limits, load thresholds, immutable audit export and production
sign-off remain open.

## Portable Compose CI campaign

The CI campaign exposed two container-only mismatches: the database owner was a
Docker-created superuser (which bypassed FORCE RLS), and deployment-schema tests
could not see the repository-relative SQL path. Fresh Compose databases now
bootstrap a non-superuser `p47` owner with a separate administrator credential.
Backend/test images preserve the repository layout and include deployment files.
The existing cross-tenant RLS tests remain the regression gate; no assertion is
skipped or weakened. Existing databases and volumes are not modified by this fix.
Current CI reports are retained under the portfolio's `quality/ci-checks/`.

Fresh fixture-mode Compose results: **134 backend tests** (including the existing
FORCE RLS isolation/refusal cases), **16 frontend tests**, image builds, service
readiness, public OpenAPI and Swagger all passed. See the
[CI evidence](../../../quality/ci-checks/20261205T012951Z/results.json).
This campaign did not run P47 browser scenarios, hosted GitHub Actions or live Azure.

## Historical native verification

Environment: macOS (darwin), Python 3.14 venv in a scratch folder, Node 26, and a scratch PostgreSQL 18 cluster on
`127.0.0.1:55591` (TCP only, role `p47` is a non-superuser owner, as the RLS design requires). Docker Compose was **not
run** in this verification (it was held back on purpose, because another process was running compose sweeps against this
project). The earlier Docker check also failed (`docker info` did not respond), so the Compose path is still unverified.
Azure was not reachable. The scratch cluster, venv, frontend copy and the smoke-test server were removed or stopped
at the end of the run.

## Results
| Check | Command (summary) | Result |
|---|---|---|
| Backend, all tests | `pytest -q` with `TEST_DATABASE_URL` naming `p47_test` | 134 passed (74 unit, 48 integration, 12 adversarial, as collected) |
| Backend, without a database | `pytest -q` with no DB URL | 75 passed, 59 DB-backed skipped |
| Backend lint | `ruff check app tests` | All checks passed |
| Live server smoke | `uvicorn app.main:create_app` on `127.0.0.1:55601` (scratch database, caller limit 3, refill 0.01/s), `curl` | Missing purpose: 422 `validation_error`. Declared purpose: 200. Fourth call: 429 `rate_limited`, `Retry-After: 95`, `X-Request-ID` echoed. `/health/live` 200 while throttled. Metrics: `ratelimit.allowed`, `ratelimit.denied.caller`. Audit: `resource.list` allow with purpose `service_operations`, and `resource.list` deny `purpose_missing` |
| OpenAPI | `scripts/export_openapi.py` writes `api/openapi.json` | 18 paths, 21 operations (was 16 and 19) |
| Frontend types | `npm run typecheck` (scratch copy, colon-free path) | Pass |
| Frontend unit | `vitest run` (scratch copy) | 16 passed in 3 files (14 before, plus 2 for the rate-limit display) |
| Frontend build | `npm run build` (scratch copy) | Pass |

Latency was not re-measured in this change. The earlier figures in this document no longer describe the current code.

## Acceptance criteria to tests
| PRD criterion (section 12) | Evidence |
|---|---|
| Setup and execution from documented commands | Native run performed earlier, from the README's steps. Compose not run. Clean-checkout run not repeated. |
| API contracts and configuration versioned | `api/openapi.json` regenerated from the code; `policy_version` in every audit event and the session view; `deploy/init.sql` equals `app/schema.sql` (`test_deploy_init_sql_is_an_identical_copy`); overlay precedence, including `rate_limits` and `purposes`, in `tests/unit/test_rate_limit.py` and `tests/unit/test_purpose.py` |
| At least 10 positive, negative and boundary tests | Boundaries: `test_resource_create_boundaries_are_enforced`, `test_bucket_specs_must_allow_one_request_and_a_positive_refill`, `test_a_blank_purpose_counts_as_missing`, a 200-character purpose. Negatives: viewer create, undeclared flag, bad keys, injection-shaped ids, disallowed purposes, empty bucket. Dozens more in the suites below |
| Authorization and tenant isolation tests pass | `tests/integration/test_tenant_isolation_data_layer.py` (repository and RLS), `tests/integration/test_api.py` (cross-tenant read, flag scope), `tests/adversarial/test_adversarial.py` (header spoofing, body tenant, escalation), `tests/integration/test_rate_limit_and_purpose_api.py` (per-tenant allowlist, tenant bucket isolation) |
| Timeout, retry and unknown-outcome demonstrated | `test_read_timeout_is_bounded_by_the_total_deadline`, `test_write_timeout_is_unknown_outcome_and_is_never_retried`, `test_dependency_policy_outcomes` (six cases through the live route) |
| Traces and operational metrics queryable | `test_metrics_and_traces_are_operator_only_and_tenant_filtered`; `test_rate_limit_state_is_visible_to_the_caller_and_denials_are_counted_without_identifiers`; `test_recent_spans_are_filtered_to_the_requesting_tenant`; `test_span_buffer_is_bounded` |
| README has architecture, local run, test, security and troubleshooting | `README.md` (including "Using the API" and the 422 and 429 troubleshooting rows), `docs/architecture.md`, `docs/threat-model.md` |
| Known limitations documented | README "Known limitations" and the "Not verified" section below |

## Gap closures: rate limiting and purpose of use
| Requirement | Evidence |
|---|---|
| Per-tenant and per-caller token bucket; limits from config overlays | `services/rate_limit.py`; `rate_limits` in `config/base.json`, prod overlay caller limit 30 and 5/s; `test_limits_come_from_base_then_overlay_then_environment_with_provenance` |
| Bucket refills and drains | `test_a_new_bucket_starts_full_and_each_take_drains_one_token`, `test_a_bucket_refills_at_its_rate_and_never_holds_more_than_its_capacity`, `test_a_refill_restores_access_after_the_retry_window` |
| Tenant isolation of the limit | `test_the_tenant_bucket_is_shared_by_its_callers_and_isolated_from_other_tenants` (unit and API), `test_a_caller_bucket_is_scoped_to_its_tenant_so_equal_names_do_not_collide` |
| 429 with Retry-After and the standard envelope | `test_an_empty_caller_bucket_returns_429_with_retry_after_and_the_error_envelope`; `test_health_endpoints_are_never_rate_limited`; live smoke above |
| Limit state in the UI and metrics | `GET /api/v1/rate-limit` (Config & Health card), `GET /api/v1/ops/metrics` (`ratelimit.*` counters, `rate_limit_buckets`); `test_rate_limit_state_is_visible_...` |
| `purpose` required on data access; validated per tenant; 422 | `test_every_resources_operation_refuses_a_missing_purpose_with_422_and_audits_each_refusal`; `test_a_purpose_outside_the_tenants_allowlist_is_refused_and_the_attempt_is_audited`; `test_the_allowlist_is_per_tenant`; `test_a_tenant_whose_allowlist_is_emptied_by_configuration_cannot_reach_its_data` |
| Purpose appears in the audit record | `test_the_purpose_is_recorded_on_the_audit_event_of_each_data_access`; `test_every_resources_operation...` (refusal events carry `purpose_missing`) |

## Functional requirements (PRD section 5)
| Requirement | Coverage |
|---|---|
| 1. Validated request with tenant, caller, purpose and correlation | Identity from the key; `X-Request-ID` correlation; strict models; `X-Purpose` on Resources requests, validated against the tenant allowlist |
| 2. Versioned contracts | OpenAPI export, `policy_version`, error envelope |
| 3. Validate proposals before use | Strict contracts (`extra="forbid"`), constraints tested in `test_audit_contracts.py` |
| 4. Deadlines, budgets, retries, cancellation | `resilience.py` tests; `asyncio.wait_for` cancels the attempt; request budgets are token buckets (`rate_limit.py`) |
| 5. Persist state for idempotency and audit | `idempotency_records` and `audit_events` (with `purpose`) tests |
| 6. Structured results and error codes | Error envelope tests; probe result with code, retryable and next step; `rate_limited` with Retry-After |
| 7. Health, readiness and metrics | Health tests; `/api/v1/ops/metrics` with rate-limit counters |
| 8. Deterministic fixtures | `backend/fixtures/tenants.json` with fixed ids; `dependency` behaviours `ok`, `slow`, `flaky`, `fail` |

## Not verified during the historical native run
- Docker Compose: `docker compose config`, `docker compose up --build -d` and the nginx-served UI were **not run**.
- The browser end-to-end suite (Playwright) was **not run** against this change. The screenshots in `docs/screenshots/` were **not regenerated**, so they show the UI before the purpose selector, the purpose column and the rate-limit card.
- The UI was typechecked and built, and its logic tests pass. The rendered page was not exercised in a browser.
- Live Azure: no Container Apps, PostgreSQL Flexible Server, Entra authentication, or `az bicep build`.
- PostgreSQL 16 specifically: the tests ran on PostgreSQL 18 (scratch cluster); the compose file uses 16.
- Load testing under concurrency; rate-limit behaviour under many concurrent callers was not measured.
- Rate limits across several replicas: buckets are per process, so the effective limit would multiply. Not tested because only one process was run.
- Whether a declared purpose matches the real reason for access. The check is an allowlist, not an intent check.
- A hash-chained audit log, audit export, and a clean-checkout install from an empty folder.
