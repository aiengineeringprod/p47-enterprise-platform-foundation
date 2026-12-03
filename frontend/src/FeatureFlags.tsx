import { useEffect, useState } from "react";
import { apiFetch, ApiFailure } from "./api";
import { canMutate } from "./logic";
import type { Connection } from "./types-connection";
import type { Flag } from "./types";

export default function FeatureFlags({ connection, revision, onChanged }: { connection: Connection | null; revision: number; onChanged: () => void }) {
  const [flags, setFlags] = useState<Flag[]>([]);
  const [error, setError] = useState("");
  const [pending, setPending] = useState<string | null>(null);

  useEffect(() => {
    if (!connection) return;
    let cancelled = false;
    apiFetch<Flag[]>("/api/v1/flags", { apiKey: connection.apiKey })
      .then((rows) => { if (!cancelled) setFlags(rows); })
      .catch((failure: unknown) => { if (!cancelled) setError(failure instanceof Error ? failure.message : "Could not load flags"); });
    return () => { cancelled = true; };
  }, [connection, revision]);

  const toggle = async (flag: Flag) => {
    if (!connection) return;
    setPending(flag.key);
    setError("");
    try {
      await apiFetch<Flag>(`/api/v1/flags/${flag.key}`, { apiKey: connection.apiKey, method: "PUT", body: { enabled: !flag.enabled } });
      onChanged();
    } catch (failure) {
      setError(failure instanceof ApiFailure ? failure.message : "Could not change the flag");
    } finally {
      setPending(null);
    }
  };

  const admin = connection ? canMutate(connection.role) : false;
  return (
    <section className="fade-in">
      <div className="section-heading">
        <span className="eyebrow">WORKSPACE / RELEASE CONTROL</span>
        <h1>Feature Flags</h1>
        <p>Declared flags with the effective state for {connection?.tenant ?? "this tenant"}. A tenant override beats the platform default. Undeclared names are refused.</p>
      </div>
      {error && <div className="error-banner" role="alert">{error}</div>}
      {!admin && <div className="notice-banner" role="status">Viewer role: flags are read only here, and the API refuses changes.</div>}
      <div className="flag-grid">
        {flags.map((flag) => (
          <article key={flag.key} className="card flag-card">
            <div className="flag-head">
              <code>{flag.key}</code>
              <span className={`source ${flag.source === "tenant override" ? "override" : ""}`}>{flag.source}</span>
            </div>
            <p className="muted-line">Platform default: {flag.default ? "on" : "off"}</p>
            <button className={`switch ${flag.enabled ? "on" : ""}`} role="switch" aria-checked={flag.enabled}
              aria-label={`${flag.key} is ${flag.enabled ? "on" : "off"}`} disabled={!admin || pending === flag.key}
              onClick={() => void toggle(flag)}>
              <span className="knob" />
              <span className="switch-text">{flag.enabled ? "on" : "off"}</span>
            </button>
          </article>
        ))}
      </div>
    </section>
  );
}
