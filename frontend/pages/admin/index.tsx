// Admin catalog changes with two-admin approval (C-15 for T-21, flow 05). Owner: Salma.
// One admin uploads a catalog JSON as a change request; a DIFFERENT admin must approve it before it
// is written to D2. The backend enforces requester != approver; the UI only hides the button.
import { useCallback, useState, type ChangeEvent } from "react";
import { IconDatabase, IconRefresh, IconShield, IconUpload } from "@/components/Icons";
import Layout from "@/components/Layout";
import { errorText, type CatalogRequest, type Items } from "@/lib/api-types";
import { api, useLoader, useSession } from "@/lib/client";

const MAX_BYTES = 1024 * 1024;

export default function AdminCatalog() {
  const session = useSession(["admin"]);
  const load = useCallback(() => api<Items<CatalogRequest>>("GET", "admin/catalog/requests"), []);
  const { result, reload } = useLoader(load, !!session);
  const [msg, setMsg] = useState<{ kind: "ok" | "bad"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function onFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !session) return;
    if (file.size > MAX_BYTES) return setMsg({ kind: "bad", text: "The catalog file is larger than 1 MB." });
    let catalog: unknown;
    try {
      catalog = JSON.parse(await file.text());
    } catch {
      return setMsg({ kind: "bad", text: "The file is not valid JSON." });
    }
    setBusy(true);
    const r = await api<CatalogRequest>("POST", "admin/catalog/requests", session.csrf, { catalog });
    setBusy(false);
    setMsg(r.ok && r.data ? { kind: "ok", text: `Change request #${r.data.request_id} created. A second admin must approve it.` }
      : { kind: "bad", text: errorText(r.code) });
    void reload();
  }

  async function decide(id: number, action: "approve" | "reject") {
    if (!session) return;
    setBusy(true);
    const r = await api("POST", `admin/catalog/requests/${id}/${action}`, session.csrf, {});
    setBusy(false);
    setMsg(r.ok ? { kind: "ok", text: `Request #${id} ${action === "approve" ? "approved and applied" : "rejected"}.` }
      : { kind: "bad", text: r.code === "E_DENIED" ? "A different admin must decide this request." : errorText(r.code) });
    void reload();
  }

  const items = result?.data?.items ?? [];
  return (
    <Layout session={session} title="Catalog changes"
      subtitle="Every catalog change needs a second administrator before it reaches students."
      actions={<button type="button" className="ghost" onClick={() => void reload()}><IconRefresh />Refresh</button>}>
      <label className="dropzone">
        <IconUpload />
        <strong>{busy ? "Working…" : "Upload a catalog JSON file"}</strong>
        <span className="muted">Courses and sections · up to 1 MB · creates a pending change request</span>
        <input type="file" accept="application/json,.json" onChange={onFile} disabled={busy} />
      </label>
      {msg && <div className={`notice ${msg.kind}`} role="status">{msg.text}</div>}
      <div className="notice"><IconShield size={16} />Two-person rule: you can't approve a request you created.</div>
      {result && !result.ok && <div className="notice bad">{errorText(result.code)}</div>}
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>Request</th><th>Requested by</th><th>Courses</th><th>Sections</th><th>Status</th><th>Decided by</th><th /></tr>
          </thead>
          <tbody>
            {items.length === 0 && <tr><td colSpan={7} className="empty"><IconDatabase />No change requests.</td></tr>}
            {items.map((r) => (
              <tr key={r.request_id}>
                <td><code>#{r.request_id}</code></td>
                <td>{r.requested_by}</td>
                <td className="num">{r.courses}</td>
                <td className="num">{r.sections}</td>
                <td><span className={`badge ${r.status}`}>{r.status}</span></td>
                <td>{r.approved_by ?? <span className="muted">—</span>}</td>
                <td>
                  {r.status === "pending" && r.requested_by !== session?.user && (
                    <div className="btn-row">
                      <button type="button" disabled={busy} onClick={() => decide(r.request_id, "reject")}>Reject</button>
                      <button type="button" className="primary" disabled={busy} onClick={() => decide(r.request_id, "approve")}>Approve</button>
                    </div>
                  )}
                  {r.status === "pending" && r.requested_by === session?.user && <span className="muted">Waiting for another admin</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Layout>
  );
}
