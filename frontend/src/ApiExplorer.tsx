import { useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";

interface Operation { method: string; path: string; summary: string; tags: string[] }

export default function ApiExplorer() {
  const [operations, setOperations] = useState<Operation[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch("/openapi.json")
      .then((response) => { if (!response.ok) throw new Error(`OpenAPI returned ${response.status}`); return response.json(); })
      .then((spec: { paths: Record<string, Record<string, { summary?: string; tags?: string[] }>> }) => {
        const rows: Operation[] = [];
        for (const [path, methods] of Object.entries(spec.paths)) {
          for (const [method, operation] of Object.entries(methods)) {
            rows.push({ method: method.toUpperCase(), path, summary: operation.summary ?? "", tags: operation.tags ?? [] });
          }
        }
        setOperations(rows);
      })
      .catch((failure: unknown) => setError(failure instanceof Error ? failure.message : "Could not load the API"));
  }, []);

  return (
    <section className="fade-in">
      <div className="section-heading">
        <span className="eyebrow">KNOWLEDGE BASE / P47</span>
        <h1>API Explorer</h1>
        <p>Every operation from the live OpenAPI document, including the protected tenant and feature-flag endpoints. Swagger UI is embedded below.</p>
      </div>
      {error && <div className="error-banner" role="alert">{error}</div>}
      <div className="table-wrap">
        <table className="data-table" aria-label="API operations">
          <thead><tr><th>Method</th><th>Path</th><th>Summary</th><th>Tag</th></tr></thead>
          <tbody>
            {operations.map((operation) => (
              <tr key={`${operation.method} ${operation.path}`}>
                <td><span className="method">{operation.method}</span></td>
                <td><code>{operation.path}</code></td>
                <td>{operation.summary}</td>
                <td>{operation.tags.join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="swagger-head">
        <h2 className="subhead">Swagger UI</h2>
        <a href="/docs" target="_blank" rel="noreferrer"><ExternalLink size={14} /> Open in a new tab</a>
      </div>
      <iframe className="swagger-frame" title="Swagger UI" src="/docs" />
    </section>
  );
}
