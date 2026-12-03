# Threat model (STRIDE)

Scope: the platform API, its PostgreSQL database and the UI proxy. Assets: tenant data, audit records, API keys and
configuration. Trust boundary: the API key holder is authenticated but not trusted with other tenants' data.

| Threat | Example | Control | Residual risk |
|---|---|---|---|
| Spoofing | Forged or wrong API key | Constant-time SHA-256 digest match against AUTH_KEYS; unknown keys return 401 | Key theft is out of scope; rotation is manual |
| Spoofing | Tenant claimed in a header or body | Tenant from the key only; extra body fields refused; `X-Tenant-Id` ignored | None known |
| Tampering | Write to another tenant's row | Repository filter, FORCE RLS with WITH CHECK, PermissionError on foreign audit events | Owner bypass only if the app connects as superuser (documented) |
| Tampering | Overriding a flag that is not declared | Declared-flag check, audited refusal | None known |
| Repudiation | Action without a record | One audit event per mutation, data read and refusal, in the same transaction, with actor, policy version, request ID and purpose | No hash chain yet; the database owner could edit rows; the purpose is the caller's declaration, not verified |
| Information disclosure | Reading another tenant's resource | Filtered query returns nothing; 404 rather than 403 | Id enumeration is possible but yields only not_found |
| Misuse of data access | Reading tenant data for an unrelated reason | X-Purpose required on every Resources request and checked against the tenant's allowlist (422); refusals audited | The declared purpose is not verified against intent; a permitted purpose is accepted as stated |
| Information disclosure | Secrets in config view or logs | Config redacts secrets; audit detail redacts secret-named keys at any depth | Field-name heuristic; unnamed secrets would pass |
| Information disclosure | Another tenant's spans | Traces filtered by tenant attribute | Shared process memory; not isolated per process |
| Denial of service | Oversized body or flood | Body-size limit (413); per-tenant and per-caller token buckets return 429 with Retry-After; bounded span buffer | Buckets are in memory per process; failed authentication is not limited |
| Denial of service | Slow downstream | Deadlines; reads bounded; writes fail fast as unknown outcome | Latency budget is per process, not global |
| Elevation of privilege | Viewer performs an admin action | Role check before any side effect; refusal audited | Role model is two-level only |
| Elevation of privilege | A tenant names another tenant's purpose to reach its data | Allowlist is per tenant; the tenant comes from the key, so another tenant's list does not apply | Allowlists are configuration, not a managed policy |
| Elevation of privilege | Fixture endpoints in production | Fixture routes return 404 unless fixture_mode; prod overlay refuses fixture_mode | Misconfigured environment variable is caught at load time only |

Untrusted content: tool metadata and model output are not part of this slice. Human intervention: a tenant
admin can disable a flag; reconciliation of unknown outcomes is manual, by reading the resource.
