import { useEffect, useState } from "react";
import { ArrowRight, BookOpen, CheckCircle2, Code2, Layers, Network, ShieldCheck, XCircle } from "lucide-react";
import { apiFetch } from "./api";
import { glossary, tools } from "./knowledge-data";

export const sourceModules = [
  "platform_sdk", "config", "identity", "tenancy", "feature_flags", "audit", "purpose", "rate_limit", "resilience", "health", "telemetry", "errors", "schema", "main",
] as const;

const moduleCaptions: Record<string, string> = {
  platform_sdk: "The shared SDK other agent projects import. It composes identity, tenancy, flags, audit, resilience and telemetry.",
  config: "The configuration service: layered JSON and environment values, provenance, and secret redaction.",
  identity: "Maps an API key to tenant, caller and role. Constant-time comparison of SHA-256 digests.",
  tenancy: "The tenant-scoped repository and tenant_session. Every query filters by tenant; the database enforces it again.",
  feature_flags: "Pure resolution: tenant override beats platform default; undeclared flags are refused.",
  audit: "Builds structured audit events and redacts secret-named fields at any depth.",
  purpose: "Purpose of use: the X-Purpose header is required on data access and must be on the tenant's allowlist.",
  rate_limit: "Token buckets per tenant and per caller. A request passes only when both have a token; a refusal carries Retry-After.",
  resilience: "One total deadline, bounded retries for reads, single attempt and unknown outcome for writes.",
  health: "Readiness checks with a timeout per check. Failures report a class, never a message.",
  telemetry: "OpenTelemetry spans in a bounded buffer, and platform counters.",
  errors: "The error taxonomy: one code, one HTTP status and one retry flag per refusal.",
  schema: "The PostgreSQL schema, including the FORCE row-level security policies for every tenant table.",
  main: "The FastAPI adapter: authentication, role checks, transactions, audit writes and the error envelope.",
};

/** The request path as a flow with animated pulses. Each stage writes its own evidence. */
export function PlatformFlow() {
  const stages = ["Key", "Tenant", "Flags", "Data", "Audit", "Reply"];
  return (
    <figure className="card flow-figure" aria-label="Request path through the platform foundation">
      <svg viewBox="0 0 940 200" role="img" aria-labelledby="flow-title">
        <title id="flow-title">A request passes identity, tenant context, flags, tenant-bound data and audit before the reply.</title>
        <path className="flow-track" d="M70 92 H870" />
        <path className="flow-pulse" d="M70 92 H870" />
        {stages.map((label, index) => {
          const x = 70 + index * 160;
          return (
            <g key={label} className="flow-stage" style={{ animationDelay: `${index * 0.25}s` }}>
              <rect x={x - 52} y={64} width={104} height={56} rx={12} className="node-step" />
              <text x={x} y={97} textAnchor="middle" className="svg-label">{label}</text>
            </g>
          );
        })}
        <text x={470} y={158} textAnchor="middle" className="svg-caption">A refusal at any stage ends the request with an error envelope and, where a tenant is known, an audit event.</text>
        <text x={470} y={182} textAnchor="middle" className="svg-caption">Identity comes from the key. The body and headers cannot change it.</text>
      </svg>
      <figcaption>The pulse shows the order of checks. Denials stop the path; the caller's tenant never changes along it.</figcaption>
    </figure>
  );
}

/** Three tenants separated by a policy wall. Data never crosses the wall. */
export function TenantBoundary() {
  const tenants = ["Acme", "Globex", "Initech"];
  return (
    <figure className="card boundary-figure" aria-label="Tenants are separated by a policy wall in the data layer">
      <svg viewBox="0 0 940 230" role="img" aria-labelledby="boundary-title">
        <title id="boundary-title">Three tenant partitions, each reachable only through its own bound session, behind a policy wall.</title>
        {tenants.map((name, index) => {
          const x = 60 + index * 290;
          return (
            <g key={name}>
              <rect x={x} y={40} width={220} height={120} rx={14} className={`tenant-box t${index}`} />
              <text x={x + 110} y={82} textAnchor="middle" className="svg-label">{name}</text>
              <text x={x + 110} y={106} textAnchor="middle" className="svg-caption">rows where tenant_id = {name.toLowerCase()}</text>
              <rect x={x + 40} y={122} width={140} height={24} rx={6} className="chip-svg" />
              <text x={x + 110} y={139} textAnchor="middle" className="svg-caption">bound session only</text>
            </g>
          );
        })}
        <line x1="350" y1="20" x2="350" y2="200" className="wall" />
        <line x1="640" y1="20" x2="640" y2="200" className="wall" />
        <text x={470} y={196} textAnchor="middle" className="svg-caption">Policy wall: FORCE row-level security plus repository filters. An unbound session sees nothing.</text>
      </svg>
      <figcaption>Tenant identity is the key entry. Each tenant's partition is reachable only through a session bound to that tenant.</figcaption>
    </figure>
  );
}

/** Configuration precedence: each layer overrides those below it. */
export function OverlayLayers() {
  const layers = [
    ["Code defaults", "lowest, in config.py"],
    ["base.json", "shared baseline"],
    ["overlays/<env>.json", "dev, test or prod"],
    ["PLATFORM_* variables", "highest, per deployment"],
  ];
  return (
    <div className="layers" aria-label="Configuration precedence, lowest to highest">
      {layers.map(([name, caption], index) => (
        <div key={name} className="layer" style={{ marginLeft: `${index * 28}px` }}>
          <strong>{name}</strong><small>{caption}</small>
          {index < layers.length - 1 && <ArrowRight className="layer-arrow" size={14} aria-hidden="true" />}
        </div>
      ))}
    </div>
  );
}

/** Read and write under the same timeout: reads retry, writes report unknown outcome. */
export function ResilienceTimeline() {
  return (
    <figure className="card read-write" aria-label="Reads retry within a deadline; a write that times out is not retried">
      <div className="rw-col">
        <h3>Read</h3>
        <div className="bar-track"><span className="bar bar-a" /><span className="bar bar-b" /></div>
        <p>Attempt, short backoff, attempt again. All attempts share one deadline. Exhausted: dependency_timeout, retryable.</p>
        <span className="tag">safe to repeat</span>
      </div>
      <div className="rw-col">
        <h3>Write</h3>
        <div className="bar-track"><span className="bar bar-w" /></div>
        <p>One attempt. A timeout is unknown_remote_outcome. Reconcile by reading; never retry blindly.</p>
        <span className="tag warn">side effect may have happened</span>
      </div>
      <XCircle className="teal" size={18} aria-hidden="true" />
    </figure>
  );
}

export default function Knowledge({ page, module, setModule }: { page: string; module: string; setModule: (module: string) => void }) {
  const [source, setSource] = useState("");
  const [sourceError, setSourceError] = useState("");

  useEffect(() => {
    if (page !== "Code Explained") return;
    setSourceError("");
    apiFetch<{ source: string }>(`/api/v1/code/${module}`)
      .then((body) => setSource(body.source))
      .catch((failure: unknown) => setSourceError(failure instanceof Error ? failure.message : "Could not load source"));
  }, [page, module]);

  return (
    <section className="fade-in">
      <div className="section-heading">
        <span className="eyebrow">KNOWLEDGE BASE / P47</span>
        <h1>{page}</h1>
        <p>How a shared platform foundation isolates tenants, governs configuration, records evidence and survives its dependencies.</p>
      </div>
      {page === "About this Project" && <>
        <article className="hero knowledge-hero">
          <div>
            <span className="pill">PLATFORM / FOUNDATION</span>
            <h2>Who is calling.<br />Which tenant.<br />What is allowed.</h2>
            <p>The platform answers those three questions before any agent acts. An API key gives the tenant. Tenant-bound data access keeps the rows apart. Configuration overlays and feature flags decide what is on, and every change or refusal lands in an audit trail.</p>
          </div>
          <Network size={100} strokeWidth={1} aria-hidden="true" />
        </article>
        <PlatformFlow />
        <div className="knowledge-grid">
          <TenantBoundary />
          <article className="card"><Layers className="teal" /><h2>Configuration precedence</h2>
            <p>Each layer overrides the ones below it. The configuration view shows the layer behind every value.</p>
            <OverlayLayers /></article>
        </div>
        <ResilienceTimeline />
        <div className="knowledge-grid">
          <article className="card"><ShieldCheck className="teal" /><h2>Deny by default</h2>
            <p>An unknown flag, a missing role, an unknown key or a foreign resource id each end in a refusal. Nothing is granted by omission.</p></article>
          <article className="card"><BookOpen className="teal" /><h2>Shared SDK</h2>
            <p>platform_sdk.py is the one module another agent project would import. It has no web framework dependency, so the same services serve a worker or a job.</p></article>
          <article className="card"><CheckCircle2 className="teal" /><h2>Audit completeness</h2>
            <p>Each mutation and each refusal writes exactly one event in the same transaction as the change, or in its own transaction when nothing changed.</p></article>
          <article className="card"><XCircle className="teal" /><h2>What is not claimed</h2>
            <p>Fixture identities, local PostgreSQL and no live Azure. Rate limits are in memory for one process, the audit log is not hash-chained, and a real identity provider is deferred. The verification report lists each gap.</p></article>
        </div>
      </>}
      {page === "Term Glossary" && <div className="glossary-grid">{glossary.map(([term, definition], index) =>
        <article className="card" key={term}><span className="term-number">{String(index + 1).padStart(2, "0")}</span>
          <h2>{term}</h2><p>{definition}</p></article>)}</div>}
      {page === "Tools & Frameworks" && <div className="tools-grid">{tools.map(([name, description, tag]) =>
        <article className="card tool-card" key={name}><span className="tag">{tag}</span><Layers size={24} className="teal" />
          <h2>{name}</h2><p>{description}</p></article>)}</div>}
      {page === "Code Explained" && <>
        <div className="card code-intro"><Code2 className="teal" /><div><h2>Read the code that is actually running</h2>
          <p>These are allowlisted platform modules, read from the API. Keys, environment files and secret values are never exposed.</p></div></div>
        <div className="tabs" role="tablist" aria-label="Source modules">{sourceModules.map((name) =>
          <button key={name} role="tab" aria-selected={module === name} className={module === name ? "selected" : ""} onClick={() => setModule(name)}>{name}</button>)}</div>
        <div className="code-caption">{moduleCaptions[module]}</div>
        {sourceError && <div className="error-banner" role="alert">{sourceError}</div>}
        <pre className="source-code"><code>{source || "Loading source..."}</code></pre>
      </>}
    </section>
  );
}
