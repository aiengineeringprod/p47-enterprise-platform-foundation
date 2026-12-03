"""FastAPI adapter over the platform SDK.

Request path: request ID and body-size middleware -> API key authentication (tenant from the key only)
-> role check -> feature-flag gate where relevant -> tenant-bound transaction -> audit event in the same
transaction as the change. Every refusal is an error envelope with a taxonomy code.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

from app.config import Settings, load_config
from app.contracts import (
    IDEM_PATTERN,
    AuditEventView,
    BucketView,
    ConfigItemView,
    ConfigView,
    ErrorEnvelope,
    FixtureSession,
    FlagUpdate,
    FlagView,
    ProbeRequest,
    ProbeResult,
    PurposesView,
    RateLimitView,
    ReadyView,
    ResourceCreate,
    ResourceUpdate,
    ResourceView,
    SessionRequest,
    SessionView,
    TenantView,
)
from app.platform_sdk import PlatformSDK
from app.services.audit import build_event
from app.services.errors import TAXONOMY, PlatformError
from app.services.feature_flags import check_declared, is_enabled
from app.services.identity import Principal, require_role
from app.services.purpose import refusal_reason
from app.services.tenancy import TenantContext

APP_DIR = Path(__file__).resolve().parent
CODE_MODULES: dict[str, str] = {
    "config": "config.py",
    "identity": "services/identity.py",
    "tenancy": "services/tenancy.py",
    "feature_flags": "services/feature_flags.py",
    "audit": "services/audit.py",
    "rate_limit": "services/rate_limit.py",
    "purpose": "services/purpose.py",
    "resilience": "services/resilience.py",
    "health": "services/health.py",
    "telemetry": "services/telemetry.py",
    "errors": "services/errors.py",
    "platform_sdk": "platform_sdk.py",
    "main": "main.py",
    "schema": "schema.sql",
}
PURPOSE_HEADER = "X-Purpose"
PURPOSE_DESCRIPTION = ("Purpose of use for this data access. Required on every Resources request and must be on the "
                       "tenant's allowlist (see GET /api/v1/purposes). Recorded in the audit event.")
TAGS = [
    {"name": "Session", "description": "Identity context of the caller. The tenant comes from the API key only. "
                                       "Lists the purposes of use the tenant may declare."},
    {"name": "Resources", "description": "Tenant-scoped resources. Each request declares an X-Purpose. Cross-tenant access "
                                        "returns not_found and is audited."},
    {"name": "Feature Flags", "description": "Global defaults from configuration with per-tenant overrides."},
    {"name": "Audit", "description": "The tenant's audit trail. Every mutation and refusal appears here."},
    {"name": "Configuration", "description": "Effective configuration with the layer each value came from."},
    {"name": "Resilience", "description": "Dependency probe that demonstrates deadlines, retries and unknown outcomes."},
    {"name": "Operations", "description": "Health, readiness, platform counters, rate-limit state and tenant-filtered traces."},
    {"name": "Knowledge", "description": "Allowlisted source for the learning UI."},
    {"name": "Fixtures", "description": "Fixture mode only (local demonstration). Returns 404 when disabled."},
]


def _error(request: Request, code: str, message: str, status: int | None = None,
           retry_after: int | None = None) -> JSONResponse:
    body = ErrorEnvelope(error={"code": code, "message": message}, request_id=_request_id(request)).model_dump()
    headers = {"Retry-After": str(retry_after)} if retry_after else None
    return JSONResponse(body, status_code=status or TAXONOMY[code][0], headers=headers)


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "") or ""


def create_app(settings: Settings | None = None, engine: Any | None = None) -> FastAPI:
    settings = settings or load_config().settings
    sdk = PlatformSDK.create(settings, engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await sdk.start()
        yield
        await sdk.stop()

    app = FastAPI(
        title="P47 Enterprise Platform Foundation API",
        version=settings.service_version,
        summary="Tenant identity, tenant-scoped data, configuration overlays, feature flags, audit and health.",
        description=(
            "Every /api/v1 request authenticates with an X-API-Key header. The key maps to a tenant, caller and role; "
            "no request field can change the tenant. Authenticated requests pass a per-tenant and per-caller token bucket; "
            "an empty bucket returns 429 with Retry-After. Resources requests also require an X-Purpose header from the "
            "tenant's allowlist; a missing or disallowed purpose is a 422. Mutations, data reads and refusals write an audit "
            "event in the same transaction. Error bodies use {error: {code, message}, request_id}. Fixture endpoints exist "
            "only when fixture_mode is on."
        ),
        openapi_tags=TAGS,
        lifespan=lifespan,
    )
    app.state.sdk = sdk
    app.state.settings = settings

    @app.middleware("http")
    async def request_envelope(request: Request, call_next):
        incoming = request.headers.get("X-Request-ID", "")
        request.state.request_id = incoming if re.fullmatch(r"[A-Za-z0-9._-]{1,64}", incoming) else uuid.uuid4().hex
        request.state.tenant_id = None
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > settings.max_body_bytes:
            sdk.telemetry.count("http.payload_too_large")
            response = _error(request, "payload_too_large", f"bodies are limited to {settings.max_body_bytes} bytes")
            response.headers["X-Request-ID"] = request.state.request_id
            return response
        async with sdk.span("http.request", http_method=request.method, http_route=request.url.path) as span:
            response: Response = await call_next(request)
            if request.state.tenant_id:
                span.set_attribute("platform.tenant_id", request.state.tenant_id)
            span.set_attribute("http.status_code", response.status_code)
        sdk.telemetry.count(f"http.{response.status_code // 100}xx")
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(PlatformError)
    async def platform_error(request: Request, exc: PlatformError):
        return _error(request, exc.code, exc.message, exc.status, exc.retry_after)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        fields = ", ".join(".".join(str(part) for part in err["loc"][1:]) or "body" for err in exc.errors())
        return _error(request, "validation_error", f"invalid request: {fields}")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        code = "not_found" if exc.status_code == 404 else "validation_error"
        return _error(request, code, str(exc.detail) if exc.status_code == 404 else "request not allowed", exc.status_code)

    @app.exception_handler(Exception)
    async def internal(request: Request, exc: Exception):
        sdk.telemetry.count("internal.errors")
        return _error(request, "internal_error", "an internal error occurred")

    # -- dependencies -------------------------------------------------------------
    def principal_dep(request: Request, x_api_key: str | None = Header(default=None, alias="X-API-Key",
                                                                        description="Identity key from AUTH_KEYS.")) -> Principal:
        principal = sdk.identity.authenticate(x_api_key)
        request.state.tenant_id = principal.tenant_id
        decision = sdk.rate_limiter.check(principal.tenant_id, principal.caller)
        if not decision.allowed:
            sdk.telemetry.count(f"ratelimit.denied.{decision.scope}")
            raise PlatformError("rate_limited", f"rate limit reached for this {decision.scope}; retry in {decision.retry_after} seconds",
                                retry_after=decision.retry_after)
        sdk.telemetry.count("ratelimit.allowed")
        return principal

    Caller = Depends(principal_dep)

    def ctx_for(request: Request, principal: Principal) -> TenantContext:
        return sdk.context(principal, _request_id(request))

    async def authorize(request: Request, principal: Principal, role: str, action: str, resource_type: str,
                        resource_id: str) -> TenantContext:
        ctx = ctx_for(request, principal)
        try:
            require_role(principal, role)
        except PlatformError:
            await sdk.record_denial(ctx, action, resource_type, resource_id, "role_insufficient", {"needs": role})
            raise
        return ctx

    async def data_purpose(ctx: TenantContext, principal: Principal, action: str, resource_type: str,
                           resource_id: str, declared: str | None) -> str:
        """Refuse a data access without an allowed purpose of use; return the purpose to record in the audit event."""
        reason = refusal_reason(settings.purpose_allowlist, principal.tenant_id, declared)
        if reason is None:
            return (declared or "").strip()
        await sdk.record_denial(ctx, action, resource_type, resource_id, reason, {"purpose": (declared or "").strip()})
        message = (f"the {PURPOSE_HEADER} header is required on data-access requests" if reason == "purpose_missing"
                   else "that purpose of use is not on the allowlist for your tenant")
        raise PlatformError("validation_error", message)

    def require_fixture_mode() -> None:
        if not settings.fixture_mode:
            raise PlatformError("not_found", "fixture endpoints are disabled in this environment")

    # -- operations -------------------------------------------------------------
    @app.get("/health/live", tags=["Operations"], summary="Liveness: the process answers")
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["Operations"], summary="Readiness: database reachable and schema applied",
             response_model=ReadyView)
    async def ready() -> JSONResponse:
        report = await sdk.readiness()
        body = ReadyView(ready=report.ready, checks=report.checks, environment=settings.env,
                         version=settings.service_version).model_dump()
        return JSONResponse(body, status_code=200 if report.ready else 503)

    @app.get("/api/v1/ops/metrics", tags=["Operations"], summary="Platform counters and rate-limit totals (admin)",
             description=("Counts by class, including ratelimit.allowed and ratelimit.denied.<tenant|caller>. Counters are "
                          "platform-wide and carry no tenant identifiers. rate_limit_buckets is the number of live buckets."))
    async def metrics(request: Request, principal: Principal = Caller) -> dict[str, Any]:
        await authorize(request, principal, "admin", "ops.metrics", "platform", "-")
        return {"scope": "platform-wide counts without tenant identifiers", "counters": sdk.telemetry.metrics(),
                "rate_limit_buckets": sdk.rate_limiter.bucket_count()}

    @app.get("/api/v1/ops/traces", tags=["Operations"], summary="Recent spans for the caller's tenant (admin)")
    async def traces(request: Request, limit: int = Query(default=20, ge=1, le=100),
                     principal: Principal = Caller) -> dict[str, Any]:
        await authorize(request, principal, "admin", "ops.traces", "platform", "-")
        return {"tenant_id": principal.tenant_id, "spans": sdk.telemetry.recent_spans(principal.tenant_id, limit)}

    @app.get("/api/v1/rate-limit", tags=["Operations"], summary="Rate-limit state for the caller's tenant and caller",
             response_model=RateLimitView,
             description=("Both buckets as they stand after this request, without spending a token. An empty bucket "
                          "makes the next request return 429 with Retry-After in seconds."))
    async def rate_limit_state(principal: Principal = Caller) -> RateLimitView:
        snapshot = sdk.rate_limiter.snapshot(principal.tenant_id, principal.caller)
        return RateLimitView(tenant=BucketView(**snapshot["tenant"]), caller=BucketView(**snapshot["caller"]))

    # -- session ------------------------------------------------------------------
    @app.get("/api/v1/session", tags=["Session"], summary="The identity context for this API key",
             response_model=SessionView)
    async def session(request: Request, principal: Principal = Caller) -> SessionView:
        ctx = ctx_for(request, principal)
        return SessionView(tenant_id=ctx.tenant_id, caller=ctx.caller, role=ctx.role,
                           policy_version=ctx.policy_version, request_id=ctx.request_id)

    @app.get("/api/v1/tenants", tags=["Session"], summary="Tenants visible to the caller (its own only)",
             response_model=list[TenantView])
    async def tenants(request: Request, principal: Principal = Caller) -> list[TenantView]:
        ctx = ctx_for(request, principal)
        async with sdk.tenant_session(ctx) as repo:
            row = await repo.get_tenant()
        return [TenantView(id=row["id"], display_name=row["display_name"], created_at=row["created_at"])] if row else []

    @app.get("/api/v1/purposes", tags=["Session"], summary="Purposes of use allowed for the caller's tenant",
             response_model=PurposesView,
             description="Send one of these values in the X-Purpose header on Resources requests. A tenant with no "
                         "entry gets an empty list, so its data access is refused.")
    async def purposes(principal: Principal = Caller) -> PurposesView:
        return PurposesView(tenant_id=principal.tenant_id,
                            purposes=list(settings.purpose_allowlist.get(principal.tenant_id, ())))

    # -- resources ------------------------------------------------------------------
    @app.get("/api/v1/resources", tags=["Resources"], summary="List the caller's resources (purpose of use required)",
             response_model=list[ResourceView],
             responses={422: {"model": ErrorEnvelope, "description": "X-Purpose missing or not on the tenant's allowlist"}})
    async def list_resources(request: Request, principal: Principal = Caller,
                             x_purpose: str | None = Header(default=None, alias=PURPOSE_HEADER,
                                                            description=PURPOSE_DESCRIPTION)) -> list[ResourceView]:
        ctx = ctx_for(request, principal)
        purpose = await data_purpose(ctx, principal, "resource.list", "resource", "-", x_purpose)
        async with sdk.tenant_session(ctx) as repo:
            rows = await repo.list_resources()
            await repo.add_audit(build_event(ctx, "resource.list", "resource", "-", "allow",
                                             detail={"count": len(rows)}, purpose=purpose))
        return [ResourceView(**row) for row in rows]

    @app.post("/api/v1/resources", tags=["Resources"], status_code=201, response_model=ResourceView,
              summary="Create a resource (admin); Idempotency-Key makes retries safe; purpose of use required",
              responses={409: {"model": ErrorEnvelope, "description": "Idempotency key reused with a different body"},
                         422: {"model": ErrorEnvelope, "description": "X-Purpose missing or not on the tenant's allowlist"}})
    async def create_resource(
        body: ResourceCreate, request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key",
                                             description="8 to 128 characters from A-Z a-z 0-9 . _ -"),
        principal: Principal = Caller,
        x_purpose: str | None = Header(default=None, alias=PURPOSE_HEADER, description=PURPOSE_DESCRIPTION),
    ) -> Response:
        ctx = await authorize(request, principal, "admin", "resource.create", "resource", "-")
        purpose = await data_purpose(ctx, principal, "resource.create", "resource", "-", x_purpose)
        if idempotency_key is not None and not IDEM_PATTERN.fullmatch(idempotency_key):
            raise PlatformError("validation_error", "Idempotency-Key must be 8 to 128 safe characters")
        request_hash = hashlib.sha256(json.dumps(body.model_dump(), sort_keys=True).encode()).hexdigest()
        conflict = False
        async with sdk.tenant_session(ctx) as repo:
            if idempotency_key:
                prior = await repo.get_idempotent(idempotency_key)
                if prior is not None:
                    if prior["request_hash"] != request_hash:
                        await repo.add_audit(build_event(ctx, "resource.create", "resource", "-", "deny",
                                                         "idempotency_key_reused", purpose=purpose))
                        conflict = True
                    else:
                        await repo.add_audit(build_event(ctx, "resource.create", "resource", "-", "replayed",
                                                         "idempotent_replay", purpose=purpose))
                        return JSONResponse(prior["response"], status_code=prior["status_code"])
            if not conflict:
                row = await repo.create_resource(body.kind, body.name, body.labels)
                view = ResourceView(**row).model_dump(mode="json")
                await repo.add_audit(build_event(ctx, "resource.create", "resource", str(row["id"]), "allow",
                                                 detail={"kind": body.kind, "name": body.name}, purpose=purpose))
                if idempotency_key:
                    await repo.put_idempotent(idempotency_key, request_hash, 201, view)
        if conflict:
            sdk.telemetry.count("authz.denials")
            raise PlatformError("conflict", "this Idempotency-Key was used with a different request body")
        return JSONResponse(view, status_code=201)

    @app.get("/api/v1/resources/{resource_id}", tags=["Resources"],
             summary="Read one resource in the caller's tenant (purpose of use required)",
             response_model=ResourceView,
             responses={404: {"model": ErrorEnvelope, "description": "Not in this tenant (also for other tenants' ids)"},
                        422: {"model": ErrorEnvelope, "description": "X-Purpose missing or not on the tenant's allowlist"}})
    async def get_resource(resource_id: str, request: Request, principal: Principal = Caller,
                           x_purpose: str | None = Header(default=None, alias=PURPOSE_HEADER,
                                                          description=PURPOSE_DESCRIPTION)) -> ResourceView:
        ctx = ctx_for(request, principal)
        purpose = await data_purpose(ctx, principal, "resource.read", "resource", resource_id, x_purpose)
        async with sdk.tenant_session(ctx) as repo:
            row = await repo.get_resource(resource_id)
            if row is None:
                await repo.add_audit(build_event(ctx, "resource.read", "resource", resource_id, "deny",
                                                 "not_found_in_tenant", purpose=purpose))
            else:
                await repo.add_audit(build_event(ctx, "resource.read", "resource", resource_id, "allow",
                                                 purpose=purpose))
        if row is None:
            sdk.telemetry.count("authz.denials")
            raise PlatformError("not_found", "no resource with that id in your tenant")
        return ResourceView(**row)

    @app.patch("/api/v1/resources/{resource_id}", tags=["Resources"],
               summary="Rename a resource (admin; purpose of use required)", response_model=ResourceView,
               responses={422: {"model": ErrorEnvelope, "description": "X-Purpose missing or not on the tenant's allowlist"}})
    async def rename_resource(resource_id: str, body: ResourceUpdate, request: Request,
                              principal: Principal = Caller,
                              x_purpose: str | None = Header(default=None, alias=PURPOSE_HEADER,
                                                             description=PURPOSE_DESCRIPTION)) -> ResourceView:
        ctx = await authorize(request, principal, "admin", "resource.update", "resource", resource_id)
        purpose = await data_purpose(ctx, principal, "resource.update", "resource", resource_id, x_purpose)
        async with sdk.tenant_session(ctx) as repo:
            changed = await repo.rename_resource(resource_id, body.name)
            if not changed:
                await repo.add_audit(build_event(ctx, "resource.update", "resource", resource_id, "deny",
                                                 "not_found_in_tenant", purpose=purpose))
            else:
                await repo.add_audit(build_event(ctx, "resource.update", "resource", resource_id, "allow",
                                                 detail={"name": body.name}, purpose=purpose))
            row = await repo.get_resource(resource_id) if changed else None
        if row is None:
            sdk.telemetry.count("authz.denials")
            raise PlatformError("not_found", "no resource with that id in your tenant")
        return ResourceView(**row)

    @app.delete("/api/v1/resources/{resource_id}", tags=["Resources"], status_code=204,
                summary="Delete a resource (admin; purpose of use required)",
                responses={422: {"model": ErrorEnvelope, "description": "X-Purpose missing or not on the tenant's allowlist"}})
    async def delete_resource(resource_id: str, request: Request, principal: Principal = Caller,
                              x_purpose: str | None = Header(default=None, alias=PURPOSE_HEADER,
                                                             description=PURPOSE_DESCRIPTION)) -> Response:
        ctx = await authorize(request, principal, "admin", "resource.delete", "resource", resource_id)
        purpose = await data_purpose(ctx, principal, "resource.delete", "resource", resource_id, x_purpose)
        async with sdk.tenant_session(ctx) as repo:
            deleted = await repo.delete_resource(resource_id)
            outcome = "allow" if deleted else "deny"
            reason = "" if deleted else "not_found_in_tenant"
            await repo.add_audit(build_event(ctx, "resource.delete", "resource", resource_id, outcome, reason,
                                             purpose=purpose))
        if not deleted:
            sdk.telemetry.count("authz.denials")
            raise PlatformError("not_found", "no resource with that id in your tenant")
        return Response(status_code=204)

    # -- feature flags ------------------------------------------------------------------
    @app.get("/api/v1/flags", tags=["Feature Flags"], summary="Effective flags for the caller's tenant",
             response_model=list[FlagView])
    async def list_flags(request: Request, principal: Principal = Caller) -> list[FlagView]:
        ctx = ctx_for(request, principal)
        async with sdk.tenant_session(ctx) as repo:
            states = await sdk.flags_for(repo)
        return [FlagView(key=s.key, enabled=s.enabled, default=s.default, source=s.source) for s in states]

    @app.put("/api/v1/flags/{flag_key}", tags=["Feature Flags"], summary="Set a tenant flag override (admin)",
             response_model=FlagView,
             responses={404: {"model": ErrorEnvelope, "description": "Flag is not declared in configuration"}})
    async def set_flag(flag_key: str, body: FlagUpdate, request: Request, principal: Principal = Caller) -> FlagView:
        ctx = await authorize(request, principal, "admin", "flag.set", "feature_flag", flag_key)
        try:
            check_declared(flag_key, settings.flag_defaults)
        except PlatformError:
            async with sdk.tenant_session(ctx) as repo:
                await repo.add_audit(build_event(ctx, "flag.set", "feature_flag", flag_key, "deny", "undeclared_flag"))
            sdk.telemetry.count("authz.denials")
            raise
        async with sdk.tenant_session(ctx) as repo:
            await repo.set_flag_override(flag_key, body.enabled, ctx.caller)
            await repo.add_audit(build_event(ctx, "flag.set", "feature_flag", flag_key, "allow",
                                             detail={"enabled": body.enabled}))
            state = next(s for s in await sdk.flags_for(repo) if s.key == flag_key)
        return FlagView(key=state.key, enabled=state.enabled, default=state.default, source=state.source)

    # -- audit ----------------------------------------------------------------------
    @app.get("/api/v1/audit", tags=["Audit"], summary="The caller's tenant audit trail",
             response_model=list[AuditEventView])
    async def audit(request: Request, limit: int = Query(default=50, ge=1, le=200),
                    action: str | None = Query(default=None, max_length=40, description="Action prefix, e.g. resource."),
                    principal: Principal = Caller) -> list[AuditEventView]:
        ctx = ctx_for(request, principal)
        async with sdk.tenant_session(ctx) as repo:
            rows = await repo.list_audit(limit=limit, action_prefix=action)
        return [AuditEventView(id=str(r["id"]), occurred_at=r["occurred_at"], actor=r["actor"], role=r["role"],
                               action=r["action"], resource_type=r["resource_type"], resource_id=r["resource_id"],
                               outcome=r["outcome"], reason_code=r["reason_code"], policy_version=r["policy_version"],
                               request_id=r["request_id"], purpose=r["purpose"], detail=r["detail"]) for r in rows]

    # -- configuration --------------------------------------------------------------
    @app.get("/api/v1/config/effective", tags=["Configuration"], summary="Effective configuration with provenance (admin)",
             response_model=ConfigView)
    async def config_effective(request: Request, principal: Principal = Caller) -> ConfigView:
        await authorize(request, principal, "admin", "config.read", "platform", "-")
        return ConfigView(environment=settings.env, items=[
            ConfigItemView(path=i.path, value=i.value, source=i.source, secret=i.secret) for i in settings.config_items])

    # -- resilience -------------------------------------------------------------------
    @app.post("/api/v1/probes/dependency", tags=["Resilience"], summary="Run the dependency policy against a simulated downstream",
              response_model=ProbeResult,
              description=("Runs one call through the resilience policy. Reads retry within one deadline. Writes are "
                           "attempted once and a timeout reports unknown_remote_outcome. Gated by the dependency_probe flag."))
    async def dependency_probe(body: ProbeRequest, request: Request, principal: Principal = Caller) -> ProbeResult:
        ctx = await authorize(request, principal, "admin", "dependency.probe", "dependency", body.operation)
        async with sdk.tenant_session(ctx) as repo:
            enabled = is_enabled("dependency_probe", settings.flag_defaults, await repo.flag_override_map())
        if not enabled:
            await sdk.record_denial(ctx, "dependency.probe", "dependency", body.operation, "feature_flag_off")
            raise PlatformError("forbidden", "the dependency_probe flag is off for this tenant")

        async def simulated(attempt: int) -> str:
            if body.behaviour == "ok":
                return "ok"
            if body.behaviour == "slow":
                await asyncio.sleep(settings.request_deadline_ms * 3 / 1000)
                return "late"
            if body.behaviour == "flaky" and attempt == 0:
                raise ConnectionError("simulated transient failure")
            if body.behaviour == "fail":
                raise ConnectionError("simulated hard failure")
            return "ok"

        async with sdk.span("resilience.call", ctx.tenant_id, operation=body.operation, behaviour=body.behaviour):
            result = await sdk.call_dependency(simulated, idempotent=body.operation == "read")
        outcome = {"ok": "allow", "unknown_remote_outcome": "unknown_outcome"}.get(result.status, "error")
        async with sdk.tenant_session(ctx) as repo:
            await repo.add_audit(build_event(ctx, "dependency.probe", "dependency", body.operation, outcome,
                                             result.code, {"behaviour": body.behaviour, "attempts": result.attempts}))
        next_step = {
            "ok": "none",
            "dependency_timeout": "retry later; the read was bounded by its deadline",
            "unknown_remote_outcome": "reconcile by reading the resource before any retry",
            "dependency_failure": "investigate the downstream; a write is never retried automatically",
        }[result.status]
        return ProbeResult(status=result.status, operation=body.operation, attempts=result.attempts,
                           elapsed_ms=result.elapsed_ms, code=result.code, retryable=result.retryable,
                           next_step=next_step)

    # -- knowledge and fixtures -------------------------------------------------------
    @app.get("/api/v1/code/{module}", tags=["Knowledge"], summary="Allowlisted source of one platform module",
             responses={404: {"model": ErrorEnvelope}})
    async def code(module: str) -> dict[str, str]:
        if module not in CODE_MODULES:
            raise PlatformError("not_found", "module is not on the learning allowlist")
        path = APP_DIR / CODE_MODULES[module]
        return {"module": f"app/{CODE_MODULES[module]}", "source": path.read_text(encoding="utf-8")}

    @app.get("/api/v1/fixtures/tenants", tags=["Fixtures"], summary="Fixture tenants and roles (fixture mode only)")
    async def fixture_tenants() -> list[dict[str, Any]]:
        require_fixture_mode()
        data = json.loads((APP_DIR.parent / "fixtures" / "tenants.json").read_text(encoding="utf-8"))
        ids = sdk.identity.tenants()
        return [{"id": t["id"], "display_name": t["display_name"], "roles": ["viewer", "admin"],
                 "sample_resource_id": t["resources"][0]["id"] if t["resources"] else None,
                 "present": t["id"] in ids} for t in data["tenants"]]

    @app.post("/api/v1/fixtures/session", tags=["Fixtures"], summary="Fixture identity for a tenant and role (fixture mode only)",
              response_model=FixtureSession,
              description="Returns the configured local key for one tenant and role. Disabled outside fixture mode.")
    async def fixture_session(body: SessionRequest) -> FixtureSession:
        require_fixture_mode()
        key = sdk.identity.fixture_key(body.tenant, body.role)
        if key is None:
            raise PlatformError("not_found", "no fixture identity for that tenant and role")
        return FixtureSession(tenant_id=body.tenant, role=body.role, api_key=key)

    return app
