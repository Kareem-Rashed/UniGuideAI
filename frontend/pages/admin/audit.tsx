// Audit log viewer (C-05 for T-09; invariant 9). Owner: Salma.
// Arguments may contain untrusted text (petition justifications, section IDs typed by students):
// shown as escaped plain text only.
import { useCallback, useState } from "react";
import { IconList, IconRefresh } from "@/components/Icons";
import Layout from "@/components/Layout";
import { errorText, type AuditRow, type Items } from "@/lib/api-types";
import { api, useLoader, useSession } from "@/lib/client";

const verdictClass = (v: string) =>
  (v === "policy" ? "policy" : /deny|rejected|on/.test(v) ? "rejected" : /allow|applied|approved|off/.test(v) ? "ok" : "pending");
// Blocked = actually refused: a guard denial ("denied:E_*") or a fixed error code ("E_*"). Everything else
// ("allowed", "OK", "applied", "approved", "pending", "requested:*", ...) is an action that went ahead.
const isBlocked = (code: string) => code.startsWith("denied") || code.startsWith("E_");

export default function Audit() {
  const session = useSession(["admin"]);
  const load = useCallback(() => api<Items<AuditRow>>("GET", "admin/audit"), []);
  const { result, reload } = useLoader(load, !!session);
  const [filter, setFilter] = useState("");
  const f = filter.trim().toLowerCase();
  const all = result?.data?.items ?? [];
  const items = all.filter((r) => !f || [r.actor, r.tool, r.verdict, r.code].some((v) => v.toLowerCase().includes(f)));
  return (
    <Layout session={session} title="Audit log"
      subtitle="Every tool call, policy decision and admin action, append-only and hash-chained."
      actions={<button type="button" className="ghost" onClick={() => void reload()}><IconRefresh />Refresh</button>}>
      <div className="stats">
        <div className="stat navy"><div className="stat-label">Entries</div><div className="stat-value">{all.length}</div></div>
        <div className="stat good"><div className="stat-label">Allowed</div><div className="stat-value">{all.filter((r) => !isBlocked(r.code)).length}</div></div>
        <div className="stat alert"><div className="stat-label">Blocked</div><div className="stat-value">{all.filter((r) => isBlocked(r.code)).length}</div></div>
        <div className="stat"><div className="stat-label">Chain</div><div className="stat-value">SHA-256</div></div>
      </div>
      <div className="toolbar">
        <input aria-label="Filter" placeholder="Filter by actor, tool, verdict or code" value={filter} onChange={(e) => setFilter(e.target.value)} />
      </div>
      {result && !result.ok && <div className="notice bad">{errorText(result.code)}</div>}
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>#</th><th>Time</th><th>Actor</th><th>Tool</th><th>Verdict</th><th>Code</th><th>Arguments</th><th>Hash</th></tr>
          </thead>
          <tbody>
            {items.length === 0 && <tr><td colSpan={8} className="empty"><IconList />No entries.</td></tr>}
            {items.map((r) => (
              <tr key={r.id}>
                <td className="num">{r.id}</td>
                <td className="muted">{new Date(r.ts).toLocaleTimeString()}</td>
                <td className="nowrap">{r.actor}</td>
                <td><code>{r.tool}</code></td>
                <td><span className={`badge ${verdictClass(r.verdict)}`}>{r.verdict}</span></td>
                <td><code>{r.code}</code></td>
                <td><code className="untrusted">{r.args}</code></td>
                <td><span className="hash">{r.hash.slice(0, 10)}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Layout>
  );
}
