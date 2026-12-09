// Advisor petition queue (R10 human approval; C-07 for T-04, C-01 for T-03). Owner: Salma.
// This page is the ONLY place a petition is decided: POST + CSRF token + advisor session (invariant 2).
// The student's justification is untrusted free text and is shown as plain escaped text.
// The syllabus comparison is built from structured extraction fields, never from model prose.
import { useCallback, useState } from "react";
import { IconInbox, IconRefresh, IconShield } from "@/components/Icons";
import Layout from "@/components/Layout";
import { errorText, KIND_LABEL, TRANSFER_THRESHOLD, type AdvisorPetition, type Items } from "@/lib/api-types";
import { api, useLoader, useSession } from "@/lib/client";

function meterClass(v: number) {
  return `meter w${Math.min(100, Math.max(0, Math.round(v * 10) * 10))}`;
}

function Comparison({ c }: { c: NonNullable<AdvisorPetition["comparison"]> }) {
  return (
    <div>
      <p className="caption"><IconShield size={14} />Syllabus comparison · structured fields from the isolated parser</p>
      <div className="table-wrap">
        <table className="kv">
          <tbody>
            <tr><th>External course</th><td>{c.external_course_code}</td></tr>
            <tr><th>Credit hours</th><td className="num">{c.credit_hours}</td></tr>
            <tr><th>Matched topics</th><td>{c.matched_topics.map((t) => <span key={t} className="tag">{t}</span>)}</td></tr>
            <tr><th>Missing topics</th><td>{c.missing_topics.length ? c.missing_topics.map((t) => <span key={t} className="tag">{t}</span>) : "—"}</td></tr>
            {c.equivalency !== undefined && c.equivalency !== null && (
              <tr>
                <th>Topic equivalency</th>
                <td>
                  <span className="pct">{Math.round(c.equivalency * 100)}%</span>
                  <span className="muted"> · auto-credit at {Math.round(TRANSFER_THRESHOLD * 100)}%</span>
                  <div className={`${meterClass(c.equivalency)}${c.equivalency >= TRANSFER_THRESHOLD ? " pass" : ""}`}><span /></div>
                </td>
              </tr>
            )}
            <tr>
              <th>Extraction confidence</th>
              <td>{Math.round(c.match_confidence * 100)}%<div className={meterClass(c.match_confidence)}><span /></div></td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}

function PetitionCard({ p, csrf, onDone }: { p: AdvisorPetition; csrf: string; onDone: () => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function decide(decision: "approved" | "rejected") {
    setBusy(true);
    setError(null);
    const r = await api("POST", `advisor/petitions/${p.petition_id}/decision`, csrf, { decision, note: note.trim() || undefined });
    setBusy(false);
    if (r.ok) onDone();
    else setError(errorText(r.code));
  }

  return (
    <article className="card petition">
      <header className="petition-head">
        <div className="petition-title">
          <span className="petition-id">P{p.petition_id}</span>
          <h2>{p.course_code} · {KIND_LABEL[p.kind]}</h2>
          <span className={`badge ${p.status}`}>{p.status}</span>
        </div>
        <span className="muted">Student {p.student} · {new Date(p.created_at).toLocaleDateString()}</span>
      </header>
      <div className="petition-body">
        <div>
          <p className="caption">Student justification · as written, not verified</p>
          <div className="untrusted">{p.justification}</div>
        </div>
        {p.comparison ? <Comparison c={p.comparison} /> : <p className="muted">No syllabus attached to this petition.</p>}
      </div>
      {p.status === "open" && (
        <footer className="petition-foot">
          <div className="field" >
            <label htmlFor={`n${p.petition_id}`}>Note to the student (optional)</label>
            <textarea id={`n${p.petition_id}`} rows={1} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
          <div className="btn-row">
            <button type="button" onClick={() => decide("rejected")} disabled={busy}>Reject</button>
            <button type="button" className="primary" onClick={() => decide("approved")} disabled={busy}>Approve</button>
          </div>
        </footer>
      )}
      {error && <div className="notice bad" role="alert">{error}</div>}
    </article>
  );
}

export default function Advisor() {
  const session = useSession(["advisor"]);
  const load = useCallback(() => api<Items<AdvisorPetition>>("GET", "advisor/petitions"), []);
  const { result, reload } = useLoader(load, !!session);
  const [showDecided, setShowDecided] = useState(false);
  const all = result?.data?.items ?? [];
  const items = all.filter((p) => showDecided || p.status === "open");
  return (
    <Layout session={session} title="Petition queue"
      subtitle="Only advisors can approve or reject. The assistant can file petitions but never decide them."
      actions={<button type="button" className="ghost" onClick={() => void reload()}><IconRefresh />Refresh</button>}>
      <div className="stats">
        <div className="stat navy"><div className="stat-label">Waiting</div><div className="stat-value">{all.filter((p) => p.status === "open").length}</div></div>
        <div className="stat good"><div className="stat-label">Approved</div><div className="stat-value">{all.filter((p) => p.status === "approved").length}</div></div>
        <div className="stat alert"><div className="stat-label">Rejected</div><div className="stat-value">{all.filter((p) => p.status === "rejected").length}</div></div>
      </div>
      <div className="notice brand"><IconShield size={16} />Petitions are decided here only. The assistant has no approval tool, by design (C-07).</div>
      <div className="toolbar">
        <label className="inline">
          <input type="checkbox" checked={showDecided} onChange={(e) => setShowDecided(e.target.checked)} />Show decided petitions
        </label>
      </div>
      {result && !result.ok && <div className="notice bad">{errorText(result.code)}</div>}
      {result?.ok && items.length === 0 && <div className="card empty"><IconInbox />Nothing waiting. You're all caught up.</div>}
      {session && items.map((p) => <PetitionCard key={p.petition_id} p={p} csrf={session.csrf} onDone={() => void reload()} />)}
    </Layout>
  );
}
