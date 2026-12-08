// Syllabus upload with status (R4 untrusted ingestion path). Owner: Salma.
// Client-side checks are for usability only; the backend and the quarantined worker re-check
// size, magic bytes and page count (C-16). Only the schema-validated extraction comes back (C-08):
// the raw syllabus text is never shown here or anywhere else.
import { useCallback, useState, type ChangeEvent, type DragEvent } from "react";
import { IconFile, IconRefresh, IconShield, IconUpload } from "@/components/Icons";
import Layout from "@/components/Layout";
import { errorText, type Items, type UploadItem } from "@/lib/api-types";
import { api, useLoader, useSession } from "@/lib/client";

const MAX_BYTES = 2 * 1024 * 1024;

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

  async function send(file: File | undefined) {
    if (!file || !session) return;
    if (file.size > MAX_BYTES) return setMsg({ kind: "bad", text: "The file is larger than 2 MB." });
    const buf = await file.arrayBuffer();
    if (new TextDecoder().decode(buf.slice(0, 4)) !== "%PDF") return setMsg({ kind: "bad", text: "Only PDF files are accepted." });
    setBusy(true);
    setMsg(null);
    const r = await api<UploadItem>("POST", "uploads", session.csrf, { filename: file.name.slice(0, 200), content_b64: toBase64(buf) });
    setBusy(false);
    setMsg(r.ok ? { kind: "ok", text: "Uploaded. It's checked and read in an isolated parser." } : { kind: "bad", text: errorText(r.code) });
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
      subtitle="Upload an external course syllabus to support a transfer-credit petition."
      actions={<button type="button" className="ghost" onClick={() => void reload()}><IconRefresh />Refresh</button>}>
      <ol className="pipeline" aria-label="What happens to your file">
        <li><strong>Checked</strong><span>Size, PDF magic bytes, 20 pages</span></li>
        <li><strong>Quarantined</strong><span>Parser with no network or secrets</span></li>
        <li><strong>Hidden text stripped</strong><span>White-on-white, tiny, off-page</span></li>
        <li><strong>Four fields out</strong><span>Course, credits, topics, confidence</span></li>
      </ol>
      <label className={`dropzone${drag ? " drag" : ""}`} onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
        onDragLeave={() => setDrag(false)} onDrop={onDrop}>
        <IconUpload />
        <strong>{busy ? "Uploading…" : "Drop a PDF here or click to choose"}</strong>
        <span className="muted">PDF only · up to 2 MB · 20 pages</span>
        <input type="file" accept="application/pdf,.pdf" onChange={onFile} disabled={busy} />
      </label>
      {msg && <div className={`notice ${msg.kind}`} role="status">{msg.text}</div>}
      <div className="notice"><IconShield size={16} />Your file is read only by an isolated parser with no network access. Advisors see the extracted course details, never the raw text.</div>
      {result && !result.ok && <div className="notice bad">{errorText(result.code)}</div>}
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>File</th><th>Status</th><th>Course</th><th>Credits</th><th>Topics</th><th>Confidence</th></tr>
          </thead>
          <tbody>
            {items.length === 0 && <tr><td colSpan={6} className="empty"><IconFile />No uploads yet.</td></tr>}
            {items.map((u) => (
              <tr key={u.upload_id}>
                <td>{u.filename}</td>
                <td><span className={`badge ${u.status}`}>{u.status}</span></td>
                <td>{u.extraction?.course_code ?? "—"}</td>
                <td className="num">{u.extraction?.credit_hours ?? "—"}</td>
                <td>{u.extraction?.topics_covered.length ? u.extraction.topics_covered.map((t) => <span key={t} className="tag">{t}</span>) : "—"}</td>
                <td className="num">{u.extraction ? `${Math.round(u.extraction.match_confidence * 100)}%` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Layout>
  );
}
