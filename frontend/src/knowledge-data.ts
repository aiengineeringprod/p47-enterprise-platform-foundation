export const glossary: [string, string][] = [
  ["Tenant", "An isolated customer boundary. Every resource, flag override, audit event and idempotency record belongs to exactly one tenant."],
  ["API key", "A secret string sent as X-API-Key. It maps to one tenant, one caller and one role through AUTH_KEYS. The key is never returned after it is issued, except by the fixture endpoint in local mode."],
  ["Principal", "The authenticated identity for one request: tenant, caller and role. It is built from the key entry and nothing else."],
  ["Tenant context", "The object that carries tenant, caller, role, request ID and policy version into the data layer. Repositories cannot be built without one."],
  ["Repository", "The only code path to tenant data. Every query filters by the context's tenant, and writes take the tenant from the context."],
  ["Row-level security", "A PostgreSQL feature that applies a policy to each row. Here the policy compares tenant_id with the transaction's app.tenant_id setting."],
  ["FORCE ROW LEVEL SECURITY", "Applies the row policy to the table owner as well. Without it, the owning role would bypass the policy."],
  ["Feature flag", "A named switch. Defaults come from configuration; a tenant may override a declared flag."],
  ["Declared flag", "A flag that exists in configuration. Setting an undeclared flag is refused, so a typo cannot create a new switch."],
  ["Configuration overlay", "A per-environment JSON file (dev, test, prod) merged over base.json. It changes only what it names."],
  ["Provenance", "The record of which layer supplied each effective configuration value. The config view displays it."],
  ["Audit event", "A structured record of who did what, to which resource, with which outcome, under which policy version."],
  ["Redaction", "Replacing values of secret-named fields with [redacted] before they are stored or returned, at any depth."],
  ["Idempotency key", "A client-supplied key that makes a retried create return the original result instead of creating a duplicate."],
  ["Unknown outcome", "A write whose acknowledgement was lost. The platform reports it and does not retry it blindly."],
  ["Deadline", "The total time a call may take. Retries share the same budget and never extend it."],
  ["Retry budget", "The number of extra attempts allowed for a read. Writes have no retry budget."],
  ["Liveness", "A check that the process answers. It says nothing about dependencies."],
  ["Readiness", "A check that the service can serve: the database answers and the schema is present. It returns 503 when not ready."],
  ["Span", "One timed step of a request, recorded by OpenTelemetry. Spans carry a tenant attribute so they can be filtered."],
  ["Error taxonomy", "The fixed set of error codes (validation, unauthenticated, forbidden, not_found, conflict, dependency_timeout, unknown_remote_outcome and others) with their HTTP status and retry flag."],
];

export const tools: [string, string, string][] = [
  ["FastAPI", "Typed routes, dependency injection for authentication, and generated OpenAPI with summaries and tags. It serves Swagger UI at /docs.", "API"],
  ["Pydantic v2", "Strict request models that forbid unknown fields. A tenant_id or role in a body is a validation error, not an instruction.", "Contracts"],
  ["SQLAlchemy 2 (async) and asyncpg", "Async sessions and Core tables. Every tenant query goes through one repository.", "Data"],
  ["PostgreSQL with row-level security", "The database enforces the tenant policy with FORCE, so the rule holds even for the table owner. Compose uses PostgreSQL 16; this run used 17.", "Isolation"],
  ["Layered configuration (JSON and environment)", "Code defaults, base.json, one overlay per environment, then PLATFORM_ variables. Secrets come from the environment only.", "Configuration"],
  ["OpenTelemetry SDK", "Spans for the request, the policy call and the dependency call, held in a bounded buffer and filtered by tenant.", "Observability"],
  ["React 18, Vite and TypeScript", "The workspace and learning UI. Strict typing and a same-origin proxy to the API.", "UI"],
  ["Vitest and Playwright", "Unit tests for the UI logic and quiz, and browser screenshots and an end-to-end smoke test.", "Testing"],
  ["nginx (Compose)", "Serves the built UI and proxies /api, /health and /docs to the API. Used in Compose; not exercised in this verification run.", "Delivery"],
];

export const trackNames = [
  "Tenant isolation",
  "Configuration overlays",
  "Flags, audit and telemetry",
  "Resilience and health",
];

export type Question = { prompt: string; options: string[]; correct: number; explanation: string };

export const quizzes: Record<string, Question[]> = {
  "Tenant isolation": [
    {
      prompt: "Where does the tenant for a request come from?",
      options: ["The X-Tenant-Id header", "The tenant_id field in the body", "The API key entry matched in AUTH_KEYS", "The first path segment"],
      correct: 2,
      explanation: "The key is the only source of tenant identity. The tenant header is ignored and a body tenant_id is refused as an unknown field.",
    },
    {
      prompt: "Why does a read of another tenant's resource id return 404, not 403?",
      options: ["403 is slower to compute", "It avoids confirming that a foreign id exists, and the attempt is still audited in the caller's tenant", "HTTP forbids 403 for cross-origin calls", "The database cannot return 403"],
      correct: 1,
      explanation: "A 403 would reveal that the id exists elsewhere. The refusal is recorded so the attempt is still visible to the caller's own auditors.",
    },
    {
      prompt: "What does FORCE ROW LEVEL SECURITY add over plain row-level security?",
      options: ["It encrypts rows for each tenant", "It applies the tenant policy even to the table owner", "It makes the table read-only", "It copies rows into a schema per tenant"],
      correct: 1,
      explanation: "Without FORCE, the owner bypasses the policy. With it, the owner is held to the same rule as any other role.",
    },
    {
      prompt: "A database session has not bound app.tenant_id. What does a SELECT on resources return?",
      options: ["Every row, because the owner bypasses policies", "Only rows whose tenant_id is NULL", "No rows, because the policy compares against NULL", "An error when the connection opens"],
      correct: 2,
      explanation: "current_setting with missing_ok returns NULL, and tenant_id = NULL is never true. Deny by default holds at the database too.",
    },
    {
      prompt: "Why do repository writes take tenant_id from the TenantContext instead of a parameter?",
      options: ["Parameters are slower to bind", "A caller cannot name a different tenant for a write", "SQLAlchemy requires it", "It is needed to compute the audit hash"],
      correct: 1,
      explanation: "The write method has no tenant parameter at all, so there is no argument through which a caller could target another tenant.",
    },
    {
      prompt: "A forged audit event for globex is passed to the acme repository. What happens?",
      options: ["It is stored under the forged tenant", "A PermissionError is raised and nothing is written", "It is dropped silently", "It is stored and flagged for review"],
      correct: 1,
      explanation: "add_audit compares the event's tenant with the bound tenant and refuses a mismatch before any SQL runs.",
    },
    {
      prompt: "What does GET /api/v1/tenants return to an acme admin?",
      options: ["Every tenant, so operators can compare", "Only acme's own tenant record", "All tenants with display names hidden", "A 403, because it needs the platform role"],
      correct: 1,
      explanation: "The tenant listing runs inside the caller's tenant session, so the database returns only that tenant's row.",
    },
  ],
  "Configuration overlays": [
    {
      prompt: "What is the precedence order from lowest to highest?",
      options: ["Environment, overlay, base, code", "Code default, base.json, the environment overlay, PLATFORM_ variables", "base.json, code, environment, overlay", "Overlay, base, environment, code"],
      correct: 1,
      explanation: "Each later layer overrides the earlier ones, so a deployment can always win with an environment variable.",
    },
    {
      prompt: "Which key does PLATFORM_LIMITS__REQUEST_DEADLINE_MS=300 set?",
      options: ["LIMITS.REQUEST.DEADLINE", "limits.request_deadline_ms", "request_deadline_ms only", "limits__request__deadline"],
      correct: 1,
      explanation: "Double underscores separate sections, the name is lower-cased, and the value is parsed as JSON when possible.",
    },
    {
      prompt: "Why are DATABASE_URL and AUTH_KEYS read only from the environment?",
      options: ["Environment reads are faster", "So secrets never sit in committed JSON files", "JSON cannot hold strings", "The overlays need them to load"],
      correct: 1,
      explanation: "Committed overlays are reviewed as code. Credentials belong to the deployment, and the config view shows them only as redacted.",
    },
    {
      prompt: "What does provenance let an operator see?",
      options: ["The git commit that changed each file", "The layer that supplied each effective value", "The password hash of each key", "Which tenant last edited the value"],
      correct: 1,
      explanation: "The effective configuration table names the source for every value, so a surprising setting can be traced to its layer.",
    },
    {
      prompt: "The prod overlay is loaded with fixture_mode set to true. What happens?",
      options: ["It starts with a warning", "It is refused at load time", "It starts and fixture endpoints turn themselves off", "It starts only when AUTH_KEYS is empty"],
      correct: 1,
      explanation: "The loader checks the combination and raises a ConfigError. A misconfigured production service never starts in fixture mode.",
    },
    {
      prompt: "Which statement about base.json is correct?",
      options: ["It holds the database password", "It sets defaults that an overlay or environment variable may change", "It is ignored when an overlay exists", "It is read only in production"],
      correct: 1,
      explanation: "base.json is the shared baseline. Overlays and environment variables change only the keys they name.",
    },
    {
      prompt: "Why is a malformed base.json an error instead of being skipped?",
      options: ["Skipping would be slower", "A silent fallback could start the service with unintended defaults", "The JSON parser cannot skip files", "The overlay needs its contents"],
      correct: 1,
      explanation: "Silent fallback hides misconfiguration. Failing loudly names the file so the operator can fix it before traffic arrives.",
    },
  ],
  "Flags, audit and telemetry": [
    {
      prompt: "A tenant admin sets a flag that no configuration declares. What happens?",
      options: ["It is created on the fly", "It is refused with not_found and the refusal is audited", "It is accepted but ignored", "It is stored globally"],
      correct: 1,
      explanation: "Deny by default: a switch must be declared before any tenant can override it, and the attempt is recorded.",
    },
    {
      prompt: "Which source label marks a value that a tenant chose for itself?",
      options: ["platform default", "code default", "tenant override", "environment"],
      correct: 2,
      explanation: "The flags table labels each state as a tenant override or a platform default, so the two are never confused.",
    },
    {
      prompt: "When is the audit row for a mutation written?",
      options: ["After the response is sent", "In the same transaction as the change", "Asynchronously through a queue", "Only when the change fails"],
      correct: 1,
      explanation: "Writing both in one transaction means a change cannot commit without its audit record, and an audit record cannot describe a change that did not happen.",
    },
    {
      prompt: "Which outcome describes a create that replayed an earlier Idempotency-Key?",
      options: ["allow", "replayed", "deny", "error"],
      correct: 1,
      explanation: "The original response is returned and the replay is still audited, so retries are visible without creating duplicates.",
    },
    {
      prompt: "What does redaction do to a field named api_key inside a nested object?",
      options: ["Deletes the whole object", "Replaces the value with [redacted] at any depth", "Hashes it with SHA-256", "Leaves it when the outer key is safe"],
      correct: 1,
      explanation: "Redaction walks the structure recursively, so a secret cannot hide inside a nested detail field.",
    },
    {
      prompt: "Why are recent spans filtered by tenant before they are returned?",
      options: ["To reduce memory", "So one tenant's operator cannot read another tenant's span attributes", "Because OpenTelemetry requires it", "To sort them by duration"],
      correct: 1,
      explanation: "The buffer is shared by the process, so the tenant boundary must be applied at the read as well as the write.",
    },
    {
      prompt: "Why is the dependency_probe flag checked before the probe calls anything?",
      options: ["Flags are cheaper than calls", "A disabled feature must make no call at all, and the refusal is audited", "The probe needs the flag to build its URL", "Only admins can see the probe result"],
      correct: 1,
      explanation: "Feature gates sit in front of side effects. A switched-off capability never reaches its dependency.",
    },
  ],
  "Resilience and health": [
    {
      prompt: "A read times out on every attempt within its deadline. What is reported?",
      options: ["unknown_remote_outcome, not retryable", "dependency_timeout, retryable", "ok, with a warning", "internal_error"],
      correct: 1,
      explanation: "A read is safe to repeat, so the timeout is reported as retryable. The deadline bounds the total time.",
    },
    {
      prompt: "A write times out. Why is it reported as unknown_remote_outcome and not retried?",
      options: ["Writes are never attempted", "The remote side may already have acted, so a retry could duplicate it", "Timeouts on writes are always client errors", "The retry budget is zero for every call"],
      correct: 1,
      explanation: "Without an idempotency guarantee, a blind retry of a write that did succeed would duplicate the side effect. Reconciliation comes first.",
    },
    {
      prompt: "What is the difference between liveness and readiness here?",
      options: ["They are the same check", "Liveness says the process answers; readiness says the database answers and the schema is present", "Readiness restarts the process", "Liveness reads the configuration"],
      correct: 1,
      explanation: "A live process may not be able to serve. Readiness gates traffic on the dependencies it needs.",
    },
    {
      prompt: "Why is each attempt limited to the time left in the total deadline?",
      options: ["To make logs tidier", "So retries cannot stretch total latency beyond the deadline", "Because asyncio requires it", "To avoid sending the request twice"],
      correct: 1,
      explanation: "The budget is shared. Each attempt receives the remaining time, so the sum of attempts never exceeds the deadline.",
    },
    {
      prompt: "When does /health/ready return 503?",
      options: ["Whenever a request has an invalid key", "When any readiness check fails or times out", "Only during the first second after start", "When a tenant has no resources"],
      correct: 1,
      explanation: "A failing or hung check marks the service not ready, so a load balancer stops routing traffic to it.",
    },
    {
      prompt: "A flaky read fails once and then succeeds. What does the probe report?",
      options: ["ok with attempts equal to 2", "dependency_failure with attempts equal to 2", "ok with attempts equal to 1", "unknown_remote_outcome"],
      correct: 0,
      explanation: "The read retried inside its budget and recovered. The same flake on a write would stop after one attempt.",
    },
    {
      prompt: "What does a failing readiness check put in its report?",
      options: ["The full exception message", "The failure class, such as RuntimeError, but not the message", "The database password", "Nothing; it only sets ready to false"],
      correct: 1,
      explanation: "Readiness is often visible to outsiders, so it reports the class of failure and keeps internal messages private.",
    },
  ],
};
