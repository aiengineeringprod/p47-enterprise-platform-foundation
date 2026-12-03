import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { apiFetch } from "./api";
import { filterAudit, outcomeTone } from "./logic";
import type { Connection } from "./types-connection";
import type { AuditEvent } from "./types";

const filters: [string, string][] = [["", "All actions"], ["resource.", "Resources"], ["flag.", "Feature flags"], ["dependency.", "Dependency probes"], ["tenant.", "Tenant seeding"]];

export default function AuditTrail({ connection, revision }: { connection: Connection | null; revision: number }) {
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [prefix, setPrefix] = useState("");
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    if (!connection) return;
    let cancelled = false;
    apiFetch<AuditEvent[]>("/api/v1/audit?limit=200", { apiKey: connection.apiKey })
      .then((rows) => { if (!cancelled) { setEvents(rows); setError(""); } })
      .catch((failure: unknown) => { if (!cancelled) setError(failure instanceof Error ? failure.message : "Could not load the audit trail"); });
    return () => { cancelled = true; };
  }, [connection, revision, refresh]);

  const rows = filterAudit(events, prefix);
  return (
    <section className="fade-in">
      <div className="section-heading">
        <span className="eyebrow">WORKSPACE / ACCOUNTABILITY</span>
        <h1>Audit Trail</h1>
        <p>Every change and every refusal for {connection?.tenant ?? "this tenant"}, newest first. Each event names the actor, the policy version and the request it came from.</p>
      </div>
      {error && <div className="error-banner" role="alert">{error}</div>}
      <div className="toolbar">
        <label>Action<select value={prefix} onChange={(event) => setPrefix(event.target.value)}>
          {filters.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        <button className="secondary" onClick={() => setRefresh((n) => n + 1)}><RefreshCw size={14} /> Refresh</button>
        <span className="muted-line">{rows.length} shown of {events.length}</span>
      </div>
      <div className="table-wrap">
        <table className="data-table" aria-label="Audit events">
          <thead><tr><th>When (UTC)</th><th>Actor</th><th>Action</th><th>Resource</th><th>Purpose</th><th>Outcome</th><th>Reason</th><th>Request</th></tr></thead>
          <tbody>
            {rows.map((event) => (
              <tr key={event.id} className={`audit-row tone-${outcomeTone(event.outcome)}`}>
                <td>{new Date(event.occurred_at).toISOString().replace("T", " ").slice(0, 19)}</td>
                <td>{event.actor}</td>
                <td><code>{event.action}</code></td>
                <td><code>{event.resource_id.slice(0, 12)}</code></td>
                <td>{event.purpose || "-"}</td>
                <td><span className={`outcome tone-${outcomeTone(event.outcome)}`}>{event.outcome}</span></td>
                <td>{event.reason_code || "-"}</td>
                <td><code>{event.request_id.slice(0, 14)}</code></td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={8}>No events match this filter yet.</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  );
}
