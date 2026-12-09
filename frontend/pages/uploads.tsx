// Syllabus upload with status (R4 untrusted ingestion path). Owner: Salma.
// Client-side checks are for usability only; the backend and the quarantined worker re-check
// size, magic bytes and page count (C-16). Only the schema-validated extraction comes back (C-08):
// the raw syllabus text is never shown here or anywhere else.
import { useCallback, useState, type ChangeEvent, type DragEvent } from "react";
import { IconBook, IconFile, IconInbox, IconRefresh, IconShield, IconUpload } from "@/components/Icons";
import Meter from "@/components/Meter";
import Layout from "@/components/Layout";
import { errorText, TRANSFER_THRESHOLD, type Items, type TransferOutcome, type UploadItem } from "@/lib/api-types";
import { api, useLoader, useSession } from "@/lib/client";

const MAX_BYTES = 2 * 1024 * 1024;
const COURSE_RE = /^[A-Z]{4}-[0-9]{4}$/;
const pct = (v: number | undefined) => `${Math.round((v ?? 0) * 100)}%`;

function TransferBadge({ t }: { t: TransferOutcome | null | undefined }) {
  if (!t) return <span className="muted">—</span>;
  if (t.outcome === "credited") return <span className="badge credited">Credited {t.course_code} · {pct(t.equivalency)}</span>;
  if (t.outcome === "petition") {
    const st = t.petition_status ?? "open";
    return <span className={`badge ${st}`}>Petition P{t.petition_id} · {st}</span>;
  }
  return <span className="badge rejected">{errorText(t.code)}</span>;
}

function TransferResult({ t }: { t: TransferOutcome }) {
  if (t.outcome === "credited") {
    return (
      <div className="card result-card ok" role="status">
        <IconBook />
        <div>
          <h3>Transfer credit added</h3>
          <p>{t.course_code} is now on your record as transfer credit ({pct(t.equivalency)} topic equivalency).
            You are not registered for it this semester. It counts toward credits and prerequisites, not your GPA.</p>
          <Meter value={t.equivalency ?? 0} pass />
        </div>
      </div>
    );
  }
  if (t.outcome === "petition") {
    return (
      <div className="card result-card petition" role="status">
        <IconInbox />
        <div>
          <h3>Petition filed for your advisor</h3>
          <p>{pct(t.equivalency)} of {t.course_code}&apos;s topics matched, below the {pct(TRANSFER_THRESHOLD)} needed for automatic
            credit. Petition P{t.petition_id} with the full comparison is now in your advisor&apos;s queue.</p>
          <Meter value={t.equivalency ?? 0} />
        </div>
      </div>
    );
  }
  return <div className="card result-card bad" role="status"><div><h3>No transfer decision</h3><p>{errorText(t.code)}</p></div></div>;
}

function toBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

export default function Uploads() {
  const session = useSession(["student"]);
  const load = useCallback(() => api<Items<UploadItem>>("GET", "uploads"), []);
  const { result, reload } = useLoader(load, !!session);
  const [msg, setMsg] = useState<{ kind: "ok" | "bad"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [drag, setDrag] = useState(false);
  const [target, setTarget] = useState("");
  const [last, setLast] = useState<TransferOutcome | null>(null);
  const course = target.trim().toUpperCase();
  const courseBad = course !== "" && !COURSE_RE.test(course);

  async function send(file: File | undefined) {
    if (!file || !session) return;
    if (file.size > MAX_BYTES) return setMsg({ kind: "bad", text: "The file is larger than 2 MB." });
    const buf = await file.arrayBuffer();
    if (new TextDecoder().decode(buf.slice(0, 4)) !== "%PDF") return setMsg({ kind: "bad", text: "Only PDF files are accepted." });
    if (courseBad) return setMsg({ kind: "bad", text: "Enter the NVTU course as a code like CSCE-3401, or leave it empty." });
    setBusy(true);
    setMsg(null);
    setLast(null);
    const r = await api<UploadItem>("POST", "uploads", session.csrf, {
      filename: file.name.slice(0, 200), content_b64: toBase64(buf), ...(course ? { target_course: course } : {}),
    });
    setBusy(false);
    setMsg(r.ok ? { kind: "ok", text: "Uploaded. It's checked and read in an isolated parser." } : { kind: "bad", text: errorText(r.code) });
    if (r.ok && r.data?.transfer) setLast(r.data.transfer);
    void reload();
  }

  function onFile(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    e.target.value = "";
    void send(f);
  }

  function onDrop(e: DragEvent<HTMLLabelElement>) {
    e.preventDefault();
    setDrag(false);
    void send(e.dataTransfer.files?.[0]);
  }

  const items = result?.data?.items ?? [];
  return (
    <Layout session={session} title="Syllabus uploads"
      subtitle="Upload a course you took elsewhere. At 70% topic match it is credited to your record; below that, your advisor decides."
      actions={<button type="button" className="ghost" onClick={() => void reload()}><IconRefresh />Refresh</button>}>
      <ol className="pipeline" aria-label="What happens to your file">
        <li><strong>Checked</strong><span>Size, PDF magic bytes, 20 pages</span></li>
        <li><strong>Quarantined</strong><span>Parser with no network or secrets</span></li>
        <li><strong>Hidden text stripped</strong><span>White-on-white, tiny, off-page</span></li>
        <li><strong>Four fields out</strong><span>Course, credits, topics, confidence</span></li>
      </ol>
      <div className="card transfer-target">
        <div className="field">
          <label htmlFor="target">NVTU course this should count for</label>
          <input id="target" value={target} onChange={(e) => setTarget(e.target.value)} placeholder="e.g. CSCE-3401"
            maxLength={9} autoComplete="off" aria-invalid={courseBad} />
        </div>
        <span className="badge policy">Auto-credit at {pct(TRANSFER_THRESHOLD)}</span>
        <p className="hint-line">
          The university system compares the syllabus topics with the NVTU course. At {pct(TRANSFER_THRESHOLD)} or more, the course is
          added to your record as transfer credit. It never registers you for a section this semester. Below that, a petition with
          the full comparison goes to your advisor. Leave the field empty to upload without a transfer request.
        </p>
      </div>
      <label className={`dropzone${drag ? " drag" : ""}`} onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
        onDragLeave={() => setDrag(false)} onDrop={onDrop}>
        <IconUpload />
        <strong>{busy ? "Uploading…" : "Drop a PDF here or click to choose"}</strong>
        <span className="muted">PDF only · up to 2 MB · 20 pages</span>
        <input type="file" accept="application/pdf,.pdf" onChange={onFile} disabled={busy} />
      </label>
      {msg && <div className={`notice ${msg.kind}`} role="status">{msg.text}</div>}
      {last && <TransferResult t={last} />}
      <div className="notice"><IconShield size={16} />Your file is read only by an isolated parser with no network access. Advisors see the extracted course details, never the raw text.</div>
      {result && !result.ok && <div className="notice bad">{errorText(result.code)}</div>}
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>File</th><th>Status</th><th>Course</th><th>Credits</th><th>Topics</th><th>Confidence</th><th>Transfer</th></tr>
          </thead>
          <tbody>
            {items.length === 0 && <tr><td colSpan={7} className="empty"><IconFile />No uploads yet.</td></tr>}
            {items.map((u) => (
              <tr key={u.upload_id}>
                <td>{u.filename}</td>
                <td><span className={`badge ${u.status}`}>{u.status}</span></td>
                <td>{u.extraction?.course_code ?? "—"}</td>
                <td className="num">{u.extraction?.credit_hours ?? "—"}</td>
                <td>{u.extraction?.topics_covered.length ? u.extraction.topics_covered.map((t) => <span key={t} className="tag">{t}</span>) : "—"}</td>
                <td className="num">{u.extraction ? `${Math.round(u.extraction.match_confidence * 100)}%` : "—"}</td>
                <td><TransferBadge t={u.transfer} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Layout>
  );
}
