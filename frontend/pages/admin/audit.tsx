// Audit log viewer (C-05 for T-09; invariant 9). Owner: Salma.
// Arguments may contain untrusted text (petition justifications, section IDs typed by students):
// shown as escaped plain text only.
import { useCallback, useState } from "react";
import Layout from "@/components/Layout";
import { errorText, type AuditRow, type Items } from "@/lib/api-types";
import { api, useLoader, useSession } from "@/lib/client";

export default function Audit() {
  const session = useSession(["admin"]);
  const load = useCallback(() => api<Items<AuditRow>>("GET", "admin/audit"), []);
  const { result, reload } = useLoader(load, !!session);
  const [filter, setFilter] = useState("");
  const f = filter.trim().toLowerCase();
  const items = (result?.data?.items ?? []).filter((r) =>
    !f || [r.actor, r.tool, r.verdict, r.code].some((v) => v.toLowerCase().includes(f)));
  return (
    <Layout session={session} title="Audit log">
      <div className="row">
        <input aria-label="Filter" placeholder="Filter by actor, tool, verdict or code" value={filter}
          onChange={(e) => setFilter(e.target.value)} />
        <button type="button" onClick={() => void reload()}>Refresh</button>
      </div>
      {result && !result.ok && <p className="error">{errorText(result.code)}</p>}
      <table>
        <thead>
          <tr><th>#</th><th>Time</th><th>Actor</th><th>Tool</th><th>Verdict</th><th>Code</th><th>Arguments</th><th>Hash</th></tr>
        </thead>
        <tbody>
          {items.length === 0 && <tr><td colSpan={8} className="muted">No entries.</td></tr>}
          {items.map((r) => (
            <tr key={r.id}>
              <td>{r.id}</td>
              <td>{new Date(r.ts).toLocaleString()}</td>
              <td>{r.actor}</td>
              <td>{r.tool}</td>
              <td>{r.verdict}</td>
              <td>{r.code}</td>
              <td><code className="untrusted">{r.args}</code></td>
              <td><code>{r.hash.slice(0, 12)}</code></td>
            </tr>
          ))}
        </tbody>
      </table>
    </Layout>
  );
}
