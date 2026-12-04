import { useCallback, useEffect, useState } from "react";
import { Activity, BookOpen, Braces, CircleHelp, Code2, Flag as FlagIcon, Info, Layers, Network, ScrollText, Settings2, ShieldCheck, X } from "lucide-react";
import { apiFetch, ApiFailure } from "./api";
import ApiExplorer from "./ApiExplorer";
import AuditTrail from "./AuditTrail";
import ConfigHealth from "./ConfigHealth";
import FeatureFlags from "./FeatureFlags";
import Knowledge from "./Knowledge";
import Quiz from "./Quiz";
import BookLink from "./BookLink";
import TenantWorkspace from "./TenantWorkspace";
import type { Connection } from "./types-connection";
import type { Role, SessionInfo, TenantInfo } from "./types";

const workspacePages = ["Tenant Workspace", "Audit Trail", "Feature Flags", "Config & Health"];
const knowledgePages = ["About this Project", "From the Book", "Code Explained", "Tools & Frameworks", "Term Glossary", "API Explorer"];
const pageIcons: Record<string, typeof Info> = {
  "Tenant Workspace": Network, "Audit Trail": ScrollText, "Feature Flags": FlagIcon, "Config & Health": Settings2,
  "About this Project": Info, "Code Explained": Code2, "Tools & Frameworks": Layers,
  "Term Glossary": BookOpen, "API Explorer": Braces, "Check My Understanding": CircleHelp,
};

export default function App() {
  const [page, setPage] = useState("Tenant Workspace");
  const [tenants, setTenants] = useState<TenantInfo[]>([]);
  const [connection, setConnection] = useState<Connection | null>(null);
  const [revision, setRevision] = useState(0);
  const [module, setModule] = useState("platform_sdk");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const bump = useCallback(() => setRevision((n) => n + 1), []);

  const connect = useCallback(async (tenant: string, role: Role) => {
    setBusy(true);
    setError("");
    try {
      const minted = await apiFetch<{ api_key: string }>("/api/v1/fixtures/session", { method: "POST", body: { tenant, role } });
      const session = await apiFetch<SessionInfo>("/api/v1/session", { apiKey: minted.api_key });
      setConnection({ apiKey: minted.api_key, tenant, role, session });
    } catch (failure) {
      setError(failure instanceof ApiFailure ? failure.message : "Could not switch tenant");
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    apiFetch<TenantInfo[]>("/api/v1/fixtures/tenants")
      .then((rows) => {
        setTenants(rows);
        const first = rows.find((t) => t.present) ?? rows[0];
        if (first) void connect(first.id, "admin");
      })
      .catch((failure: unknown) => setError(failure instanceof Error ? failure.message : "The API is not reachable"));
  }, [connect]);

  const nav = (label: string, sub = false) => {
    const Icon = pageIcons[label] ?? Info;
    return (
      <button key={label} className={`nav-item ${page === label ? "active" : ""} ${sub ? "sub" : ""}`}
        aria-current={page === label ? "page" : undefined} onClick={() => setPage(label)}>
        <Icon size={17} /><span>{label}</span>{page === label && <span className="nav-indicator" />}
      </button>
    );
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-icon"><ShieldCheck size={23} /></div><div>AGENT<span>ENGINEERING LABS</span></div></div>
        <div className="project-switch"><span className="project-icon">47</span><div>Enterprise platform<small>Volume 05 / Project 47</small></div></div>
        <nav aria-label="Main navigation">
          <span className="nav-label">WORKSPACE</span>
          {workspacePages.map((label) => nav(label))}
          <span className="nav-label knowledge-label"><BookOpen size={13} /> KNOWLEDGE BASE</span>
          {knowledgePages.map((label) => nav(label, true))}
        </nav>
        <div className="sidebar-bottom">
          {nav("Check My Understanding")}
          <div className="environment"><span className={`connection-dot ${connection ? "online" : ""}`} />
            <div>{connection ? `${connection.tenant} | ${connection.role}` : "No tenant connected"}<small>{connection ? "Key held in memory only" : "Waiting for the API"}</small></div>
            {connection && <button className="icon-button" aria-label="Disconnect" onClick={() => setConnection(null)}><X size={15} /></button>}
          </div>
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <div>Projects / <span>P47</span> / <strong>{page}</strong></div>
          <span className="top-label"><Activity size={14} /> Tenant-bound</span>
        </header>
        <main>
          {error && <div className="error-banner" role="alert">{error}<button aria-label="Dismiss error" onClick={() => setError("")}><X size={16} /></button></div>}
          {page === "Tenant Workspace" && <TenantWorkspace tenants={tenants} connection={connection} revision={revision}
            onSwitch={(tenant, role) => void connect(tenant, role)} onChanged={bump} busy={busy} />}
          {page === "Audit Trail" && <AuditTrail connection={connection} revision={revision} />}
          {page === "Feature Flags" && <FeatureFlags connection={connection} revision={revision} onChanged={bump} />}
          {page === "Config & Health" && <ConfigHealth connection={connection} revision={revision} />}
          {["About this Project", "Term Glossary", "Tools & Frameworks", "Code Explained"].includes(page) && (
            <Knowledge page={page} module={module} setModule={setModule} />
          )}
          {page === "API Explorer" && <ApiExplorer />}
          {page === "From the Book" && <BookLink />}
        {page === "Check My Understanding" && <Quiz />}
        </main>
      </div>
    </div>
  );
}
