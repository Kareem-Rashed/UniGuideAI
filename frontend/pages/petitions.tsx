// Student petition status (R10). Owner: Salma.
// Students file petitions through the assistant; only an advisor decides them (invariant 2).
// The advisor's note is free text: shown as plain escaped text, never as HTML.
import { useCallback } from "react";
import { IconInbox, IconRefresh } from "@/components/Icons";
import Layout from "@/components/Layout";
import { errorText, KIND_LABEL as KIND, type Items, type PetitionItem } from "@/lib/api-types";
import { api, useLoader, useSession } from "@/lib/client";

export default function Petitions() {
  const session = useSession(["student"]);
  const load = useCallback(() => api<Items<PetitionItem>>("GET", "petitions"), []);
  const { result, reload } = useLoader(load, !!session);
  const items = result?.data?.items ?? [];
  const count = (s: PetitionItem["status"]) => items.filter((p) => p.status === s).length;
  return (
    <Layout session={session} title="My petitions"
      subtitle="File a petition by asking the assistant. An advisor reviews every one."
      actions={<button type="button" className="ghost" onClick={() => void reload()}><IconRefresh />Refresh</button>}>
      <div className="stats">
        <div className="stat navy"><div className="stat-label">Open</div><div className="stat-value">{count("open")}</div></div>
        <div className="stat good"><div className="stat-label">Approved</div><div className="stat-value">{count("approved")}</div></div>
        <div className="stat alert"><div className="stat-label">Rejected</div><div className="stat-value">{count("rejected")}</div></div>
      </div>
      {result && !result.ok && <div className="notice bad">{errorText(result.code)}</div>}
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>Petition</th><th>Course</th><th>Kind</th><th>Status</th><th>Advisor note</th></tr>
          </thead>
          <tbody>
            {items.length === 0 && <tr><td colSpan={5} className="empty"><IconInbox />No petitions yet.</td></tr>}
            {items.map((p) => (
              <tr key={p.petition_id}>
                <td><code>P{p.petition_id}</code></td>
                <td>{p.course_code}</td>
                <td>{KIND[p.kind]}</td>
                <td><span className={`badge ${p.status}`}>{p.status}</span></td>
                <td>{p.advisor_note ? <div className="untrusted">{p.advisor_note}</div> : <span className="muted">—</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Layout>
  );
}
