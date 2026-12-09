// Syllabus upload with status (R4 untrusted ingestion path). Owner: Salma.
// Client-side checks are for usability only; the backend and the quarantined worker re-check
// size, magic bytes and page count (C-16). Only the schema-validated extraction comes back (C-08):
// the raw syllabus text is never shown here or anywhere else.
import { useCallback, useState, type ChangeEvent, type DragEvent } from "react";
import { IconFile, IconRefresh, IconShield, IconUpload } from "@/components/Icons";
import Layout from "@/components/Layout";
import { TransferBadge, UploadCard, uploadSyllabus } from "@/components/Transfer";
import { errorText, TRANSFER_THRESHOLD, type Items, type UploadItem } from "@/lib/api-types";
import { api, useLoader, useSession } from "@/lib/client";

const pct = (v: number) => `${Math.round(v * 100)}%`;

export default function Uploads() {
  const session = useSession(["student"]);
  const load = useCallback(() => api<Items<UploadItem>>("GET", "uploads"), []);
  const { result, reload } = useLoader(load, !!session);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [drag, setDrag] = useState(false);
  const [active, setActive] = useState<UploadItem | null>(null);   // the card shown above the history

  async function send(file: File | undefined) {
    if (!file || !session) return;
    setBusy(true);
    setMsg(null);
    setActive(null);
    const r = await uploadSyllabus(file, session.csrf);
    setBusy(false);
    if (r.error) setMsg(r.error);
    if (r.item) setActive(r.item);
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
      subtitle="Upload a course you took elsewhere, then pick the NVTU course it should count for. At 70% topic match it is credited; below that, your advisor decides."
      actions={<button type="button" className="ghost" onClick={() => void reload()}><IconRefresh />Refresh</button>}>
      <ol className="pipeline" aria-label="What happens to your file">
        <li><strong>Checked</strong><span>Size, PDF magic bytes, 20 pages</span></li>
        <li><strong>Quarantined</strong><span>Parser with no network or secrets</span></li>
        <li><strong>Hidden text stripped</strong><span>White-on-white, tiny, off-page</span></li>
        <li><strong>Four fields out</strong><span>Course, credits, topics, confidence</span></li>
        <li><strong>You confirm the course</strong><span>{pct(TRANSFER_THRESHOLD)}+ credited, else advisor</span></li>
      </ol>
      <label className={`dropzone${drag ? " drag" : ""}`} onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
        onDragLeave={() => setDrag(false)} onDrop={onDrop}>
        <IconUpload />
        <strong>{busy ? "Reading it in the isolated parser… (about a minute)" : "Drop a PDF here or click to choose"}</strong>
        <span className="muted">PDF only · up to 2 MB · 20 pages</span>
        <input type="file" accept="application/pdf,.pdf" onChange={onFile} disabled={busy} />
      </label>
      {msg && <div className="notice bad" role="status">{msg}</div>}
      {active && session && <UploadCard key={active.upload_id} item={active} csrf={session.csrf} onChange={() => void reload()} />}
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
                <td>{u.transfer ? <TransferBadge t={u.transfer} />
                  : u.status === "parsed"
                    ? <button type="button" className="ghost small" onClick={() => setActive(u)}>Choose course</button>
                    : <span className="muted">{u.code ? errorText(u.code) : "—"}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Layout>
  );
}
