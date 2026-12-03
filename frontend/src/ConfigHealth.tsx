import { useEffect, useState } from "react";
import { Activity, HeartPulse } from "lucide-react";
import { apiFetch, ApiFailure } from "./api";
import { bucketLine, probeExplanation } from "./logic";
import type { Connection } from "./types-connection";
import type { ConfigItem, ProbeResult, RateLimitState, ReadyView } from "./types";

export default function ConfigHealth({ connection, revision }: { connection: Connection | null; revision: number }) {
  const [live, setLive] = useState<string>("checking");
  const [ready, setReady] = useState<ReadyView | null>(null);
  const [config, setConfig] = useState<ConfigItem[]>([]);
  const [error, setError] = useState("");
  const [behaviour, setBehaviour] = useState("flaky");
  const [operation, setOperation] = useState("read");
  const [probe, setProbe] = useState<ProbeResult | null>(null);
  const [probeError, setProbeError] = useState("");
  const [limits, setLimits] = useState<RateLimitState | null>(null);
  const [denials, setDenials] = useState("");

  useEffect(() => {
    fetch("/health/live").then((r) => r.json()).then((b: { status: string }) => setLive(b.status)).catch(() => setLive("unreachable"));
    fetch("/health/ready").then((r) => r.json()).then((b: ReadyView) => setReady(b)).catch(() => setReady(null));
  }, [revision]);

  useEffect(() => {
    if (!connection) return;
    let cancelled = false;
    const { apiKey } = connection;
    apiFetch<RateLimitState>("/api/v1/rate-limit", { apiKey })
      .then((state) => { if (!cancelled) setLimits(state); })
      .catch(() => { if (!cancelled) setLimits(null); });
    if (connection.role === "admin") {
      apiFetch<{ counters: Record<string, number> }>("/api/v1/ops/metrics", { apiKey })
        .then((metrics) => {
          if (cancelled) return;
          const c = metrics.counters;
          setDenials(`allowed ${c["ratelimit.allowed"] ?? 0}; denied for a tenant bucket ${c["ratelimit.denied.tenant"] ?? 0}, for a caller bucket ${c["ratelimit.denied.caller"] ?? 0} (platform-wide)`);
        })
        .catch(() => { if (!cancelled) setDenials(""); });
    } else {
      setDenials("");
    }
    return () => { cancelled = true; };
  }, [connection, revision]);

  useEffect(() => {
    if (!connection) return;
    let cancelled = false;
    apiFetch<{ items: ConfigItem[] }>("/api/v1/config/effective", { apiKey: connection.apiKey })
      .then((body) => { if (!cancelled) { setConfig(body.items); setError(""); } })
      .catch((failure: unknown) => {
        if (cancelled) return;
        setConfig([]);
        setError(failure instanceof ApiFailure && failure.status === 403 ? "The configuration view needs the admin role." : "Could not load configuration");
      });
    return () => { cancelled = true; };
  }, [connection, revision]);

  const runProbe = async () => {
    if (!connection) return;
    setProbeError("");
    setProbe(null);
    try {
      setProbe(await apiFetch<ProbeResult>("/api/v1/probes/dependency", {
        apiKey: connection.apiKey, body: { behaviour, operation },
      }));
    } catch (failure) {
      setProbeError(failure instanceof ApiFailure ? failure.message : "The probe could not run");
    }
  };

  const admin = connection?.role === "admin";
  return (
    <section className="fade-in">
      <div className="section-heading">
        <span className="eyebrow">WORKSPACE / OPERATIONS</span>
        <h1>Config &amp; Health</h1>
        <p>Effective configuration with the layer each value came from, health checks, and a dependency probe that shows deadlines, retries and unknown outcomes.</p>
      </div>
      <div className="health-row">
        <div className="card health-card"><HeartPulse className="teal" /><div><strong>Liveness</strong><p>{live}</p></div></div>
        <div className="card health-card"><Activity className="teal" /><div><strong>Readiness</strong>
          <p>{ready ? (ready.ready ? "ready" : "not ready") : "unavailable"}</p>
          {ready && <small>{Object.entries(ready.checks).map(([k, v]) => `${k}: ${v}`).join(" | ")} | env {ready.environment} | v{ready.version}</small>}
        </div></div>
      </div>

      <h2 className="subhead">Rate limits</h2>
      <div className="card limit-card">
        {limits ? (
          <ul className="flag-mini">
            <li><code>tenant</code><span>{bucketLine(limits.tenant)}</span></li>
            <li><code>caller</code><span>{bucketLine(limits.caller)}</span></li>
          </ul>
        ) : <p className="muted-line">Rate-limit state is unavailable.</p>}
        {denials && <p className="muted-line">{denials}</p>}
        <p className="muted-line">Each authenticated request spends one token from each bucket. An empty bucket returns 429 with a Retry-After header.</p>
      </div>

      <h2 className="subhead">Dependency probe</h2>
      <div className="card probe-card">
        <div className="probe-controls">
          <label>Downstream<select value={behaviour} onChange={(e) => setBehaviour(e.target.value)} disabled={!admin}>
            <option value="ok">ok</option><option value="slow">slow (past the deadline)</option>
            <option value="flaky">flaky (first attempt fails)</option><option value="fail">fail (always)</option>
          </select></label>
          <label>Operation<select value={operation} onChange={(e) => setOperation(e.target.value)} disabled={!admin}>
            <option value="read">read (retries inside the deadline)</option><option value="write">write (single attempt)</option>
          </select></label>
          <button className="primary" onClick={() => void runProbe()} disabled={!admin}>Run probe</button>
        </div>
        {!admin && <p className="muted-line">The probe needs the admin role and the dependency_probe flag.</p>}
        {probeError && <div className="error-banner" role="alert">{probeError}</div>}
        {probe && (
          <div className={`probe-result status-${probe.status}`} role="status">
            <strong>{probe.status}</strong> after {probe.attempts} attempt{probe.attempts === 1 ? "" : "s"}, {probe.elapsed_ms} ms
            <p>{probeExplanation(probe.status)}</p>
            <small>code {probe.code || "none"} | retryable {String(probe.retryable)} | {probe.next_step}</small>
          </div>
        )}
      </div>

      <h2 className="subhead">Effective configuration</h2>
      {error && <div className="notice-banner" role="status">{error}</div>}
      {config.length > 0 && (
        <div className="table-wrap">
          <table className="data-table" aria-label="Effective configuration">
            <thead><tr><th>Key</th><th>Value</th><th>Came from</th></tr></thead>
            <tbody>
              {config.map((item) => (
                <tr key={item.path}>
                  <td><code>{item.path}</code></td>
                  <td>{item.secret ? <span className="secret-badge">{String(item.value)}</span> : <code>{JSON.stringify(item.value)}</code>}</td>
                  <td><span className="source">{item.source}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
