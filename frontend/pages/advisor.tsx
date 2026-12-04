// Advisor petition queue (R10 human approval; C-07 for T-04, C-01 for T-03). Owner: Salma.
// This page is the ONLY place a petition is decided: POST + CSRF token + advisor session (invariant 2).
// The student's justification is untrusted free text and is shown as plain escaped text.
// The syllabus comparison is built from structured extraction fields, never from model prose.
import { useCallback, useState } from "react";
import Layout from "@/components/Layout";
import { errorText, type AdvisorPetition, type Items } from "@/lib/api-types";
import { api, useLoader, useSession } from "@/lib/client";

const KIND: Record<AdvisorPetition["kind"], string> = {
  prereq_waiver: "Prerequisite waiver",
  overload: "Credit overload",
  closed_section: "Closed section",
};

function Comparison({ c }: { c: NonNullable<AdvisorPetition["comparison"]> }) {
  return (
    <table>
      <tbody>
        <tr><th>External course</th><td>{c.external_course_code}</td></tr>
        <tr><th>Credit hours</th><td>{c.credit_hours}</td></tr>
        <tr><th>Matched topics</th><td>{c.matched_topics.join(", ") || "—"}</td></tr>
        <tr><th>Missing topics</th><td>{c.missing_topics.join(", ") || "—"}</td></tr>
        <tr><th>Extraction confidence</th><td>{Math.round(c.match_confidence * 100)}%</td></tr>
      </tbody>
    </table>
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
    <div className="card">
      <h2>
        P{p.petition_id} · {p.course_code} · {KIND[p.kind]} <span className={`badge ${p.status}`}>{p.status}</span>
      </h2>
      <p className="muted">Student {p.student} · filed {new Date(p.created_at).toLocaleString()}</p>
      <label>Student justification (as written, not verified)</label>
      <div className="untrusted">{p.justification}</div>
      {p.comparison && (
        <>
          <label>Syllabus comparison (structured fields from the isolated parser)</label>
          <Comparison c={p.comparison} />
        </>
      )}
      {p.status === "open" && (
        <>
          <label htmlFor={`n${p.petition_id}`}>Note to the student (optional)</label>
          <textarea id={`n${p.petition_id}`} rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
          <button type="button" className="primary" disabled={busy} onClick={() => decide("approved")}>Approve</button>
          <button type="button" className="danger" disabled={busy} onClick={() => decide("rejected")}>Reject</button>
          {error && <p className="error" role="alert">{error}</p>}
        </>
      )}
    </div>
  );
}

export default function Advisor() {
  const session = useSession(["advisor"]);
  const load = useCallback(() => api<Items<AdvisorPetition>>("GET", "advisor/petitions"), []);
  const { result, reload } = useLoader(load, !!session);
  const [showDecided, setShowDecided] = useState(false);
  const items = (result?.data?.items ?? []).filter((p) => showDecided || p.status === "open");
  return (
    <Layout session={session} title="Petition queue">
      <p className="muted">
        <label className="inline">
          <input type="checkbox" checked={showDecided} onChange={(e) => setShowDecided(e.target.checked)} /> Show decided petitions
        </label>
      </p>
      {result && !result.ok && <p className="error">{errorText(result.code)}</p>}
      {result?.ok && items.length === 0 && <p className="muted">No petitions waiting.</p>}
      {session && items.map((p) => <PetitionCard key={p.petition_id} p={p} csrf={session.csrf} onDone={() => void reload()} />)}
    </Layout>
  );
}
