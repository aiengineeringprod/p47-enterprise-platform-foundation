import { useEffect, useState, type KeyboardEvent } from "react";
import { ArrowRightLeft, Building2, Database, Flag as FlagIcon, Plus, ShieldAlert, ScrollText, Trash2 } from "lucide-react";
import { apiFetch, ApiFailure } from "./api";
import { accentFor, canMutate, nextIndex, roleLabel, summarizeVisibility } from "./logic";
import type { Connection } from "./types-connection";
import type { AuditEvent, Flag, PurposeList, Resource, Role, TenantInfo } from "./types";

interface Props {
  tenants: TenantInfo[];
  connection: Connection | null;
  revision: number;
  onSwitch: (tenant: string, role: Role) => void;
  onChanged: () => void;
  busy: boolean;
}

const kinds = ["service", "policy", "agent", "dataset"];

function freshKey(): string {
  return `ui-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

export default function TenantWorkspace({ tenants, connection, revision, onSwitch, onChanged, busy }: Props) {
  const [resources, setResources] = useState<Resource[]>([]);
  const [flags, setFlags] = useState<Flag[]>([]);
  const [audit, setAudit] = useState<AuditEvent[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState(kinds[0]);
  const [crossTenant, setCrossTenant] = useState("");
  const [purposes, setPurposes] = useState<string[]>([]);
  const [purpose, setPurpose] = useState("");
  const [purposeChoice, setPurposeChoice] = useState("");

  const selectedIndex = Math.max(0, tenants.findIndex((t) => t.id === connection?.tenant));
  const admin = connection ? canMutate(connection.role) : false;

  useEffect(() => {
    if (!connection) return;
    let cancelled = false;
    const { apiKey } = connection;
    // The allowlist is read first, so a tenant switch never sends a purpose that the new tenant does not permit.
    (async () => {
      try {
        const allowed = await apiFetch<PurposeList>("/api/v1/purposes", { apiKey });
        const chosen = allowed.purposes.includes(purposeChoice) ? purposeChoice : (allowed.purposes[0] ?? "");
        const [r, f, a] = await Promise.all([
          chosen ? apiFetch<Resource[]>("/api/v1/resources", { apiKey, purpose: chosen }) : Promise.resolve([] as Resource[]),
          apiFetch<Flag[]>("/api/v1/flags", { apiKey }),
          apiFetch<AuditEvent[]>("/api/v1/audit?limit=200", { apiKey }),
        ]);
        if (cancelled) return;
        setPurposes(allowed.purposes);
        setPurpose(chosen);
        setResources(r);
        setFlags(f);
        setAudit(a);
        setError("");
      } catch (failure: unknown) {
        if (!cancelled) setError(failure instanceof Error ? failure.message : "Could not load this tenant");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [connection, revision, purposeChoice]);

  const summary = summarizeVisibility(resources, flags, audit);

  const create = async () => {
    if (!connection || !name.trim()) return;
    setError("");
    try {
      await apiFetch<Resource>("/api/v1/resources", {
        apiKey: connection.apiKey,
        body: { kind, name: name.trim(), labels: { source: "workspace" } },
        idempotencyKey: freshKey(),
        purpose,
      });
      setName("");
      setNotice("Resource created in this tenant. The audit trail records the create.");
      onChanged();
    } catch (failure) {
      setError(failure instanceof ApiFailure ? failure.message : "Create failed");
    }
  };

  const remove = async (id: string) => {
    if (!connection) return;
    setError("");
    try {
      await apiFetch<void>(`/api/v1/resources/${id}`, { apiKey: connection.apiKey, method: "DELETE", purpose });
      setNotice("Resource deleted. The deletion is audited.");
      onChanged();
    } catch (failure) {
      setError(failure instanceof ApiFailure ? failure.message : "Delete failed");
    }
  };

  const tryForeignRead = async () => {
    if (!connection) return;
    const other = tenants.find((t) => t.id !== connection.tenant && t.sample_resource_id);
    if (!other?.sample_resource_id) return;
    setError("");
    setNotice("");
    try {
      await apiFetch<Resource>(`/api/v1/resources/${other.sample_resource_id}`, { apiKey: connection.apiKey, purpose });
      setCrossTenant("unexpected: the read succeeded");
    } catch (failure) {
      if (failure instanceof ApiFailure && failure.status === 404) {
        setCrossTenant(`Refused: ${other.display_name}'s resource is not visible to ${connection.tenant}. The attempt is in this tenant's audit trail.`);
        onChanged();
      } else {
        setError(failure instanceof Error ? failure.message : "Unexpected failure");
      }
    }
  };

  const onKey = (event: KeyboardEvent, index: number) => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    event.preventDefault();
    const next = tenants[nextIndex(index, event.key === "ArrowRight" ? 1 : -1, tenants.length)];
    if (next && connection) onSwitch(next.id, connection.role);
  };

  return (
    <section className="fade-in workspace">
      <div className="section-heading">
        <span className="eyebrow">WORKSPACE / TENANT ISOLATION</span>
        <h1>Tenant Workspace</h1>
        <p>Switch tenants and watch what each one can see. The tenant comes from the API key you hold, never from the page.</p>
      </div>

      {error && <div className="error-banner" role="alert">{error}<button aria-label="Dismiss error" onClick={() => setError("")}>x</button></div>}
      {notice && <div className="notice-banner" role="status">{notice}</div>}

      <div className="card switcher-card">
        <div className="switch-head">
          <strong><ArrowRightLeft size={15} /> Tenant switch</strong>
          <div className="role-toggle" role="group" aria-label="Role">
            {(["viewer", "admin"] as Role[]).map((role) => (
              <button key={role} className={connection?.role === role ? "selected" : ""} disabled={busy || !connection}
                aria-pressed={connection?.role === role} onClick={() => connection && onSwitch(connection.tenant, role)}>
                {role}
              </button>
            ))}
          </div>
          <label className="purpose-select">Purpose of use
            <select aria-label="Purpose of use" value={purpose} disabled={busy || purposes.length === 0}
              onChange={(event) => setPurposeChoice(event.target.value)}>
              {purposes.map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>
        </div>
        <div className="tenant-track" role="radiogroup" aria-label="Tenants" style={{ ["--n" as string]: tenants.length || 1 }}>
          <span className="tenant-indicator" aria-hidden="true"
            style={{ transform: `translateX(${selectedIndex * 100}%)`, background: accentFor(selectedIndex) }} />
          {tenants.map((tenant, index) => (
            <button key={tenant.id} role="radio" aria-checked={connection?.tenant === tenant.id}
              className={`tenant-option ${connection?.tenant === tenant.id ? "selected" : ""}`}
              disabled={busy} onKeyDown={(event) => onKey(event, index)}
              onClick={() => connection && onSwitch(tenant.id, connection.role)}>
              <Building2 size={16} /><span>{tenant.display_name}</span><small>{tenant.id}</small>
            </button>
          ))}
        </div>
        <p className="muted-line">Current: {connection ? `${connection.tenant} as ${roleLabel(connection.role)}` : "connecting..."} | caller {connection?.session.caller ?? "-"} | policy {connection?.session.policy_version ?? "-"}</p>
      </div>

      {connection && (
        <div key={`${connection.tenant}-${connection.role}`} className="tenant-panel switch-enter">
          <div className="stat-grid">
            <div className="card stat"><Database size={18} className="teal" /><strong>{summary.resourceCount}</strong><span>resources visible</span></div>
            <div className="card stat"><FlagIcon size={18} className="teal" /><strong>{summary.enabledFlags}</strong><span>flags on</span></div>
            <div className="card stat"><ShieldAlert size={18} className="teal" /><strong>{summary.overriddenFlags.length}</strong><span>tenant overrides</span></div>
            <div className="card stat"><ScrollText size={18} className="teal" /><strong>{summary.auditCount}</strong><span>audit events</span></div>
          </div>

          <div className="workspace-grid">
            <div className="card">
              <h2 className="subhead">Resources this tenant can see</h2>
              {purposes.length === 0 && <p className="refusal" role="status">No purpose of use is allowed for this tenant, so its data access is refused.</p>}
              {resources.length === 0 && purposes.length > 0 && <p className="muted-line">No resources. Only this tenant's rows are returned.</p>}
              <ul className="resource-list">
                {resources.map((r) => (
                  <li key={r.id} className="resource-row">
                    <span className="tag">{r.kind}</span>
                    <strong>{r.name}</strong>
                    <code className="id-chip">{r.id.slice(0, 8)}</code>
                    {admin && <button className="icon-button" aria-label={`Delete ${r.name}`} onClick={() => void remove(r.id)}><Trash2 size={14} /></button>}
                  </li>
                ))}
              </ul>
              {admin ? (
                <form className="create-row" onSubmit={(event) => { event.preventDefault(); void create(); }}>
                  <input aria-label="Resource name" placeholder="New resource name" value={name} maxLength={120} onChange={(event) => setName(event.target.value)} />
                  <select aria-label="Resource kind" value={kind} onChange={(event) => setKind(event.target.value)}>
                    {kinds.map((k) => <option key={k} value={k}>{k}</option>)}
                  </select>
                  <button className="primary" disabled={!name.trim()}><Plus size={14} /> Create</button>
                </form>
              ) : (
                <p className="muted-line">Viewer role: read only. The API refuses writes from this role as well.</p>
              )}
            </div>

            <div className="card">
              <h2 className="subhead">Try to cross the boundary</h2>
              <p>Ask for a resource that belongs to another tenant, using this tenant's key.</p>
              <button className="secondary" onClick={() => void tryForeignRead()} disabled={busy}>Read another tenant's resource</button>
              {crossTenant && <p className="refusal" role="status">{crossTenant}</p>}
              <h3 className="subhead small">Flags for this tenant</h3>
              <ul className="flag-mini">
                {flags.map((f) => (
                  <li key={f.key}><code>{f.key}</code><span className={f.enabled ? "pill-on" : "pill-off"}>{f.enabled ? "on" : "off"}</span><small>{f.source}</small></li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
